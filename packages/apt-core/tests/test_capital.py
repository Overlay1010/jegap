"""경기 · 인천 입력 (apt_core.capital)."""

import os
import shutil
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
from apt_core import capital
from apt_core.features import academy, policy
from conftest import EXTERNAL, PROCESSED, ROOT

TABLES = ROOT / "data" / "capital"


@pytest.fixture(scope="module")
def events():
    return policy.read_events(EXTERNAL / "housing_policy_events_v2.csv")


def zone(gu, designation, start, end=None):
    day = pd.Timestamp(start)
    return {"자치구": gu, "designation": designation, "start_date": day, "end_date": pd.Timestamp(end) if end else pd.NaT,
            "start_announce_date": day - pd.Timedelta(1, unit="D"), "end_announce_date": pd.NaT}  # fmt: skip


def every_kind(rows):
    """policy_state는 모든 지정 종류의 칸이 있어야 한다 → 관계없는 곳에 하나씩."""
    kinds = ["투기과열지구", "조정대상지역", "투기지역", "분양가상한제", "분양가상한제_일부동", "토허구역_구전역", "토허구역_일부동"]
    return pd.DataFrame(rows + [zone("딴 곳", k, "2020-01-01") for k in kinds])


def test_ltv_of_adjustment_only_areas(events):
    # 조정대상지역이면서 투기과열지구가 아닌 곳: 9억까지 50% · 넘는 값 30%, 2022-12-01부터 50% 하나로. 서울에는 이런 곳이 없었다
    zones = every_kind([zone("파주시", "조정대상지역", "2020-06-19"), zone("분당", "조정대상지역", "2020-06-19"), zone("분당", "투기과열지구", "2020-06-19")])
    keys = pd.DataFrame({"구": ["파주시", "파주시", "분당"], "날": pd.to_datetime(["2022-01-10", "2022-12-31", "2022-01-10"])})
    s = policy.policy_state(keys, "구", "날", events, zones)
    assert s["LTV_무주택"].tolist() == [50, 50, 40]
    price = np.array([100_000.0, 100_000.0, 80_000.0])
    assert policy.ltv_limit(s, price).tolist() == [0.5 * 90_000 + 0.3 * 10_000, 50_000, 0.4 * 80_000]


def test_academy_coordinate_box_can_be_wider():
    # 경기 · 인천 학원의 좌표 가운데 값은 서울 상자 밖이다
    edu = pd.DataFrame({"기준월": ["202012"] * 3, "상권업종소분류코드": ["P10501"] * 3, "위도": 37.35, "경도": 126.9})
    assert academy.normal_snapshots(edu) == []
    assert academy.normal_snapshots(edu, academy.CAPITAL_BOX) == ["202012"]


def test_broken_store_file_is_skipped():
    # 2025-03 상가 파일은 좌표가 통째로 어긋나 있다 (서울 학원의 위도 38.4). 경기 · 인천에서도 쓰지 않는다
    edu = pd.read_parquet(TABLES / "academy.parquet")
    seoul = pd.read_parquet(PROCESSED / "academy" / "store_education_2020_2026.parquet", columns=list(edu.columns)).astype({"기준월": str})
    edu = pd.concat([edu, seoul], ignore_index=True)
    assert "202503" in set(edu["기준월"]) and "202503" not in academy.normal_snapshots(edu, academy.CAPITAL_BOX)


# ---------------- 지수 · 지역 이름 ----------------


def test_weekly_index_before_it_starts_follows_the_parent():
    # 시군구 지수가 둘째 주부터면 첫 주는 위 지역 지수를 겹치는 첫 주의 비율(50 / 100)로 맞춰 잇는다
    raw = pd.DataFrame(
        {"주": ["20200106", "20200113"] * 3, "경로": np.repeat(["경기", "경기>경부1권", "경기>경부1권>과천시"], 2), "값": [1.0, 1.0, 80.0, 100.0, np.nan, 50.0]}
    )
    got = capital.weekly_index(raw, pd.DataFrame({"시도": ["경기"], "시군구명": ["과천시"]}))
    assert got["지수"].tolist() == [40.0, 50.0]


def test_places_without_their_own_index_use_the_province():
    """강화 · 연천 · 가평 · 양평군은 시군구 지수가 없어 시도 지수로 옮긴다 → 화면에도 그 이름을 적는다."""
    raw = pd.DataFrame({"경로": ["경기", "경기>경부1권>안양시>만안구", "인천", "인천>영종구"], "주": "20261221", "값": 100.0})
    areas = pd.DataFrame({"시도": ["경기", "경기", "인천", "인천"], "시군구명": ["양평군", "안양시 만안구", "강화군", "영종구"]})
    assert capital.index_region(raw, areas) == {"양평군": "경기", "강화군": "인천"}


@pytest.mark.parametrize(
    ("sido", "text", "want"),
    [
        ("경기", "경기도 수원시 영통구 이의동 1", "수원시"),
        ("경기", "과천 갈현동 공공주택지구", "과천시"),
        ("인천", "인천광역시 서구 원당동", "서 · 검단구"),
        ("인천", "인천 영종하늘도시 A1", "중 · 동구"),
        ("경기", "강원도 어딘가", None),
    ],
)
def test_town_of_an_announcement(sido, text, want):
    units = {"경기": ["과천시", "수원시"], "인천": ["남동구", "서 · 검단구", "중 · 동구"]}
    assert capital._town(sido, text, units[sido]) == want


# ---------------- 통째로 빈 달 ----------------
def test_month_with_an_empty_input_stops():
    # 2026-12-26: 경기 · 인천 2026-09 ~ 11월의 금리 · 심리가 통째로 빈 채 학습까지 갔다
    day = pd.Series(pd.to_datetime(["2026-09-10"] * 200 + ["2026-10-10"] * 200))
    sido = pd.Series(["경기", "인천"] * 200)
    x = np.ones((400, 2), np.float32)
    x[:150, 1] = np.nan  # 일부만 빈 것은 괜찮다 (공시가격이 없는 단지 등)
    capital.check_months(x, ["층", "기준금리"], sido, day)
    x[200:, 1] = np.where(sido[200:].eq("인천"), np.nan, 1)
    with pytest.raises(ValueError, match="인천 2026-10.*기준금리"):
        capital.check_months(x, ["층", "기준금리"], sido, day)
    capital.check_months(
        x[200:260], ["층", "기준금리"], sido[200:260].reset_index(drop=True), day[200:260].reset_index(drop=True)
    )  # 몇 건뿐이면 우연히 다 빌 수 있다


# ---------------- 규제지역 ----------------


def state(p, gu, dong, day):
    keys = pd.DataFrame({"지역": [p["areas"].get((gu, dong), gu)], "날": [pd.Timestamp(day)]})
    s = policy.policy_state(keys, "지역", "날", p["events"], p["zones"]).iloc[0]
    return tuple(int(s[c]) for c in ("조정대상지역", "투기과열지구", "토허_구전역", "LTV_무주택"))


def test_permit_zones_follow_the_notices(events):
    # 고시를 직접 읽어 정한 값 (노트북 capital_apartment/03)
    want = {
        ("성남시 분당구", "정자동", "2022-12-31"): (1, 1, 0, 50),
        ("성남시 분당구", "정자동", "2023-01-05"): (0, 0, 0, 70),
        ("성남시 분당구", "정자동", "2025-10-20"): (1, 1, 1, 40),
        ("화성시 동탄구", "청계동", "2022-01-10"): (1, 1, 0, 40),
        ("화성시 동탄구", "능동", "2022-01-10"): (1, 0, 0, 50),
        ("화성시 동탄구", "청계동", "2026-07-05"): (1, 1, 1, 40),
        ("파주시", "문산읍 선유리", "2022-01-10"): (0, 0, 0, 70),
        ("파주시", "목동동", "2022-01-10"): (1, 0, 0, 50),
        ("검단구", "당하동", "2022-01-10"): (1, 1, 0, 40),
        ("수원시 권선구", "금곡동", "2025-11-01"): (0, 0, 0, 70),
    }
    dongs = pd.DataFrame(sorted({k[:2] for k in want}), columns=["시군구명", "법정동"])
    gus = sorted({n.split(" ", 1)[1] for n in pd.read_parquet(TABLES / "gu.parquet").query("있음")["이름"]})
    zones = pd.read_csv(TABLES / "permit_zones.csv", parse_dates=["announce_date", "start_date", "end_announce_date", "end_date"])
    p = capital.permit(zones, dongs, gus, policy.read_zones(EXTERNAL / "policy_zone_status_by_gu_v2.csv"), events)
    assert {k: state(p, *k) for k in want} == want


# ---------------- 노트북과 같은 값 (원본 스냅숏이 있는 PC에서만) ----------------
SNAPSHOT = ROOT / "data" / "snapshots" / "capital" / "2026-12"


@pytest.mark.skipif(not (os.environ.get("APT_CORE_SLOW") and SNAPSHOT.exists()), reason="APT_CORE_SLOW=1이고 원본 스냅숏이 있을 때만 (약 4분)")
def test_same_as_notebooks_and_same_for_query_rows(model_config, tmp_path):
    """노트북이 만든 재료 파일과 같은 거래 · 같은 값, 그리고 학습 경로 = 질의 경로."""
    src = capital.build(capital.read(SNAPSHOT, collected(tmp_path)), pd.period_range("2021-07", "2026-12", freq="M"))
    h = src["history"].loc[lambda d: d["계약일자"].ge(capital.TRADES_FROM)].reset_index(drop=True)
    X = capital.features(h, src, model_config["features"])
    renamed = {"서울일자리거리_m": "주요일자리거리_m", "최근접큰학원가_거리_m": "최근접3대학원가_거리_m"}
    checked = set()
    for name in ("features", "policy", "building", "school"):
        want = pd.read_parquet(SNAPSHOT / "features" / f"apt_trade_{name}.parquet").rename(columns=renamed)
        assert (want["단지일련번호"].astype(str) == h["단지일련번호"]).all() if "단지일련번호" in want else len(want) == len(h)
        later = {"features": ["최근접초_거리_m", "최근접중_거리_m", "반경500m_초등학교수", "반경1km_중학교수", "반경1km_고등학교수"]}.get(
            name, []
        )  # 05가 다시 만든 칸
        for c in X.columns.intersection(want.columns).difference([*capital.CATEGORICAL, *later]):
            np.testing.assert_allclose(X[c].to_numpy(float), want[c].to_numpy(float), rtol=1e-5, atol=1e-5, err_msg=c)
            checked.add(c)
    region = pd.read_parquet(SNAPSHOT / "features" / "region_month.parquet")
    both = src["region"].merge(region, on=["기준월", "자치구"], suffixes=("", "_노트북"), validate="one_to_one")
    for c in X.columns.intersection(src["region"].columns):
        np.testing.assert_allclose(both[c].astype(float), both[f"{c}_노트북"].astype(float), rtol=1e-9, atol=1e-9, err_msg=c)
        checked.add(c)
    assert set(X.columns) - checked == {*capital.CATEGORICAL, "경과월", "월_sin", "월_cos"}

    some = h[h["거래유형"].eq("중개거래")].sample(3000, random_state=0)
    q = capital.query_rows(some.rename(columns={"계약일자": "기준일"}), src["history"])
    a, b = capital.features(q, src, model_config["features"]), X.loc[some.index]
    fixed = [c for c in a.columns if c not in ("연식", *capital.CATEGORICAL)]  # 준공년도를 고쳐 신고한 단지가 있다
    np.testing.assert_allclose(a[fixed].to_numpy(float), b[fixed].to_numpy(float), rtol=1e-5, atol=1e-5)


def collected(tmp_path):
    """수집 폴더 모양: 12월 초에 다시 받은 자료 + 저장소의 중간 표 · 서울 학원."""
    data, academy_of = tmp_path / "data", Path("v2_5year_seoul", "processed", "academy")
    shutil.copytree(ROOT / "work" / "collect" / "2026-12-04" / "data" / "external", data / "external")
    for name in ("housing_policy_events_v2.csv", "policy_zone_status_by_gu_v2.csv"):  # 손으로 관리하는 표는 수집 때마다 저장소 값으로
        shutil.copy2(EXTERNAL / name, data / "external" / name)
    shutil.copytree(TABLES, data / "capital")
    shutil.copytree(ROOT / "data" / academy_of, data / academy_of)
    return tmp_path
