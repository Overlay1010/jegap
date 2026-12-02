"""80% 오차 범위 (11 7장 · r11_interval5, 설계 1-4 T6).

- OOF 잔차 r = log(실거래 / 예측). 예측 달 m의 범위 = m-4 ~ m-2월(확정 3개월) 중개거래 잔차의 α · 1-α 분위수, 구간별
- 구간: 단지(기존 = 학습 거래에 있던 단지 / 신규) × 가격대(예측가 6 · 9 · 15억) × 흐름(단지 최근 잔차 ±3%, 2026-11-13 채택).
  표에 없는 구간은 창 전체 분위수로 채운다
- 단지 최근 잔차 = 같은 단지 · 직거래 아닌 거래 중 계약일이 [d-395일, d-30일]인 거래의 OOF 잔차 평균 (직전 거래와 같은 사용가능일 규칙)
"""

from __future__ import annotations

from itertools import pairwise

import numpy as np
import pandas as pd

FLOW_LAG, FLOW_WINDOW, FLOW_CUT = 30, 395, 0.03
NO_FLOW = "값 없음"


def complex_kind(complex_ids: pd.Series, trained_ids) -> np.ndarray:
    """학습 거래(m-2월까지)에 있던 단지면 기존, 아니면 신규."""
    return np.where(complex_ids.astype(str).isin(set(map(str, trained_ids))), "기존", "신규")


def price_band(pred_log: np.ndarray | pd.Series, edges_eok: list[float]) -> np.ndarray:
    """예측가(만원, exp(p)) 기준 가격대. edges = model_config interval.price_band_억 (6 · 9 · 15)."""
    e = list(edges_eok)
    labels = [f"{e[0]:g}억 미만"] + [f"{a:g}~{b:g}억" for a, b in pairwise(e)] + [f"{e[-1]:g}억 이상"]
    return np.asarray(pd.cut(np.exp(np.asarray(pred_log, float)) / 1e4, [0, *e, np.inf], labels=labels, right=False).astype(str))


def recent_residual(rows: pd.DataFrame, ref: pd.DataFrame) -> pd.DataFrame:
    """rows: 단지일련번호 · 기준일 / ref: 단지일련번호 · 계약일자 · r (직거래 뺀 OOF 거래) → 단지_최근잔차 · 건수 (rows 순서)."""
    day = lambda s: pd.to_datetime(s).to_numpy().astype("datetime64[D]").astype(np.int64)  # noqa: E731
    ref = ref.assign(_d=day(ref["계약일자"]), _cx=ref["단지일련번호"].astype(str)).sort_values(["_cx", "_d"], kind="stable")
    groups = {k: (g["_d"].to_numpy(), np.concatenate([[0.0], np.cumsum(g["r"].to_numpy(float))])) for k, g in ref.groupby("_cx", sort=False)}
    q = pd.DataFrame({"cx": rows["단지일련번호"].astype(str).to_numpy(), "d": day(rows["기준일"]), "i": np.arange(len(rows))})
    mean, cnt = np.full(len(rows), np.nan), np.full(len(rows), np.nan)
    for cx, g in q.groupby("cx", sort=False):
        if cx not in groups:
            continue
        rd, cs = groups[cx]
        hi = np.searchsorted(rd, g["d"].to_numpy() - FLOW_LAG, side="right")  # 계약일 ≤ d - 30
        lo = np.searchsorted(rd, g["d"].to_numpy() - FLOW_WINDOW, side="left")  # 계약일 ≥ d - 395
        n, idx = hi - lo, g["i"].to_numpy()
        ok = n > 0
        mean[idx[ok]] = (cs[hi] - cs[lo])[ok] / n[ok]
        cnt[idx[ok]] = n[ok]
    return pd.DataFrame({"단지_최근잔차": mean, "단지_최근잔차_건수": cnt}, index=rows.index)


def flow_band(recent: pd.Series | np.ndarray) -> np.ndarray:
    x = np.asarray(recent, float)
    return np.select([x < -FLOW_CUT, x > FLOW_CUT, ~np.isnan(x)], ["−3% 미만", "+3% 초과", "±3%"], NO_FLOW)


def table(oof: pd.DataFrame, month: pd.Period, segments: list[str], alpha: float, window: int):
    """oof: 월(Period) · 거래유형 · r · 구간 열 → (구간별 lo · hi 표, 창 전체 (lo, hi))."""
    w = oof[oof["거래유형"].eq("중개거래") & oof["월"].between(month - (window + 1), month - 2)]
    if w.empty:
        raise ValueError(f"{month} 범위 창({month - (window + 1)} ~ {month - 2})에 중개거래 OOF가 없음")
    q = w.groupby(segments)["r"].quantile([alpha, 1 - alpha]).unstack()
    q.columns = ["lo", "hi"]
    return q, tuple(w["r"].quantile([alpha, 1 - alpha]).to_numpy())


def attach(rows: pd.DataFrame, q: pd.DataFrame, q_all: tuple, segments: list[str]) -> pd.DataFrame:
    key = pd.MultiIndex.from_frame(rows[segments]) if len(segments) > 1 else pd.Index(rows[segments[0]])
    return pd.DataFrame({"lo": q["lo"].reindex(key).fillna(q_all[0]).to_numpy(), "hi": q["hi"].reindex(key).fillna(q_all[1]).to_numpy()}, index=rows.index)
