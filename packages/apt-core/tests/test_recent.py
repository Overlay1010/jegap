"""최근 거래 보정 B: apt-core recent ↔ 노트북 12 산출물(r12_ab.csv) · 공개 전 거래를 쓰지 않는지."""

import numpy as np
import pandas as pd
import pytest
from apt_core import merge
from apt_core.models import recent
from conftest import MODEL_DIR, ROOT

EXP = ROOT / "notebook" / "v2_5year_notebook" / "model" / "regression" / "v2_experiments"


@pytest.fixture(scope="module")
def oof(v2_trade):
    o = pd.read_parquet(MODEL_DIR / "oof_predictions.parquet").merge(
        v2_trade[["transaction_id", "단지일련번호", "전용면적", "층", "계약일자", "거래금액"]], on="transaction_id", validate="one_to_one"
    )
    o = o[o["거래유형"].eq("중개거래")].reset_index(drop=True)
    o["계약일자"] = pd.to_datetime(o["계약일자"])
    return o.assign(기준일=merge.serving_date(o["계약일자"]).to_numpy(), 월=o["월"].astype(str))


def notebook_published(o: pd.DataFrame, seed: int) -> pd.Series:
    """노트북 12의 공개일 추첨 그대로 (거래 글자열 해시 → 공개 비율표)."""
    key = (
        o["단지일련번호"].astype(str)
        + "|"
        + o["전용면적"].astype(float).round(2).astype(str)
        + "|"
        + o["층"].astype(float).astype(str)
        + "|"
        + o["계약일자"].dt.strftime("%Y%m%d")
        + "|"
        + o["거래금액"].astype(int).astype(str)
    )
    u = pd.util.hash_array(np.array([f"{seed}|{k}" for k in key], dtype=object)).astype("uint64") / 2.0**64
    f = pd.read_csv(EXP / "r12_lag_curve.csv", encoding="utf-8-sig")["공개 비율"].to_numpy()
    return o["계약일자"] + pd.to_timedelta(np.searchsorted(f / f[-1], u), unit="D")


def test_matches_notebook_12(oof, model_config):
    cfg = model_config["recent"]
    assert (cfg["tau_days"], cfg["window_days"], cfg["shrink"], cfg["clip"]) == (10, 120, [10, 2, 1], 0.1)
    cfg = {**cfg, "clip": np.inf}  # 노트북 12는 자르지 않았다 (자르기는 r12_clip에서 뒤에 더함)
    ab = pd.read_csv(EXP / "r12_ab.csv", encoding="utf-8-sig")
    ab = ab[ab["후보"].eq("B") & ab["고른값"].eq("(0, 10, 2, 1)")]
    # 노트북은 구 이름, 서비스는 단지번호 앞 5자리로 구를 묶는다 — 구 경계 단지 5곳(거래 10건)만 달라
    # MAPE 차이 0.00004%p (구 이름으로 묶으면 완전 일치, 2026-12-19 확인)
    half = {"25상": ("2025-01", "2025-06"), "25하": ("2025-07", "2025-12"), "26상": ("2026-01", "2026-06")}
    late = oof["계약일자"] >= "2024-08-01"  # 25상 첫 판의 120일 창까지만
    o = oof[late].reset_index(drop=True)
    for seed in (1, 2):
        c = recent.correction(o, o.assign(공개일=notebook_published(o, seed)), cfg)
        ape = np.abs(np.exp(o["p"] + c - o["y"]) - 1) * 100
        for h, (a, b) in half.items():
            want = ab.loc[ab["추첨"].eq(seed) & ab["반기"].eq(h), "후"]
            assert len(want) == 1 and np.isclose(ape[o["월"].between(a, b)].mean(), want.iloc[0], rtol=0, atol=1e-4), (seed, h)


def test_config_lag_is_measured_curve(model_config):
    f = pd.read_csv(EXP / "r12_lag_curve.csv", encoding="utf-8-sig")["공개 비율"].to_numpy()
    assert np.allclose(model_config["recent"]["published_share"], f, rtol=0, atol=5e-5)


def _ref(**over):
    base = {"단지일련번호": "11110-1", "전용면적": 84.9, "계약일자": pd.Timestamp("2026-12-10"), "공개일": pd.Timestamp("2026-12-15"), "r": 0.1}
    return pd.DataFrame([{**base, **over}])


ROW = pd.DataFrame({"단지일련번호": ["11110-1"], "전용면적": [84.9], "기준일": [pd.Timestamp("2026-12-18")]})
CFG = {"tau_days": 10, "window_days": 120, "shrink": [10, 2, 1], "clip": 0.1}


def test_uses_only_trades_published_before_the_day():
    assert recent.correction(ROW, _ref(), CFG)[0] > 0
    assert recent.correction(ROW, _ref(공개일=pd.Timestamp("2026-12-18")), CFG)[0] == 0  # 판 날에 공개된 것은 다음 판에
    assert recent.correction(ROW, _ref(계약일자=pd.Timestamp("2026-12-18"), 공개일=pd.Timestamp("2026-12-17")), CFG)[0] == 0
    assert recent.correction(ROW, _ref(계약일자=pd.Timestamp("2026-08-19")), CFG)[0] == 0  # 121일 전


def test_levels_and_no_reference():
    # 한 건, 무게 w = exp(-8/10): 구 → 단지 → 면적 순으로 남은 잔차를 당겨 더한다
    w = np.exp(-0.8)
    g = w * 0.1 / (w + 10)
    c = g + w * (0.1 - g) / (w + 2)
    u = c + w * (0.1 - c) / (w + 1)
    rows = pd.concat([ROW, ROW.assign(전용면적=59.9), ROW.assign(단지일련번호="11110-2"), ROW.assign(단지일련번호="11680-1")], ignore_index=True)
    assert np.allclose(recent.correction(rows, _ref(), CFG), [u, c, g, 0], rtol=0, atol=1e-15)
    assert recent.correction(rows, _ref().iloc[:0], CFG).tolist() == [0, 0, 0, 0]


def test_one_odd_trade_cannot_move_price_far(oof, model_config):
    # 실제 사례(11305-24, 2026-12-04 판): 6.0억에 5번 거래된 집이 3.4억 거래 1건 때문에 자르지 않으면 -15.5% 움직였다
    day = ROW["기준일"][0]
    odd = _ref(r=-0.6, 계약일자=day - pd.Timedelta(8, "D"), 공개일=day - pd.Timedelta(1, "D"))
    assert recent.correction(ROW, odd, {**CFG, "clip": np.inf})[0] < -0.2
    assert recent.correction(ROW, odd, CFG)[0] > -0.05
    many = pd.concat([odd] * 50, ignore_index=True)
    assert -0.1 <= recent.correction(ROW, many, CFG)[0] < -0.09  # 여러 건이 몰려도 자른 폭을 넘지 않는다


def test_published_day_is_stable_and_follows_curve():
    ref = pd.DataFrame({"단지일련번호": [f"11110-{i}" for i in range(20000)], "전용면적": 84.9, "계약일자": pd.Timestamp("2026-01-01"), "y": 11.0})
    share = [0.1, 0.5, 1.0]
    d = (recent.published_day(ref, share) - ref["계약일자"]).dt.days
    assert np.allclose(d.value_counts(normalize=True).sort_index(), [0.1, 0.4, 0.5], atol=0.02)
    again = recent.published_day(ref.sample(frac=1, random_state=0), share).sort_index()
    assert again.equals(recent.published_day(ref, share))
