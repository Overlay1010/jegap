"""경기 · 인천 거래의 보정 뒤 잔차와 80% 범위 (노트북 09 · 10이 함께 쓴다)."""

import json

import numpy as np
import pandas as pd
from apt_core import merge
from apt_core.models import interval as iv
from apt_core.models import recent
from apt_core.models.grade import reference_reason
from jegap_pipeline.collect import ROOT

RUN, FEAT = ROOT / "data/snapshots/capital/2026-12/model", ROOT / "data/snapshots/capital/2026-12/features"
CFG = json.loads((ROOT / "models/regression/v2/model_config.json").read_text(encoding="utf-8"))
raw = pd.read_parquet(FEAT / "apt_trade_features.parquet", columns=["단지일련번호", "계약일자", "거래금액", "해제여부", "직전거래_경과일"])


def keyed(folder, end):
    """경기 · 인천 거래의 열쇠 칸 + 직전 거래 경과일. 비교 코드가 만든 표와 순서가 같은지 확인하고 붙인다."""
    key = pd.read_parquet(RUN / folder / "key.parquet")
    k = key[key["시도"].ne("서울")]
    t = raw[raw["계약일자"].le(end) & raw["해제여부"].ne("O")]
    assert len(k) == len(t) and (k["단지일련번호"].to_numpy() == t["단지일련번호"].astype(str).to_numpy()).all()
    assert (k["거래금액"].to_numpy() == t["거래금액"].to_numpy()).all()
    return k.assign(직전거래_경과일=t["직전거래_경과일"].to_numpy())


K1, K2 = keyed("tune", "2025-12-31"), keyed("one_vs_seoul_monthly", "2026-11-30")
first = K2.assign(월=K2["계약일자"].dt.to_period("M")).groupby("단지일련번호")["월"].min()  # 학습 거래에 처음 나온 달


def residuals(seed):
    parts = []
    for fold in ("상반기", "하반기"):
        p = pd.read_parquet(RUN / "tune" / f"{fold}_지금_{seed}.parquet").set_index("row")["2080"]
        parts.append(K1.join(p.rename("예측"), how="inner").loc[lambda d: d["계약일자"].lt("2025-11-01")])
    for m in pd.period_range("2025-11", "2026-11", freq="M"):
        p = pd.read_parquet(RUN / "one_vs_seoul_monthly" / f"{m}_하나_{seed}.parquet").set_index("row")["예측"]
        parts.append(K2.join(p, how="inner"))
    d = pd.concat(parts, ignore_index=True)
    d["월"], d["기준일"] = d["계약일자"].dt.to_period("M"), merge.serving_date(d["계약일자"]).to_numpy()
    d["y"] = np.log(d["거래금액"].to_numpy(float))
    d["r"] = d["y"] - np.log(d["예측"])
    d["단지"] = np.where(d["단지일련번호"].map(first) <= d["월"] - 2, "기존", "신규")
    d["흐름"] = iv.flow_band(iv.recent_residual(d, d[d["거래유형"].ne("직거래")])["단지_최근잔차"])
    d = d[d["거래유형"].eq("중개거래")].reset_index(drop=True)
    d["공개일"] = recent.published_day(d, CFG["recent"]["published_share"])
    c = recent.correction(d, d, CFG["recent"])
    d["r"], d["적정가"] = d["r"] - c, np.log(d["예측"]) + c
    d["판정"] = reference_reason(d["단지"], d["직전거래_경과일"]) == ""
    d["값"] = iv.price_band(d["적정가"], [3, 6, 9, 15])  # 점검용 가격대는 후보와 상관없이 하나로 둔다
    return d


def attach(d, months, edges, by_sido, alpha):
    seg = ["단지", "가격대", "흐름"] + ["시도"] * by_sido
    d = d.assign(가격대=iv.price_band(d["적정가"], edges))
    parts = []
    for m in pd.period_range(*months, freq="M"):
        x = d[d["월"].eq(m)]
        parts.append(x.join(iv.attach(x, *iv.table(d, m, seg, alpha, CFG["interval"]["window_months"]), seg)))
    x = pd.concat(parts)
    return x.assign(포함=100 * x["r"].between(x["lo"], x["hi"]), 폭=100 * (np.exp(x["hi"]) - np.exp(x["lo"])))
