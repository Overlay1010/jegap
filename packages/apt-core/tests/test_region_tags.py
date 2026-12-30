"""T9 지역 흐름 · 태그 · 유사 단지: region_flow ↔ gu_trend_weekly, tags ↔ complex_tags, similar ↔ similar_complexes (31 · 21 산출물).

단지 표(06 v2_complex)도 원본부터 profile.snapshots로 만들어 비교하고(R19), 그 표로 태그 · 유사 단지를 다시 만든다 (원본 → 화면 입력 끝까지).
결측 보정용 거래 요약은 21이 쓴 V1 거래표 대신 국토부 원본(base.clean)으로 만든다 — 결과가 같다는 것까지 확인."""

import json

import numpy as np
import pandas as pd
import pytest
from apt_core import profile, similar, sources, tags
from apt_core import region_flow as rf
from conftest import EXTERNAL, PROCESSED, REFERENCE_PLATFORM, ROOT, float_eq

CLUSTER_DIR = ROOT / "models" / "clustering" / "v2"
TRAIN_END = pd.Timestamp("2026-01-01")  # 21 학습 구간 (2025-12 거래까지)
SNAPSHOTS = {"학습기준": pd.Timestamp("2025-07-01"), "최신": pd.Timestamp("2026-07-01")}  # 06 9장


def _weekly(name):
    return pd.read_csv(EXTERNAL / "rone_weekly" / name, dtype={"주": str})


@pytest.fixture(scope="module")
def weekly():
    return _weekly("apt_sale_index_weekly_gu.csv"), _weekly("apt_jeonse_index_weekly_gu.csv"), _weekly("apt_supply_demand_weekly_seoul.csv")


def _same(a: pd.DataFrame, b: pd.DataFrame):
    assert list(a.columns) == list(b.columns) and len(a) == len(b)
    assert {c: (str(a[c].dtype), str(b[c].dtype)) for c in a.columns if str(a[c].dtype) != str(b[c].dtype)} == {}
    bad = {}
    for c in a.columns:
        x, y = a[c].reset_index(drop=True), b[c].reset_index(drop=True)
        eq = (x.astype(str) == y.astype(str)) if x.dtype == object else float_eq(x, y, c) if x.dtype.kind == "f" else ((x == y) | (x.isna() & y.isna()))
        if not eq.all():
            bad[c] = int((~eq).sum())
    assert bad == {}


def test_t9_region_flow_matches_gu_trend_weekly(weekly):
    _same(rf.compute(*weekly), pd.read_parquet(ROOT / "models" / "classification" / "v2" / "gu_trend_weekly.parquet"))


def test_region_flow_fails_on_gap(weekly):
    # 구 하나가 빠진 주가 있으면 shift가 그 구만 다른 간격이 된다 → 실패
    sale = weekly[0]
    with pytest.raises(ValueError, match="빈 칸"):
        rf.compute(sale.drop(sale.index[(sale["자치구"] == "강남구")][-3]), *weekly[1:])
    with pytest.raises(ValueError, match="주 목록이 다름"):
        rf.compute(sale, weekly[1][weekly[1]["주"] != weekly[1]["주"].max()], weekly[2])


@pytest.fixture(scope="module")
def src():
    return sources.load(ROOT, pd.period_range("2021-07", "2026-08", freq="M"))


@pytest.fixture(scope="module")
def built(src):
    # 06은 _학습기준 공시를 2024년으로 직접 넣었다 (모델 규칙이면 2025-07-01 = 2025년 공시) → 대조할 때만 같은 값을 준다
    return profile.snapshots(src, SNAPSHOTS, SNAPSHOTS["학습기준"], official_year={"학습기준": 2024})


def _trades(src):
    h = src["history"]
    return h.assign(전용면적=h["전용면적"].astype(float), 층=pd.to_numeric(h["층"]))[["단지일련번호", "거래월일자", "전용면적", "층"]]


def test_r19_profile_matches_v2_complex(built):
    # 원본 → 단지 표 77열이 v2_complex와 같다. 빼는 열: 유치원 · 응급의료기관(어디에도 안 씀). 다른 열은 대규모점포 _최신 하나 (아래)
    ref = pd.read_parquet(PROCESSED / "v2_complex.parquet").sort_values("단지일련번호").reset_index(drop=True)
    assert sorted(set(ref.columns) - set(built.columns)) == ["유치원거리_m_최신", "유치원거리_m_학습기준", "응급의료기관거리_m"]
    assert set(built.columns) <= set(ref.columns)
    cols = [c for c in ref.columns if c in built.columns and c != "대규모점포거리_m_최신"]
    _same(built[cols], ref[cols])


def test_r19_store_latest_rule(built, src):
    # 06 _최신 대규모점포는 날짜 규칙이 아니라 '현재 영업/정상 · 정상영업' 목록으로 계산했다 → 그 목록이면 완전히 같고,
    # 단지 표는 모델 Feature와 같은 날짜 규칙을 쓴다 (2026-07-01에 날짜상 영업 중인데 지금 상태가 정상이 아닌 점포 9곳 차이)
    from apt_core.features import location as loc
    from sklearn.neighbors import BallTree

    ref = pd.read_parquet(PROCESSED / "v2_complex.parquet").sort_values("단지일련번호").reset_index(drop=True)
    stores = src["location"][2]
    now = stores[stores["영업상태명"].eq("영업/정상") & stores["상세영업상태명"].eq("정상영업")]
    d = (
        BallTree(np.radians(now[["위도", "경도"]].to_numpy()), metric="haversine").query(np.radians(built[["위도", "경도"]].to_numpy()), k=1)[0][:, 0]
        * 6_371_000
    )
    assert float_eq(np.where(d < 1, 0, d), ref["대규모점포거리_m_최신"], "대규모점포거리_m_최신(현재 영업 목록)").all()
    act = loc._active_stores(stores, SNAPSHOTS["최신"])
    assert set(now["관리번호"]) < set(act["관리번호"]) and len(set(act["관리번호"]) - set(now["관리번호"])) == 9
    assert int((~float_eq(built["대규모점포거리_m_최신"], ref["대규모점포거리_m_최신"], "대규모점포거리_m_최신(날짜 규칙)")).sum()) == 153


@pytest.fixture(scope="module")
def complex_table(src, built):
    # 원본 → 단지 표(profile) → 태그 · 유사 단지 입력. 첫거래월 · 학습단지는 21 학습 구간 기준
    return tags.complex_table(built, _trades(src), TRAIN_END)


def test_t9_tags_match_complex_tags(complex_table):
    year = json.load(open(CLUSTER_DIR / "tag_rules.json", encoding="utf-8"))["snapshot_year"]
    _same(tags.complex_tags(complex_table, year), pd.read_parquet(CLUSTER_DIR / "complex_tags.parquet"))


def test_rebuild_age_boundaries():
    # 서울 정비조례 별표1 경계 (21 셀 11과 같은 7건): 5층 이상 1985년 준공 28년, 1986년 준공 30년, 4층 이하 1990년 준공 29년
    for built_year, floors, year, expect in [
        (1981, 5, 2001, True),
        (1985, 12, 2012, False),
        (1985, 12, 2013, True),
        (1986, 15, 2015, False),
        (1986, 15, 2016, True),
        (1990, 4, 2019, True),
        (1991, 3, 2020, False),
    ]:
        assert (year - built_year >= tags.rebuild_age_required(built_year, floors)) == expect, (built_year, floors, year)


def test_t9_similar_matches_similar_complexes(complex_table):
    order = pd.read_parquet(PROCESSED / "v2_complex.parquet")["단지일련번호"]
    fit = similar.fit_space(tags.view(complex_table, "학습기준").loc[lambda v: v["학습단지"]])
    target = tags.view(complex_table, "최신").loc[order]
    got, ref = similar.neighbors(fit, target), pd.read_parquet(CLUSTER_DIR / "similar_complexes.parquet")
    if REFERENCE_PLATFORM:
        _same(got, ref)
        return
    # 다른 플랫폼: 거리 끝자리가 달라 거리가 같은 후보(Feature가 완전히 같은 단지 등)끼리 순서가 바뀔 수 있다 (2026-12-01 Linux x64:
    # 78,710행 중 378행, 모두 거리 차 ≤ 2.2e-16). 이웃이 다른 행은 저장본 이웃까지의 거리가 고른 이웃과 같아야 한다 = 동률 순서만 다름
    _same(got.drop(columns="유사단지일련번호"), ref.drop(columns="유사단지일련번호"))
    swap = got["유사단지일련번호"].to_numpy() != ref["유사단지일련번호"].to_numpy()
    Z = pd.DataFrame(similar.space(fit, target), index=target.index)
    d_ref = np.linalg.norm(Z.loc[ref.loc[swap, "유사단지일련번호"]].to_numpy() - Z.loc[ref.loc[swap, "단지일련번호"]].to_numpy(), axis=1)
    print(f"유사 단지 동률 순서 차이: {int(swap.sum())}행")
    assert float_eq(d_ref, got.loc[swap, "거리"], "동률 이웃 거리").all()


def test_complex_without_trades_fails():
    cx = pd.read_parquet(PROCESSED / "v2_complex.parquet")
    with pytest.raises(ValueError, match="거래 기록이 없는 단지"):
        tags.complex_table(cx, pd.DataFrame({"단지일련번호": ["11110-101"], "거래월일자": [TRAIN_END], "전용면적": [84.0], "층": [5]}), TRAIN_END)


def test_flow_rank_is_counted_inside_the_area():
    """서울이 아닌 지역: 지역 목록과 '많이 오른 곳' 수를 받는다 (2026-12-29)."""
    weeks = pd.date_range("2026-11-02", periods=6, freq="W-MON").strftime("%Y%m%d")
    long = lambda up: pd.DataFrame([(g, w, 100 * (1 + u) ** i) for g, u in up.items() for i, w in enumerate(weeks)], columns=["자치구", "주", "지수"])  # noqa: E731
    regions = {"과천시": "경기 경부1권", "안양시 만안구": "경기 경부1권", "양주시": "경기 경원권"}
    sd = pd.DataFrame([(r, w, 101.0, 99.0) for r in set(regions.values()) for w in weeks], columns=["권역", "주", "매매수급", "전세수급"])
    up = {"과천시": 0.02, "안양시 만안구": 0.01, "양주시": -0.01}
    t = rf.compute(long(up), long(dict.fromkeys(regions, 0.0)), sd, regions, top_n=1)
    last = t[t["주"].eq(t["주"].max())].set_index("자치구")
    assert last["4주순위"].to_dict() == {"과천시": 1, "안양시 만안구": 2, "양주시": 3}
    assert last["최근많이오른구"].to_dict() == {"과천시": True, "안양시 만안구": False, "양주시": False} and last["매매수급"].eq(101).all()
