"""서빙 `complex` · `similar_complex` 표 (설계 3-2, S2 ①): 단지 프로필 · 규칙 태그 · 비교해 볼 만한 단지 5개.

계산은 apt-core profile → tags → similar (T9 · R19로 21 산출물과 일치 확인된 경로). 시점은 21과 같다 (models/clustering/v2/cluster_config.json):
태그 · 화면 표시 = `_최신`(2026-07-01), 유사 단지 거리 공간 = `_학습기준`(2025-07-01)의 학습 단지(첫 거래 < 2026-01).
세대수는 여러 필지에 걸친 단지를 합친 값(facts.households)을 화면 · 태그 · 유사 단지에 쓴다. 모델 입력(src["attrs"])은 학습 때와 같은 대장 값 그대로다.
`monthly`는 최신 시점을 그달 1일로 옮긴다 (화면 표시 · 태그). 유사 단지 거리 공간(학습기준 · 학습 단지)은 21 모델 그대로 둔다.
"""

from __future__ import annotations

import json
from pathlib import Path

import pandas as pd
from apt_core import profile, similar, tags
from apt_core.features.complex import complexes_of
from shapely.geometry import Point, shape
from shapely.strtree import STRtree

from jegap_pipeline import facts, schools
from jegap_pipeline.collect import ROOT

DONG_GEOJSON = ROOT / "data" / "external" / "boundary" / "seoul_dong.geojson"

SNAPSHOTS = {"학습기준": pd.Timestamp("2025-07-01"), "최신": pd.Timestamp("2026-07-01")}
SNAPSHOT_YEAR = {"학습기준": 2025, "최신": 2026}  # tag_rules.json snapshot_year
TRAIN_END = pd.Timestamp("2026-01-01")


def _address(raw: pd.DataFrame) -> pd.DataFrame:
    """단지마다 가장 많이 기록된 지번 · 도로명 주소 (원본 실거래 표기)."""
    r = raw.assign(complex_id=raw["단지일련번호"].astype(str))
    num = lambda a, b: a.astype("Int64").astype(str) + b.astype("Int64").map(lambda x: "" if pd.isna(x) or x == 0 else f"-{x}")  # noqa: E731
    r["jibun"] = r["법정동"].str.strip() + " " + r["지번"].astype(str).str.strip()
    r["road"] = (r["도로명"].fillna("").str.strip() + " " + num(r["도로명건물본번호코드"], r["도로명건물부번호코드"])).where(r["도로명"].notna())
    pick = lambda s: s.dropna().mode().iloc[0] if s.notna().any() else None  # noqa: E731
    return r.groupby("complex_id").agg(address_jibun=("jibun", pick), address_road=("road", pick))


def dong_codes(cx: pd.DataFrame, dong_geojson: Path = DONG_GEOJSON) -> pd.Series:
    """단지 좌표가 들어가는 법정동 코드 (웹 지도 동 말풍선, 설계 5-1). 동 이름만으로는 다른 구의 같은 이름 동과 섞인다. 경계 밖이면 None."""
    feats = json.loads(Path(dong_geojson).read_text(encoding="utf-8"))["features"]
    geoms = [shape(f["geometry"]) for f in feats]
    tree = STRtree(geoms)

    def one(lat, lon):
        p = Point(lon, lat)
        return next((feats[i]["properties"]["emd_cd"] for i in tree.query(p) if geoms[i].contains(p)), None)

    return pd.Series([one(la, lo) for la, lo in zip(cx["lat"], cx["lon"], strict=True)], index=cx.index, dtype=object)


def build(src: dict, raw_trades: pd.DataFrame, kapt: pd.DataFrame, latest: pd.Timestamp = SNAPSHOTS["최신"]) -> tuple[pd.DataFrame, pd.DataFrame]:
    """kapt = facts.kapt_table (세대수 · 세대당 주차를 맞대 보는 자료)."""
    built = profile.snapshots(src, {**SNAPSHOTS, "최신": latest}, SNAPSHOTS["학습기준"])
    h = src["history"]
    lot = complexes_of(h).set_index("단지일련번호")["lot"]
    named = pd.DataFrame({"lot": built["단지일련번호"].map(lot), "name": built["단지명"], "households": built["세대수"]})
    built["세대수"] = facts.households(named, src["title"], kapt)
    trades = h.assign(전용면적=h["전용면적"].astype(float), 층=pd.to_numeric(h["층"]))[["단지일련번호", "거래월일자", "전용면적", "층"]]
    table = tags.complex_table(built, trades, TRAIN_END)
    tg = tags.complex_tags(table, SNAPSHOT_YEAR).set_index("단지일련번호")
    t = table.set_index("단지일련번호")
    cx = pd.DataFrame(
        {
            "name": t["단지명"].astype(str),
            "gu": t["시군구명"],
            "dong": t["법정동"],
            "lat": t["위도"],
            "lon": t["경도"],
            "households": t["세대수"].astype("Int64"),
            "top_floor": t["최고층"].astype("Int64"),
            "built_year": t["건축년도"].astype("Int64"),
            "tags": tg["태그_최신"],
            "rebuild_stage": tg["재건축_단계명_최신"],
            "main_complex": tg["주요단지"],
            "station_exit_m": t["역출입구거리_m_최신"],
            "elementary_school": t["최근접초_학교명"],
            "elementary_m": t["최근접초_거리_m"],
        }
    )
    # 배정 초등학교(학구도)와 태그 바꾸기 — '가장 가까운 학교'가 배정 학교가 아닌 경우가 있어서 (schools 모듈 설명, 2026-12-04)
    a = schools.assigned(cx.reset_index(names="complex_id")[["complex_id", "lat", "lon"]], src["schools"]).set_index("complex_id")
    cx["assigned_school"], cx["assigned_school_m"], cx["school_zone_date"] = a["assigned_school"], a["assigned_m"], a["zone_date"]
    cx["tags"] = schools.retag(cx["tags"], cx["assigned_school_m"])
    cx["dong_code"] = dong_codes(cx)
    register = src["attrs"].set_index("단지일련번호")["세대당_주차"]
    cx["parking_per_household"] = facts.parking(cx[["households"]].assign(lot=lot, register=register), kapt)
    cx = cx.join(_address(raw_trades))
    cx.index.name = "complex_id"
    fit = similar.fit_space(tags.view(table, "학습기준").loc[lambda v: v["학습단지"]])
    nb = similar.neighbors(fit, tags.view(table, "최신"))
    nb = nb.rename(columns={"단지일련번호": "complex_id", "범위": "scope", "순위": "rank", "유사단지일련번호": "similar_id", "거리": "distance"})
    nb["scope"] = nb["scope"].map({"같은 구": "same_gu", "서울 전체": "seoul"})
    return cx.reset_index(), nb
