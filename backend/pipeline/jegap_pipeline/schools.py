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
CAPITAL_ZONES = ROOT / "data" / "capital" / "school_zone.parquet"  # 경기 · 인천, 같은 칸
CAPITAL_PATCH = ROOT / "data" / "capital" / "school_patch.csv"  # 학교 표에 아직 없는 새 학교의 좌표 (카카오)
INCHEON = {"중구", "동구", "서구", "제물포구", "영종구", "서해구", "검단구", "미추홀구", "연수구", "남동구", "부평구", "계양구", "강화군", "옹진군"}
SNAPSHOTS = ROOT / "data" / "snapshots" / "schoolzone"
NEAR_M = 300  # 21 tag_rules '초등학교 가까움'과 같은 거리 (관행, 도보 약 5분)
OLD_TAG, NEW_TAG = "초등학교 가까움", f"배정 초등학교 {NEAR_M}m 이내"


def zones(zone_zip: Path, link_csv: Path, offices: str) -> pd.DataFrame:
    """전국 통학구역 + 학교 연계 정보 → 그 교육청(정규식, 예: '경기|인천') 초등학교 통학구역."""
    link = pd.read_csv(link_csv, encoding="cp949", dtype=str)
    link = link[link["시도교육청명"].str.contains(offices) & link["학교급구분"].eq("초등학교")]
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


def _inside(cx: pd.DataFrame, zones: pd.DataFrame) -> list[list[str]]:
    """단지마다 좌표가 들어가는 통학구역의 학교 (공동통학구역이면 두 학교, 밖이면 빈 목록)."""
    geoms, tree = (g := shapely.from_wkb(zones["wkb"].to_numpy())), STRtree(g)
    to = Transformer.from_crs("EPSG:4326", CRS.from_wkt(zones["crs"].iloc[0]), always_xy=True)
    x, y = to.transform(cx["lon"].to_numpy(), cx["lat"].to_numpy())
    points = [Point(xi, yi) for xi, yi in zip(x, y, strict=True)]
    return [sorted({n for i in tree.query(p) if geoms[i].contains(p) for n in zones["schools"].iloc[i]}) for p in points]


def assigned(cx: pd.DataFrame, schools: pd.DataFrame, zones: pd.DataFrame | None = None) -> pd.DataFrame:
    """cx: complex_id · lat · lon. schools: 학교 표(학교명 · 학교급구분 · 기준연도 · 좌표). 반환: complex_id · assigned_school · assigned_m · zone_date"""
    zones = pd.read_parquet(ZONES) if zones is None else zones
    s = schools[schools["학교급구분"].eq("초등학교")]
    s = s[s["기준연도"].eq(s["기준연도"].max())].drop_duplicates("학교명").set_index("학교명")
    if missing := sorted({n for z in zones["schools"] for n in z} - set(s.index)):
        raise ValueError(f"학구도 학교 {len(missing)}곳이 학교 좌표표에 없음: {missing[:5]}")
    names, dist = [], []
    for sch, lat, lon in zip(_inside(cx, zones), cx["lat"], cx["lon"], strict=True):
        names.append(" · ".join(sch) if sch else None)  # 공동통학구역이면 두 학교
        dist.append(min((_meters(lat, lon, s.at[n, "위도"], s.at[n, "경도"]) for n in sch), default=np.nan))
    return pd.DataFrame(
        {"complex_id": cx["complex_id"].to_numpy(), "assigned_school": names, "assigned_m": np.round(dist, 1), "zone_date": zones["zone_date"].iloc[0]}
    )


def capital_schools(schools: pd.DataFrame, patch: pd.DataFrame) -> pd.DataFrame:
    """경기 · 인천 초등학교 (가장 최근 기준연도 + 좌표 보충): name(화면 이름) · base(학구도 이름) · area · lat · lon · year.
    같은 지역에 같은 이름이 있으면 화면 이름에 시군구를 붙인다 — 삼성초등학교(안양시)."""
    s = schools[schools["학교급구분"].eq("초등학교")]
    year = int(s["기준연도"].max())
    s = s.loc[s["기준연도"].eq(year), ["학교명", "자치구", "위도", "경도"]]
    patch = patch.rename(columns={"시군구": "자치구"})[["학교명", "자치구", "위도", "경도"]]
    city = lambda d: d["학교명"] + "|" + d["자치구"].str.split().str[0]  # noqa: E731
    patch = patch[~city(patch).isin(city(s))]  # 학교 표가 따라잡은 학교는 표 값을 쓴다 (두 줄이면 판을 내다 멈춘다)
    s = pd.concat([s, patch], ignore_index=True)
    incheon = s["자치구"].isin(INCHEON) & (s["경도"] < 126.8)  # '중구'는 서울에도 있다 (서울 중구는 동경 126.96도부터)
    s = s[incheon | s["자치구"].str.contains(r"[시군](?:\s|$)")]
    area = np.where(incheon[s.index], "incheon", "gyeonggi")
    twice = pd.DataFrame({"a": area, "n": s["학교명"].to_numpy()}).duplicated(keep=False).to_numpy()
    name = s["학교명"].where(~twice, s["학교명"] + "(" + s["자치구"] + ")")
    return pd.DataFrame({"name": name, "base": s["학교명"], "area": area, "lat": s["위도"], "lon": s["경도"], "year": year}).reset_index(drop=True)


def assigned_capital(cx: pd.DataFrame, table: pd.DataFrame, zones: pd.DataFrame | None = None) -> pd.DataFrame:
    """assigned와 같은 모양. cx에는 area도 있다. table = capital_schools. 이름이 같은 학교는 단지에서 가까운 쪽, 좌표를 모르는 학교는 이름만."""
    zones = pd.read_parquet(CAPITAL_ZONES) if zones is None else zones
    known = {k: d for k, d in table.groupby(["area", "base"])}
    names, dist = [], []
    for sch, area, lat, lon in zip(_inside(cx, zones), cx["area"], cx["lat"], cx["lon"], strict=True):
        found = []
        for n in sch:
            d = known.get((area, n))
            found.append(min((_meters(lat, lon, r.lat, r.lon), r.name) for r in d.itertuples(index=False)) if d is not None else (np.nan, n))
        names.append(" · ".join(n for _, n in found) or None)
        dist.append(min((m for m, _ in found if m == m), default=np.nan))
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
    source = sorted(SNAPSHOTS.glob("*초등학교통학구역*.zip"))[-1], sorted(SNAPSHOTS.glob("*학구도연계정보*.csv"))[-1]
    for path, offices, tolerance in [(ZONES, "서울", 0), (CAPITAL_ZONES, "경기|인천", 1)]:  # 1m로 줄여도 9,970단지의 배정 학교가 모두 같았다 (7.9 → 4.3MB)
        z = zones(*source, offices)
        if tolerance:
            z["wkb"] = [shapely.to_wkb(shapely.simplify(shapely.from_wkb(w), tolerance)) for w in z["wkb"]]
        z.to_parquet(path, index=False, compression="zstd")
        print(f"통학구역 {len(z)}곳, 기준일 {z['zone_date'].iloc[0]} → {path.relative_to(ROOT)}")
