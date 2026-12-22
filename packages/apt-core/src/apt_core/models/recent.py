"""최근 거래 보정 B (노트북 12, 2026-12-19 채택). 설정 = model_config "recent".

모델은 신고 기한(30일)이 지난 거래만 직전 거래로 쓴다. 그 사이 이미 공개된 거래의 잔차 r = log(실거래 / 예측)를
구 → 단지 → 면적(반올림 ㎡) 순으로 평균해 예측(log)에 더한다. 무게 = exp(-계약 뒤 일수 / tau), 건수가 적으면 shrink만큼 0(윗단계 값) 쪽으로 당긴다.
잔차는 ±clip으로 자른다 — 이상한 거래 한 건이 예상 거래가를 크게 흔들지 않게 (r12_clip, 2026-12-19).
"""

from __future__ import annotations

import numpy as np
import pandas as pd


def _keys(df: pd.DataFrame) -> list[pd.Series]:
    cx = df["단지일련번호"].astype(str)
    return [cx.str[:5], cx, cx + "|" + df["전용면적"].astype(float).round(0).astype(str)]


def correction(rows: pd.DataFrame, ref: pd.DataFrame, cfg: dict) -> np.ndarray:
    """rows: 단지일련번호 · 전용면적 · 기준일 / ref: 중개거래의 단지일련번호 · 전용면적 · 계약일자 · 공개일 · r → 예측(log)에 더할 값 (rows 순서).
    기준일 전에 계약되고 전날까지 공개된 거래만 쓴다."""
    out = np.zeros(len(rows))
    made, seen = pd.to_datetime(ref["계약일자"]), pd.to_datetime(ref["공개일"])
    r, ref_keys, row_keys = ref["r"].to_numpy(float).clip(-cfg["clip"], cfg["clip"]), _keys(ref), _keys(rows)
    for day, ix in pd.Series(np.arange(len(rows))).groupby(pd.to_datetime(rows["기준일"]).to_numpy()):
        use = np.flatnonzero((made < day) & (made >= day - pd.Timedelta(cfg["window_days"], unit="D")) & (seen < day))
        w = np.exp(-(day - made.iloc[use]).dt.days.to_numpy() / cfg["tau_days"])
        c = np.zeros(len(ix))
        for rk, qk, k in zip(ref_keys, row_keys, cfg["shrink"], strict=True):
            t = pd.DataFrame({"n": w, "s": w * r[use]}).groupby(rk.iloc[use].to_numpy()).sum().reindex(qk.iloc[ix].to_numpy()).fillna(0)
            c = c + (t["s"].to_numpy() - t["n"].to_numpy() * c) / (t["n"].to_numpy() + k)
        out[ix] = c
    return out


def published_day(ref: pd.DataFrame, share: list[float]) -> pd.Series:
    """지난 거래의 공개일을 공개 비율표(계약 뒤 0일부터)대로 정한다 — 과거 신고일 기록이 없다. 같은 거래는 언제 계산해도 같은 날."""
    u = pd.util.hash_pandas_object(ref[["단지일련번호", "전용면적", "계약일자", "y"]].astype(str), index=False).to_numpy() / 2.0**64
    return pd.to_datetime(ref["계약일자"]) + pd.to_timedelta(np.searchsorted(np.asarray(share) / share[-1], u), unit="D")
