"""T1 전세 · 월세 18열 + 구 × 월 15열: apt-core(국토부 전월세 원본부터) ↔ v2_trade · v2_region_month."""

import numpy as np
import pandas as pd
import pytest

from apt_core.features import base, market, rent
from conftest import PROCESSED


def _same(a, b, name):
    a, b = np.asarray(a, float), np.asarray(b, float)
    assert np.array_equal(np.isnan(a), np.isnan(b)), f"{name}: 결측 위치 다름"
    ok = ~np.isnan(a)
    assert np.array_equal(a[ok], b[ok]), f"{name}: 최대 차 {np.abs(a[ok] - b[ok]).max()}"


@pytest.fixture(scope="module")
def cleaned():
    return base.clean(pd.read_parquet(PROCESSED / "apt_trade_raw.parquet"))


@pytest.fixture(scope="module")
def inputs(cleaned):
    r, j = rent.clean(pd.read_parquet(PROCESSED / "apt_rent_raw.parquet"))
    pool = market.trade_pool(cleaned, pd.read_parquet(PROCESSED / "apt_trade_warmup_raw.parquet"))
    return r, j, pool[["법정동시군구코드", "법정동", "거래월일자", "평당가"]]


@pytest.fixture(scope="module")
def full(inputs):
    return rent.tables(*inputs)


def test_matches_v2_trade(cleaned, full, v2_trade):
    assert len(cleaned) == len(v2_trade) and (cleaned["transaction_id"].to_numpy() == v2_trade["transaction_id"].to_numpy()).all()
    got = rent.compute(cleaned, *full)
    assert len(rent.COLUMNS) == 18 and len(rent.MODEL_COLUMNS) == 15
    for c in rent.COLUMNS:
        if c.startswith("전세피처출처"):
            assert (got[c].to_numpy() == v2_trade[c].astype(str).to_numpy()).all(), c
        else:
            _same(got[c], v2_trade[c], c)


def test_matches_v2_region_month(full):
    gm = rent.region_month(full[0])
    gm = gm.assign(자치구=gm["sggCd"].map(base.SEOUL_GU)).rename(columns={"거래월일자": "예측시점"})
    ref = pd.read_parquet(PROCESSED / "v2_region_month.parquet")
    cols = [c for c in gm.columns if c.startswith("구_")]
    assert len(cols) == 15
    g = ref[["자치구", "예측시점"]].merge(gm, on=["자치구", "예측시점"], how="left", validate="one_to_one")
    for c in cols:
        _same(g[c], ref[c], c)


def _truncation_diff(inputs, cleaned, m, lag):
    # 질의 달 m: m-2월까지의 전월세 · 매매만 남기고 패널은 until=m으로 잇는다 (서빙과 같은 상황)
    r, j, s = inputs
    cut = m - pd.DateOffset(months=2)
    targets = cleaned[cleaned["거래월일자"].eq(m)]
    whole = rent.compute(targets, *rent.tables(r, j, s, lag=lag), lag=lag)
    part = rent.compute(targets, *rent.tables(r[r["거래월일자"] <= cut], j[j["거래월일자"] <= cut], s[s["거래월일자"] <= cut],
                                             until=m, lag=lag), lag=lag)
    bad = 0
    for c in whole.columns:
        if c.startswith("전세피처출처"):
            bad += int((whole[c].to_numpy() != part[c].to_numpy()).sum())
        else:
            bad += int((~np.isclose(whole[c].to_numpy(float), part[c].to_numpy(float), equal_nan=True)).sum())
    return bad


@pytest.mark.parametrize("m", ["2022-03-01", "2024-12-01", "2026-06-01"])
def test_ignores_unreported_months(inputs, cleaned, m):
    assert _truncation_diff(inputs, cleaned, pd.Timestamp(m), rent.TRADE_LAG) == 0


def test_shorter_lag_is_caught(inputs, cleaned):
    assert _truncation_diff(inputs, cleaned, pd.Timestamp("2024-12-01"), 1) > 0
