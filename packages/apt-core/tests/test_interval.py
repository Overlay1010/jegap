"""T6 범위 · 등급: apt-core interval · grade ↔ 11 노트북 산출물(interval_table.csv · test_predictions.parquet) · r11_interval5(흐름 구간 채택)."""

import numpy as np
import pandas as pd
import pytest
from apt_core.models import grade as gr
from apt_core.models import interval as iv
from conftest import MODEL_DIR, ROOT, float_eq

EXP = ROOT / "notebook" / "v2_5year_notebook" / "model" / "regression" / "v2_experiments"
VALID = pd.period_range("2025-07", "2025-12", freq="M")
TEST = pd.period_range("2026-01", "2026-06", freq="M")
OLD = ["단지", "가격대"]  # 11 노트북 규칙 (interval_table.csv)


@pytest.fixture(scope="module")
def oof(v2_trade, model_config):
    o = pd.read_parquet(MODEL_DIR / "oof_predictions.parquet")
    o["월"] = pd.PeriodIndex(o["월"].astype(str), freq="M")
    t = v2_trade.set_index("transaction_id").loc[o["transaction_id"], ["단지일련번호", "계약일자"]]
    o["단지일련번호"], o["계약일자"] = t["단지일련번호"].to_numpy(), pd.to_datetime(t["계약일자"]).to_numpy()
    ref = o[o["거래유형"].ne("직거래")]
    o["흐름"] = iv.flow_band(iv.recent_residual(o.assign(기준일=o["계약일자"]), ref)["단지_최근잔차"])
    return o


@pytest.fixture(scope="module")
def icfg(model_config):
    return model_config["interval"]


def test_oof_labels_match_notebook(oof, v2_trade, icfg):
    # OOF 표의 가격대(예측가 기준) · 단지(그 달 학습 거래에 있던 단지 = 기존) 정의를 apt-core 함수로 다시 만들면 같다 (r11_rolling3)
    assert (iv.price_band(oof["p"], icfg["price_band_억"]) == oof["가격대"].to_numpy()).all()
    per = pd.to_datetime(v2_trade["거래월일자"]).dt.to_period("M")
    for m in [pd.Period("2022-01", "M"), pd.Period("2025-09", "M"), pd.Period("2026-06", "M")]:
        rows = oof[oof["월"].eq(m)]
        assert (iv.complex_kind(rows["단지일련번호"], v2_trade.loc[(per <= m - 2).to_numpy(), "단지일련번호"]) == rows["단지"].to_numpy()).all()


def test_t6_serving_table_matches_interval_table(oof, icfg):
    # 11이 저장한 2026-08 서빙 범위표 (단지 × 가격대, 창 3개월, 8 · 92%) — 분위수 완전 일치
    q, _ = iv.table(oof, pd.Period(icfg["table_month"], "M"), OLD, icfg["alpha"], icfg["window_months"])
    ref = pd.read_csv(MODEL_DIR / "interval_table.csv", encoding="utf-8-sig", float_precision="round_trip").set_index(OLD)
    q = q.reindex(ref.index)
    assert np.array_equal(q["lo"].to_numpy(), ref["lo"].to_numpy()) and np.array_equal(q["hi"].to_numpy(), ref["hi"].to_numpy())
    assert float_eq(np.exp(q["lo"]), ref["적정가 하한 배수"], "적정가 하한 배수").all()


def test_t6_test_predictions_and_grades(oof, icfg):
    # 11 Test 평가(test_predictions.parquet): 달마다 붙인 lo · hi와 등급이 apt-core와 같다 (등급 분포 = 11 8장)
    saved = pd.read_parquet(MODEL_DIR / "test_predictions.parquet").set_index("transaction_id")
    parts = []
    for m in TEST:
        rows = oof[oof["월"].eq(m)]
        parts.append(rows.join(iv.attach(rows, *iv.table(oof, m, OLD, icfg["alpha"], icfg["window_months"]), OLD)))
    got = pd.concat(parts).set_index("transaction_id").loc[saved.index]
    assert np.array_equal(got["lo"].to_numpy(), saved["lo"].to_numpy()) and np.array_equal(got["hi"].to_numpy(), saved["hi"].to_numpy())
    g = gr.grade(got["r"], got["lo"], got["hi"], got["단지"])
    assert (g == saved["등급"].to_numpy()).all() and len(saved) == 39_569


def test_grade_boundaries():
    # 반폭 경계: hi = 0.1이면 r = 0.2까지 다소 고평가, 넘으면 고평가 / lo = -0.1이면 r = -0.2까지 다소 저평가. 신규는 참고용
    r = [0.0, 0.1, 0.2, 0.2001, -0.1, -0.2, -0.2001, 0.5]
    kind = ["기존"] * 7 + ["신규"]
    assert gr.grade(r, [-0.1] * 8, [0.1] * 8, kind).tolist() == ["적정", "적정", "다소 고평가", "고평가", "적정", "다소 저평가", "저평가", gr.NO_GRADE]
    with pytest.raises(ValueError, match="결측"):
        gr.grade([np.nan], [-0.1], [0.1], ["기존"])


def _evaluate(oof, months, seg, icfg):
    mk = oof["거래유형"].eq("중개거래")
    parts = []
    for m in months:
        rows = oof[mk & oof["월"].eq(m)]
        parts.append(rows.join(iv.attach(rows, *iv.table(oof, m, seg, icfg["alpha"], icfg["window_months"]), seg)))
    r = pd.concat(parts)
    return r.assign(포함=(r["r"] >= r["lo"]) & (r["r"] <= r["hi"]), 폭=(np.exp(r["hi"]) - np.exp(r["lo"])) * 100)


def test_t6_flow_rule_matches_r11_interval5(oof, icfg):
    # 흐름 구간 채택 규칙(r11_interval5, 기준 결과 전 고정 2026-11-13): 단지 최근 잔차 · 흐름 구간이 같고 Valid 포함률 · 폭이 같다
    assert icfg["segments"] == ["단지", "가격대", "흐름"]
    cand = pd.read_csv(EXP / "r11_interval5_candidates.csv", encoding="utf-8-sig").set_index("후보")
    for name, seg in [("현재 (단지 × 가격대)", OLD), ("+ 흐름구간", icfg["segments"])]:
        v = _evaluate(oof, VALID, seg, icfg)
        assert np.isclose(v["포함"].mean() * 100, cand.loc[name, "Valid 포함률%"], rtol=0, atol=1e-9)
        assert np.isclose(v["폭"].mean(), cand.loc[name, "Valid 폭%"], rtol=0, atol=1e-9)
    # 점검 표(현재 규칙 · Valid · 기존 단지)의 흐름 구간 행: 건수 · 포함률이 같다 → 단지 최근 잔차 계산이 같다는 증거
    seg5 = pd.read_csv(EXP / "r11_interval5.csv", encoding="utf-8-sig")
    seg5 = seg5[seg5["점검"].eq("흐름구간")].set_index("구간")
    e = _evaluate(oof, VALID, OLD, icfg)
    e = e[e["단지"].eq("기존")]
    got = e.groupby("흐름")["포함"].agg(["size", "mean"])
    assert got["size"].to_dict() == seg5["n"].to_dict()
    assert np.allclose(got["mean"].reindex(seg5.index) * 100, seg5["포함률%"], rtol=0, atol=1e-9)
    # Test는 채택 뒤 확인만 (r11_interval5_output: 중개 81.3% · 기존 81.4% · 폭 16.6%)
    t = _evaluate(oof, TEST, icfg["segments"], icfg)
    assert (round(t["포함"].mean() * 100, 1), round(t.loc[t["단지"].eq("기존"), "포함"].mean() * 100, 1), round(t["폭"].mean(), 1)) == (81.3, 81.4, 16.6)


def test_recent_residual_uses_only_reported_trades(oof):
    # 시험의 시험: 기준일을 계약일로 두면 자기 거래(계약일 = d)는 d-30 창 밖이라 안 들어간다. 창 끝을 d로 늘리면 값이 달라져야 한다
    rows = oof[oof["월"].eq(pd.Period("2025-10", "M"))].head(3000)
    ref = oof[oof["거래유형"].ne("직거래")]
    a = iv.recent_residual(rows.assign(기준일=rows["계약일자"]), ref)
    old = iv.FLOW_LAG
    try:
        iv.FLOW_LAG = 0
        b = iv.recent_residual(rows.assign(기준일=rows["계약일자"]), ref)
    finally:
        iv.FLOW_LAG = old
    assert (a["단지_최근잔차_건수"].fillna(0) <= b["단지_최근잔차_건수"].fillna(0)).all()
    assert not np.allclose(a["단지_최근잔차"].fillna(9), b["단지_최근잔차"].fillna(9))


def test_empty_window_fails(oof, icfg):
    with pytest.raises(ValueError, match="중개거래 OOF가 없음"):
        iv.table(oof, pd.Period("2021-09", "M"), OLD, icfg["alpha"], icfg["window_months"])


def test_reference_rule_matches_design(oof, v2_trade, icfg):
    # 참고용 규칙(설계 6-6 ①): 기존 단지 · 같은 면적 직전 거래 1년 넘음 · 없음 → Test 중개 2,674건 · 채택 범위 포함률 67.4% · 폭 21.3%
    t = _evaluate(oof, TEST, icfg["segments"], icfg)
    days = v2_trade.set_index("transaction_id").loc[t["transaction_id"], "직전거래_경과일"].to_numpy()
    reason = gr.reference_reason(t["단지"], days)
    stale = reason == gr.REASON_STALE
    assert int(stale.sum()) == 2_674
    assert (round(t.loc[stale, "포함"].mean() * 100, 1), round(t.loc[stale, "폭"].mean(), 1)) == (67.4, 21.3)
    assert (reason[t["단지"].eq("신규").to_numpy()] == gr.REASON_NEW).all()
    assert gr.reference_reason(["기존", "기존", "기존"], [365, 366, np.nan]).tolist() == ["", gr.REASON_STALE, gr.REASON_STALE]
    # 직전 거래가 이상하게 쌈: 다른 까닭이 있으면 그쪽이 먼저
    cheap = gr.reference_reason(["기존", "기존", "신규", "기존"], [40, 400, 40, 40], [True, True, True, False])
    assert cheap.tolist() == [gr.REASON_CHEAP, gr.REASON_STALE, gr.REASON_NEW, ""]
