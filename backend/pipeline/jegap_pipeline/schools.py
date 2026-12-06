"""배정 초등학교 (화면 표시값, 모델 Feature 아님 — 11 보완 2에서 불채택, 설계 5-10 학군 데이터).

단지 좌표가 들어가는 학구도 통학구역(한국교육시설안전원, 반기 갱신 · 최신판만 제공 → data/snapshots/schoolzone 스냅숏)의 학교와,
그중 가장 가까운 배정 학교까지 직선 거리. 학교 좌표 = 학교 표(EDSS · 학교알리미, 그해 공립 초등학교).

결과는 캐시(data/external/school_assignment_cache.csv, 커밋)에 쌓는다 — 지오코딩 캐시와 같은 방식: 학구도 스냅숏이 있는 개발 PC에서 새 단지를
계산해 덧붙이고, 스냅숏이 없는 CI · 서버는 캐시만 읽는다. 캐시에 없는 단지가 있는데 스냅숏도 없으면 실패한다 (조용히 비우지 않게).
'초등학교 가까움' 태그(가장 가까운 학교 300m)는 그 학교가 배정 학교가 아닌 경우가 있어(태그 단지 3,108곳 중 423곳, 2026-12-04)
'배정 초등학교 300m 이내'로 바꿔 보여 준다 (사용자 결정 2026-12-04).
"""

from __future__ import annotations

import zipfile
from pathlib import Path

import numpy as np
import pandas as pd
import shapefile
from pyproj import CRS, Transformer
from shapely.geometry import Point, shape
from shapely.strtree import STRtree

from jegap_pipeline.collect import ROOT

CACHE = ROOT / "data" / "external" / "school_assignment_cache.csv"
# shortcut: 학구도 새 판(반기, 3 · 9월)이 나와도 캐시에 있는 단지는 옛 판 값을 쓴다 — 새 판을 받으면 캐시 파일을 지우고 다시 실행 (② 자동화 때 판 날짜 비교로)
ZONES = ROOT / "data" / "snapshots" / "schoolzone"
NEAR_M = 300  # 21 tag_rules '초등학교 가까움'과 같은 거리 (관행, 도보 약 5분)
OLD_TAG, NEW_TAG = "초등학교 가까움", f"배정 초등학교 {NEAR_M}m 이내"
COLUMNS = ["complex_id", "lat", "lon", "assigned_school", "assigned_m", "zone_date"]


def _latest(pattern: str) -> Path | None:
    files = sorted(ZONES.glob(pattern))
    return files[-1] if files else None


def compute(cx: pd.DataFrame, zone_zip: Path, link_csv: Path, schools: pd.DataFrame) -> pd.DataFrame:
    """cx: complex_id · lat · lon. schools: 학교 표(학교명 · 학교급구분 · 설립형태 · 기준연도 · 위도 · 경도). 반환: COLUMNS."""
    r = shapefile.Reader(str(zone_zip), encoding="cp949")  # 학구도 dbf는 EUC-KR (cpg 파일)
    crs = CRS.from_wkt(_prj_from_zip(zone_zip))  # Korea 2000 중부원점 (학구도 .prj)
    to = Transformer.from_crs("EPSG:4326", crs, always_xy=True)
    srs = list(r.iterShapeRecords())
    geoms = [shape(s.shape.__geo_interface__) for s in srs]
    zone_ids = [s.record["HAKGUDO_ID"] for s in srs]
    link = pd.read_csv(link_csv, encoding="cp949", dtype=str)
    link = link[link["시도교육청명"].str.contains("서울") & link["학교급구분"].eq("초등학교")]
    by_zone = link.groupby("학구ID")["학교명"].apply(lambda s: sorted(set(s))).to_dict()
    s = schools[schools["학교급구분"].eq("초등학교")]
    s = s[s["기준연도"].eq(s["기준연도"].max())].drop_duplicates("학교명").set_index("학교명")
    if missing := sorted(set(link["학교명"]) - set(s.index)):
        raise ValueError(f"학구도 학교 {len(missing)}곳이 학교 좌표표에 없음: {missing[:5]}")
    tree = STRtree(geoms)
    x, y = to.transform(cx["lon"].to_numpy(), cx["lat"].to_numpy())
    names, dist = [], []
    for xi, yi, lat, lon in zip(x, y, cx["lat"], cx["lon"], strict=True):
        p = Point(xi, yi)
        zs = [zone_ids[i] for i in tree.query(p) if geoms[i].contains(p)]
        sch = sorted({n for z in zs for n in by_zone.get(z, [])})
        names.append(" · ".join(sch) if sch else None)  # 공동통학구역이면 두 학교
        dist.append(min((_meters(lat, lon, s.at[n, "위도"], s.at[n, "경도"]) for n in sch), default=np.nan))
    date = str(link["데이터기준일자"].max())
    return pd.DataFrame({"complex_id": cx["complex_id"].to_numpy(), "lat": cx["lat"].to_numpy(), "lon": cx["lon"].to_numpy(),
                         "assigned_school": names, "assigned_m": np.round(dist, 1), "zone_date": date})  # fmt: skip


def _prj_from_zip(zone_zip: Path) -> str:
    with zipfile.ZipFile(zone_zip) as z:
        return z.read(next(n for n in z.namelist() if n.endswith(".prj"))).decode()


def _meters(lat1, lon1, lat2, lon2) -> float:
    """구면 직선 거리 (apt_core 학교 거리와 같은 haversine, 지구 반지름 6,371km)."""
    p1, p2, dl = np.radians(lat1), np.radians(lat2), np.radians(lon2 - lon1)
    a = np.sin((p2 - p1) / 2) ** 2 + np.cos(p1) * np.cos(p2) * np.sin(dl / 2) ** 2
    return float(2 * 6_371_000 * np.arcsin(np.sqrt(a)))


def _keyed(df: pd.DataFrame) -> pd.DataFrame:
    # 캐시 키 = 단지 + 좌표(소수 6자리 ≈ 0.1m). 판마다 단지 대표 좌표가 바뀔 수 있어(8월 · 12월 판 2곳) 좌표별로 따로 쌓는다
    return df.assign(_lat=df["lat"].astype(float).round(6), _lon=df["lon"].astype(float).round(6))


def assigned(cx: pd.DataFrame, schools: pd.DataFrame) -> pd.DataFrame:
    """cx: complex_id · lat · lon → 캐시에서 COLUMNS. 캐시에 없는 (단지, 좌표)는 스냅숏으로 계산해 캐시에 덧붙인다."""
    cache = _keyed(pd.read_csv(CACHE, dtype={"complex_id": str}) if CACHE.exists() else pd.DataFrame(columns=COLUMNS))
    q = _keyed(cx[["complex_id", "lat", "lon"]])
    key = ["complex_id", "_lat", "_lon"]
    new = q[~q.set_index(key).index.isin(cache.set_index(key).index)].drop(columns=["_lat", "_lon"])
    if len(new):
        zone_zip, link_csv = _latest("*초등학교통학구역*.zip"), _latest("*학구도연계정보*.csv")
        if zone_zip is None or link_csv is None:
            ids = new["complex_id"].head(3).tolist()
            raise ValueError(f"배정 학교 캐시에 없는 단지 {len(new)}곳 — 학구도 스냅숏(data/snapshots/schoolzone)이 있는 PC에서 다시 실행: {ids}")
        add = _keyed(compute(new, zone_zip, link_csv, schools))
        cache = pd.concat([cache, add], ignore_index=True) if len(cache) else add
        cache.sort_values(key)[COLUMNS].to_csv(CACHE, index=False, encoding="utf-8")
    out = q[key].merge(cache[key + COLUMNS[3:]], on=key, how="left", validate="many_to_one")
    return out.drop(columns=["_lat", "_lon"]).assign(lat=cx["lat"].to_numpy(), lon=cx["lon"].to_numpy())[COLUMNS]


def retag(tags: pd.Series, assigned_m: pd.Series) -> pd.Series:
    """'초등학교 가까움'(가장 가까운 학교) → '배정 초등학교 300m 이내'(배정 학교 기준). 다른 태그 순서는 그대로."""

    def one(t: str, m: float) -> str:
        parts = [p for p in t.split(" · ") if p] if t else []
        near = bool(m <= NEAR_M)  # 결측(구역 밖)이면 False
        if OLD_TAG in parts:
            parts = [NEW_TAG if p == OLD_TAG else p for p in parts] if near else [p for p in parts if p != OLD_TAG]
        elif near:
            parts.append(NEW_TAG)
        return " · ".join(parts)

    return pd.Series([one(t, m) for t, m in zip(tags.fillna(""), assigned_m, strict=True)], index=tags.index)
