"""T1 위치 4개: apt-core(역 · 출입구 · 대규모점포 · 직장인구 원천부터) ↔ v2_trade, 시점 경계 · 멈춘 원천 검사."""

import numpy as np
import pandas as pd
import pytest

from apt_core.features import location as loc
from conftest import EXTERNAL


def _known():
    return pd.read_csv(EXTERNAL / "subway_station_ids_v2.csv", dtype=str)["지하철역ID"]


@pytest.fixture(scope="module")
def src():
    st = loc.stations(pd.read_excel(EXTERNAL / "subway_stations.xlsx"))
    ent = loc.entry_points(pd.read_csv(EXTERNAL / "subway_entrances.csv", dtype={"지하철역ID": str, "출입구번호": str}), st, _known())
    stores = loc.stores(pd.read_csv(EXTERNAL / "large_scale_store.csv", encoding="cp949", low_memory=False, dtype={"관리번호": str}),
                        pd.read_csv(EXTERNAL / "large_store_coords.csv", dtype={"관리번호": str}))
    q = loc.job_quarters(pd.read_csv(EXTERNAL / "workplace_population.csv", encoding="cp949", dtype={"행정동_코드": str, "기준_년분기_코드": str}),
                         pd.read_csv(EXTERNAL / "서울시 상권분석서비스(영역-행정동).csv", encoding="cp949", dtype={"행정동_코드": str}))
    return st, ent, stores, q


@pytest.fixture(scope="module")
def got(src, v2_trade):
    return loc.compute(v2_trade, *src)


def test_matches_v2_trade(got, v2_trade):
    for c in loc.COLUMNS:
        a, b = got[c].to_numpy(float), v2_trade[c].to_numpy(float)
        assert not np.isnan(a).any() and np.array_equal(a, b), f"{c}: 최대 차 {np.nanmax(np.abs(a - b))}"


def _one(lat, lon, day):
    return pd.DataFrame({"위도": [lat], "경도": [lon], "계약일자": [pd.Timestamp(day)]})


def test_station_opening_day_boundary(src):
    # 신림선 관악산역 바로 옆: 개통 전날은 신림선이 없고, 개통 당일부터 거리가 0에 가깝다
    st = src[0]
    s = st[st["노선명"].astype(str).str.contains("신림선") & st["역사명"].astype(str).str.contains("관악산")].iloc[0]
    before = loc.compute(_one(s["위도"], s["경도"], "2022-05-27"), *src)["역세권거리_m"].iloc[0]
    on = loc.compute(_one(s["위도"], s["경도"], "2022-05-28"), *src)["역세권거리_m"].iloc[0]
    assert on < 1 < 300 < before


def test_job_quarter_boundary(src):
    # 2024Q4 → 2025-03-01부터 사용: 2025-02-28은 2024Q3 목록
    q = src[3]
    assert q.loc[q["분기"] == "20244", "사용가능일"].iloc[0] == pd.Timestamp("2025-03-01")
    assert q.loc[q["분기"] == "20243", "사용가능일"].iloc[0] == pd.Timestamp("2024-12-01")


def test_stale_sources_fail(src):
    st, ent, stores, q = src
    with pytest.raises(ValueError, match="직장인구"):          # 마지막 분기 20261 → 2026-06-01 사용 시작, 4개월 뒤
        loc.compute(_one(37.5, 127.0, "2026-10-01"), st, ent, stores.assign(최종수정시점=pd.Timestamp("2026-10-01")), q)
    with pytest.raises(ValueError, match="대규모점포 목록"):
        loc.compute(_one(37.5, 127.0, "2026-09-01"), st, ent, stores.assign(최종수정시점=pd.Timestamp("2026-06-01")), q)
    loc.compute(_one(37.5, 127.0, "2026-09-30"), *src)        # 3개월 뒤 · 목록 최신이면 통과


def test_store_without_coords_fails(src):
    st, ent, stores, q = src
    broken = stores.copy()
    i = broken.index[broken["좌표출처"].ne("실패") & broken["폐업일자"].isna() & broken["인허가일자"].lt("2020-01-01")][0]
    broken.loc[i, "좌표출처"] = "실패"
    with pytest.raises(ValueError, match="좌표가 없는 점포"):
        loc.compute(_one(37.5, 127.0, "2024-01-15"), st, ent, broken, q)


def test_new_station_id_fails(src):
    # 출입구 자료에 처음 보는 역 ID(새 개통 역)가 생기면 실패 — 기존 역 바로 옆이어도 (환승역 신설)
    st = src[0]
    ent = pd.read_csv(EXTERNAL / "subway_entrances.csv", dtype={"지하철역ID": str, "출입구번호": str})
    new = ent.head(1).assign(지하철역ID="9999999999")
    with pytest.raises(ValueError, match="새 역"):
        loc.entry_points(pd.concat([ent, new], ignore_index=True), st, _known())


def test_ignoring_time_rules_is_caught(src, got, v2_trade):
    # 시험의 시험: 개통일을 무시하거나(전체 역) 직장인구 분기를 한 달 일찍 쓰면 v2_trade와 달라져야 한다
    st, ent, stores, q = src
    st0 = st.assign(개통일=pd.NaT)
    no_open = loc.compute(v2_trade, st0, ent.assign(개통일=pd.NaT), stores, q)
    assert (no_open["역세권거리_m"] != got["역세권거리_m"]).sum() > 0
    assert (no_open["역출입구거리_m"] != got["역출입구거리_m"]).sum() > 0
    early = loc.compute(v2_trade, st, ent, stores, q.assign(사용가능일=q["사용가능일"] - pd.DateOffset(months=1)))
    assert (early["주요일자리거리_m"] != got["주요일자리거리_m"]).sum() > 0
