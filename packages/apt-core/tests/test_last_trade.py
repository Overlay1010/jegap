"""T1 직전 거래 · 시세 보정: apt-core 계산 ↔ v2_trade.parquet (질의일 = 계약일)."""

import numpy as np
import pandas as pd
import pytest
from apt_core.features import last_trade
from conftest import assert_float_equal, float_eq


@pytest.fixture(scope="module")
def computed(v2_trade, trades_raw, weekly_index):
    ref = last_trade.build_reference(trades_raw)
    q = v2_trade[["단지일련번호", "전용면적", "시군구명", "계약일자"]]
    return last_trade.compute(q, ref, weekly_index, date_col="계약일자")


@pytest.mark.parametrize("col", last_trade.COLUMNS)
def test_matches_notebook_exactly(computed, v2_trade, col):
    assert_float_equal(computed[col], v2_trade[col], col)


def test_point_in_time_visible_only_after_report_lag(computed):
    # 06 시점 검증: 직전 거래는 모두 질의일 30일 전 이전
    assert (computed["직전거래_경과일"].dropna() >= last_trade.REPORT_DAYS).all()


def test_shorter_lag_must_fail(v2_trade, trades_raw, weekly_index, monkeypatch):
    # 시험의 시험: 신고 기한을 29일로 줄이면 결과가 달라져야 한다 (누출 검사가 실제로 동작)
    sample = v2_trade.sample(5_000, random_state=0)
    q = sample[["단지일련번호", "전용면적", "시군구명", "계약일자"]]
    monkeypatch.setattr(last_trade, "REPORT_DAYS", 29)
    leaky = last_trade.compute(q, last_trade.build_reference(trades_raw), weekly_index)
    assert not np.array_equal(leaky["직전거래가_동일면적"].to_numpy(float), sample["직전거래가_동일면적"].to_numpy(float), equal_nan=True)


def test_query_date_path_matches_rows(v2_trade, trades_raw, weekly_index):
    # 질의 경로 = 거래 경로: 같은 (단지 · 면적 · 계약일) 1행 질의가 학습 행과 같다
    ref = last_trade.build_reference(trades_raw)
    rows = v2_trade[v2_trade["데이터구분"].eq("test")].sample(50, random_state=1)
    for _, r in rows.iterrows():
        one = last_trade.compute(r.to_frame().T[["단지일련번호", "전용면적", "시군구명", "계약일자"]], ref, weekly_index)
        for c in last_trade.COLUMNS:
            a, b = float(one[c].iloc[0]), float(r[c])
            assert float_eq([a], [b], c)[0], (r["transaction_id"], c, a, b)


def test_stale_weekly_index_fails(v2_trade, trades_raw, weekly_index):
    q = v2_trade.iloc[[0]][["단지일련번호", "전용면적", "시군구명"]].assign(계약일자=pd.Timestamp("2027-03-01"))
    with pytest.raises(ValueError, match="주간 지수"):
        last_trade.compute(q, last_trade.build_reference(trades_raw), weekly_index)


def test_cheap_last_flags_only_while_the_odd_deal_is_the_last_one():
    # 한솔마을 6단지 모양 (노트북 capital_apartment/10 · 11): 시세 11억에 5억 9,600만 원 거래 → 공개된 날부터 다음 거래가 공개되기 전까지만
    days = pd.to_datetime(["2026-01-05", "2026-01-20", "2026-02-01", "2026-03-18", "2026-04-10"])
    deals = pd.DataFrame(
        {
            "단지일련번호": "A",
            "전용면적": 37.4,
            "거래금액": ["110,000", "111,000", "112,000", "59,600", "103,000"],
            "층": 5,
            "해제여부": "",
            "거래유형": "중개거래",
        }
    )
    deals = deals.assign(계약년도=days.year, 계약월=days.month, 계약일=days.day)
    weekly = pd.DataFrame({"주": pd.date_range("2025-12-01", "2026-06-29", freq="7D"), "자치구": "분당구", "지수": 100.0})
    ask = pd.to_datetime(["2026-03-10", "2026-04-16", "2026-04-17", "2026-05-09", "2026-05-10"])
    q = pd.DataFrame({"단지일련번호": "A", "전용면적": 37.4, "시군구명": "분당구", "기준일": ask})
    q = pd.concat([q, q.iloc[[0]].assign(단지일련번호="거래 없음")], ignore_index=True)
    ref = last_trade.build_reference(deals)
    assert last_trade.cheap_last(q, ref, weekly, "기준일").tolist() == [False, False, True, True, False, False]
    # 시세가 그만큼 내렸다면 이상한 거래가 아니다
    fallen = weekly.assign(지수=np.where(weekly["주"].ge("2026-02-16"), 55.0, 100.0))
    assert not last_trade.cheap_last(q, ref, fallen, "기준일").any()
