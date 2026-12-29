"""일괄 예측: 기준일 d의 (단지 × 전용면적 × 층) 적정가 · 80% 범위 · 참고용 사유 · 설명 근거 (설계 3-1 · 3-2 `fair_price`).

`monthly`(1일) · `predict-weekly`(금요일)가 같은 함수를 부른다 (설계 5-10 "버리는 코드 없음"). 계산은 모두 apt-core:
질의 행(merge.query_rows) → 201열(merge.features, 학습 행과 같은 함수) → 예측 → 최근 거래 보정(recent) → 범위(interval) → 참고용(grade).
"""

from __future__ import annotations

import numpy as np
import pandas as pd
from apt_core import merge
from apt_core.features import last_trade
from apt_core.models import grade as gr
from apt_core.models import interval as iv
from apt_core.models import recent, regression

# fair_price 설명 근거 = 모델 입력 그대로 (설계 6-3 설명 단계 ① · ②)
EXPLAIN = {
    "직전거래가_동일면적": "last_price",
    "직전거래_경과일": "last_days",
    "직전거래_층": "last_floor",
    "직전거래후_구지수변화": "index_change",
    "직전거래가_시세보정": "last_price_adjusted",
}


def grid(history: pd.DataFrame, attrs: pd.DataFrame) -> pd.DataFrame:
    """5년간 거래된 (단지, 전용면적) × 1 ~ 최고층 (설계 3-1). 최고층 = 건축물대장, 없으면 그 단지 거래 최고층."""
    pairs = history[["단지일련번호", "전용면적"]].drop_duplicates()
    top = attrs.set_index("단지일련번호")["최고층"].reindex(history["단지일련번호"].unique())
    # 최고층이 없고 지하 거래만 있는 단지(V2 5곳)는 1층 이상 행이 없다 → 0행
    top = top.fillna(pd.to_numeric(history.groupby("단지일련번호")["층"].max())).astype(int).clip(lower=0)
    pairs = pairs.assign(top=pairs["단지일련번호"].map(top).to_numpy())
    out = pairs.loc[pairs.index.repeat(pairs["top"])].drop(columns="top")
    out["층"] = out.groupby(["단지일련번호", "전용면적"]).cumcount() + 1
    return out.sort_values(["단지일련번호", "전용면적", "층"]).reset_index(drop=True)


def oof_reference(oof: pd.DataFrame, trades: pd.DataFrame | None = None) -> pd.DataFrame:
    """OOF 잔차(월 · 거래유형 · r · 가격대 · 단지)에 흐름(계약일 기준 단지 최근 잔차)을 붙인다 (test_interval과 같은 방식).
    trades를 주면 transaction_id로 단지 · 면적 · 계약일을 붙이고, 없으면 oof에 이미 있는 열을 쓴다."""
    o = oof.copy()
    o["월"] = pd.PeriodIndex(o["월"].astype(str), freq="M")
    if trades is not None:
        t = trades.set_index("transaction_id").loc[o["transaction_id"], ["단지일련번호", "전용면적", "계약일자"]]
        o["단지일련번호"], o["계약일자"] = t["단지일련번호"].astype(str).to_numpy(), pd.to_datetime(t["계약일자"]).to_numpy()
        o["전용면적"] = t["전용면적"].to_numpy()
    o["흐름"] = iv.flow_band(iv.recent_residual(o.assign(기준일=o["계약일자"]), o[o["거래유형"].ne("직거래")])["단지_최근잔차"])
    return o


def apply_recent(
    day: pd.Timestamp, q: pd.DataFrame, p: np.ndarray, oof: pd.DataFrame, config: dict, months: int | None = None
) -> tuple[np.ndarray, pd.DataFrame]:
    """최근 거래 보정 B → (보정한 예측, 범위표에 쓸 m-4 ~ m-2월 중개거래의 보정 뒤 잔차 · 가격대).
    months를 주면 석 달 대신 그만큼 앞까지 돌려준다 (경기 · 인천의 갈리는 단지 찾기).
    지금 판은 받은 거래를 모두 쓴다. 지난 판의 보정은 신고일 기록이 없어 공개 비율표로 정한 날까지 보인 거래만 쓴다."""
    ref, month = oof[oof["거래유형"].eq("중개거래")], day.to_period("M")
    p = p + recent.correction(q, ref.assign(공개일=ref["계약일자"]), config["recent"])
    w = ref[ref["월"].between(month - ((months or config["interval"]["window_months"]) + 1), month - 2)]
    past = ref.assign(공개일=recent.published_day(ref, config["recent"]["published_share"]))
    c = recent.correction(w.assign(기준일=merge.serving_date(w["계약일자"]).to_numpy()), past, config["recent"])
    return p, w.assign(r=w["r"] - c, 가격대=iv.price_band(w["p"] + c, config["interval"]["price_band_억"]))


def predict(day: pd.Timestamp, src: dict, booster, config: dict, model_columns: list[str], required: list[str], oof: pd.DataFrame) -> pd.DataFrame:
    """기준일 day의 fair_price 행. oof = oof_reference 출력 (최근 거래 보정 · 범위표 m-4 ~ m-2월 창 · 단지 최근 잔차 입력)."""
    day = pd.Timestamp(day).normalize()
    month = day.to_period("M")
    h = src["history"]
    ct = merge.complex_table(h)
    q = grid(h, src["attrs"]).assign(기준일=day)
    rows = merge.query_rows(q, ct)
    # 한 번에 계산한다: 구 단위로 나눠도 최대 메모리는 같고(5.33 vs 5.30GiB — 최대치는 원본 읽기 단계) 6배 느렸다 (270초 vs 45초, 2026-12-02 실측)
    X = merge.features(rows, src, model_columns, required=required)
    p, corrected = apply_recent(day, q, regression.predict_log(booster, X, config), oof, config)

    icfg = config["interval"]
    trained = h.loc[pd.to_datetime(h["거래월일자"]).dt.to_period("M") <= month - 2, "단지일련번호"]
    seg = pd.DataFrame(
        {
            "단지": iv.complex_kind(q["단지일련번호"], trained),
            "가격대": iv.price_band(p, icfg["price_band_억"]),
            "흐름": iv.flow_band(iv.recent_residual(q, oof[oof["거래유형"].ne("직거래")])["단지_최근잔차"]),
        },
        index=q.index,
    )
    table, table_all = iv.table(corrected, month, icfg["segments"], icfg["alpha"], icfg["window_months"])
    band = iv.attach(seg, table, table_all, icfg["segments"])
    cheap = last_trade.cheap_last(rows, src["last_trade_ref"], src["weekly_index"])
    reason = gr.reference_reason(seg["단지"], X["직전거래_경과일"], cheap)

    return fair_rows(day, q, p, band, seg, reason, X)


def fair_rows(day: pd.Timestamp, q: pd.DataFrame, p: np.ndarray, band: pd.DataFrame, seg: pd.DataFrame, reason: np.ndarray, X: pd.DataFrame) -> pd.DataFrame:
    """serving.fair_price 모양. p = 예측 log(만원), band = 범위 (log), X = 모델 입력 (설명 근거)."""
    out = pd.DataFrame(
        {
            "base_date": day.date(),
            "complex_id": q["단지일련번호"].astype(str),
            "area_m2": q["전용면적"],
            "floor": q["층"],
            "fair_price": np.rint(np.exp(p)).astype(int),
            "range_low": np.rint(np.exp(p + band["lo"])).astype(int),
            "range_high": np.rint(np.exp(p + band["hi"])).astype(int),
            "log_lo": band["lo"],
            "log_hi": band["hi"],
            "pred_log": p,
            "segment_kind": seg["단지"],
            "segment_band": seg["가격대"],
            "segment_flow": seg["흐름"],
            "judgeable": reason == "",
            "reference_reason": reason,
        }
    )
    for col, name in EXPLAIN.items():
        out[name] = X[col].to_numpy()
    return out
