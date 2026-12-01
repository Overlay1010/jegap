"""T1 V1 기본 정제 · 기본 Feature 10개: apt-core ↔ v2_trade.parquet."""

import numpy as np
import pandas as pd
import pytest

from apt_core.features import base
from conftest import EXTERNAL, PROCESSED, assert_float_equal


@pytest.fixture(scope="module")
def cleaned():
    return base.clean(pd.read_parquet(PROCESSED / "apt_trade_raw.parquet"))


@pytest.fixture(scope="module")
def computed(cleaned):
    return base.compute(cleaned, pd.read_csv(EXTERNAL / "geocode_cache.csv", encoding="utf-8-sig"))


def test_clean_rows_and_ids_match(cleaned, v2_trade):
    t = v2_trade.sort_values("transaction_id").reset_index(drop=True)
    assert len(cleaned) == len(t) == 234_302
    assert cleaned["transaction_id"].equals(t["transaction_id"].astype(cleaned["transaction_id"].dtype))
    for c in ("단지일련번호", "시군구명", "법정동"):
        assert (cleaned[c].astype(str).str.strip().values == t[c].astype(str).values).all(), c
    assert (cleaned["계약일자"].values == pd.to_datetime(t["계약일자"]).values).all()
    assert (cleaned["거래월일자"].values == pd.to_datetime(t["거래월일자"]).values).all()


@pytest.mark.parametrize("col", base.COLUMNS)
def test_features_match_notebook(computed, v2_trade, col):
    t = v2_trade.sort_values("transaction_id").reset_index(drop=True)
    a, b = computed[col], t[col]
    if b.dtype == object:
        assert (a.fillna("<NA>").astype(str).values == b.fillna("<NA>").astype(str).values).all(), col
        return
    assert_float_equal(a, b, col)


def test_elapsed_month_is_fixed_to_base(cleaned, computed):
    # 서빙 데이터 범위가 바뀌어도 경과월 기준은 2021-07 고정 (V1은 데이터 첫 달 기준이라 범위가 바뀌면 값이 밀린다)
    later = cleaned[cleaned["계약일자"] >= "2024-01-01"]
    again = base.compute(later, pd.read_csv(EXTERNAL / "geocode_cache.csv", encoding="utf-8-sig"))
    assert again["경과월"].equals(computed.loc[later.index, "경과월"])


def test_missing_geocode_fails(cleaned):
    cache = pd.read_csv(EXTERNAL / "geocode_cache.csv", encoding="utf-8-sig")
    one = cleaned.iloc[[0]]
    with pytest.raises(ValueError, match="지오코딩"):
        base.compute(one, cache[cache["검색주소"] != base.search_address(one).iloc[0]])


def test_platform_tolerance_still_catches_changes(monkeypatch):
    # 시험의 시험: 다른 플랫폼용 ULP 허용(conftest.float_eq)이 끝자리 차이만 넘기고 실제 값 변화(상대 1e-6)는 잡는다
    import conftest
    monkeypatch.setattr(conftest, "REFERENCE_PLATFORM", False)
    a = np.array([1000.0, 0.5, 1e-17, 0.0])
    assert conftest.float_eq(a, a + 100 * np.spacing(a)).all()
    assert conftest.float_eq([1000.0, 1e-17], [1000.0, 1e-17 + 1e-10]).all()   # 0 근처: 열 최댓값의 1e-12 이내
    assert not conftest.float_eq(a[:2], a[:2] * (1 + 1e-6)).any()
    assert not conftest.float_eq([1000.0, 1e-17], [1000.0, 1e-3])[1]   # 0 근처 값이 열 크기 대비 1e-6만큼 바뀌면 실패
    assert not conftest.float_eq([0.0], [1e-300]).any() and conftest.float_eq([np.nan], [np.nan]).all()
