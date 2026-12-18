"""배정 초등학교 (화면 표시값, 모델 Feature 아님 — 11 보완 2에서 불채택, 설계 5-10 학군 데이터).

단지 좌표가 들어가는 학구도 통학구역(한국교육시설안전원, 반기 갱신 · 최신판만 제공)의 학교와, 그중 가장 가까운 배정 학교까지 직선 거리.
학교 좌표 = 학교 표(EDSS · 학교알리미, 그해 공립 초등학교). 통학구역은 서울 초등학교만 추려 커밋한 파일을 읽는다 — 서버 · CI에서도 새 단지를 계산한다.
'초등학교 가까움' 태그(가장 가까운 학교 300m)는 그 학교가 배정 학교가 아닌 경우가 있어(태그 단지 3,108곳 중 423곳, 2026-12-04)
'배정 초등학교 300m 이내'로 바꿔 보여 준다 (사용자 결정 2026-12-04).

    uv run python -m jegap_pipeline.schools      # 학구도 새 판(3 · 9월)을 data/snapshots/schoolzone에 받은 뒤, 개발 PC에서
"""

from __future__ import annotations

import zipfile
from pathlib import Path

import numpy as np
import pandas as pd
import shapefile
import shapely
from pyproj import CRS, Transformer
from shapely.geometry import Point, shape
from shapely.strtree import STRtree

from jegap_pipeline.collect import EXT, ROOT

ZONES = ROOT / EXT / "school_zone_elementary_seoul.parquet"  # zone_id · schools(공동통학구역 학교 목록) · wkb · crs · zone_date
SNAPSHOTS = ROOT / "data" / "snapshots" / "schoolzone"
NEAR_M = 300  # 21 tag_rules '초등학교 가까움'과 같은 거리 (관행, 도보 약 5분)
OLD_TAG, NEW_TAG = "초등학교 가까움", f"배정 초등학교 {NEAR_M}m 이내"


def seoul_zones(zone_zip: Path, link_csv: Path) -> pd.DataFrame:
    """전국 통학구역 + 학교 연계 정보 → 서울 초등학교 통학구역."""
    link = pd.read_csv(link_csv, encoding="cp949", dtype=str)
    link = link[link["시도교육청명"].str.contains("서울") & link["학교급구분"].eq("초등학교")]
    names = link.groupby("학구ID")["학교명"].apply(lambda s: sorted(set(s)))
    with zipfile.ZipFile(zone_zip) as z:
        crs = z.read(next(n for n in z.namelist() if n.endswith(".prj"))).decode()  # Korea 2000 중부원점
    r = shapefile.Reader(str(zone_zip), encoding="cp949")  # 학구도 dbf는 EUC-KR (cpg 파일)
    rows = [(s.record["HAKGUDO_ID"], shapely.to_wkb(shape(s.shape.__geo_interface__))) for s in r.iterShapeRecords() if s.record["HAKGUDO_ID"] in names.index]
    return pd.DataFrame(rows, columns=["zone_id", "wkb"]).assign(
        schools=lambda d: d["zone_id"].map(names), crs=crs, zone_date=str(link["데이터기준일자"].max())
    )


def _meters(lat1, lon1, lat2, lon2) -> float:
    """구면 직선 거리 (apt_core 학교 거리와 같은 haversine, 지구 반지름 6,371km)."""
    p1, p2, dl = np.radians(lat1), np.radians(lat2), np.radians(lon2 - lon1)
    a = np.sin((p2 - p1) / 2) ** 2 + np.cos(p1) * np.cos(p2) * np.sin(dl / 2) ** 2
    return float(2 * 6_371_000 * np.arcsin(np.sqrt(a)))


def assigned(cx: pd.DataFrame, schools: pd.DataFrame, zones: pd.DataFrame | None = None) -> pd.DataFrame:
    """cx: complex_id · lat · lon. schools: 학교 표(학교명 · 학교급구분 · 기준연도 · 좌표). 반환: complex_id · assigned_school · assigned_m · zone_date"""
    zones = pd.read_parquet(ZONES) if zones is None else zones
    s = schools[schools["학교급구분"].eq("초등학교")]
    s = s[s["기준연도"].eq(s["기준연도"].max())].drop_duplicates("학교명").set_index("학교명")
    if missing := sorted({n for z in zones["schools"] for n in z} - set(s.index)):
        raise ValueError(f"학구도 학교 {len(missing)}곳이 학교 좌표표에 없음: {missing[:5]}")
    geoms, tree = (g := shapely.from_wkb(zones["wkb"].to_numpy())), STRtree(g)
    to = Transformer.from_crs("EPSG:4326", CRS.from_wkt(zones["crs"].iloc[0]), always_xy=True)
    x, y = to.transform(cx["lon"].to_numpy(), cx["lat"].to_numpy())
    names, dist = [], []
    for xi, yi, lat, lon in zip(x, y, cx["lat"], cx["lon"], strict=True):
        p = Point(xi, yi)
        sch = sorted({n for i in tree.query(p) if geoms[i].contains(p) for n in zones["schools"].iloc[i]})
        names.append(" · ".join(sch) if sch else None)  # 공동통학구역이면 두 학교
        dist.append(min((_meters(lat, lon, s.at[n, "위도"], s.at[n, "경도"]) for n in sch), default=np.nan))
    return pd.DataFrame(
        {"complex_id": cx["complex_id"].to_numpy(), "assigned_school": names, "assigned_m": np.round(dist, 1), "zone_date": zones["zone_date"].iloc[0]}
    )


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


if __name__ == "__main__":
    z = seoul_zones(sorted(SNAPSHOTS.glob("*초등학교통학구역*.zip"))[-1], sorted(SNAPSHOTS.glob("*학구도연계정보*.csv"))[-1])
    z.to_parquet(ZONES, index=False, compression="zstd")
    print(f"통학구역 {len(z)}곳, 기준일 {z['zone_date'].iloc[0]} → {ZONES.relative_to(ROOT)}")
