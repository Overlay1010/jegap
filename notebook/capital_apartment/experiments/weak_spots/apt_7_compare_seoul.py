"""서울 아파트를 국내 서비스 발표 · 논문과 같은 조건으로 재기"""

import json

import numpy as np
import pandas as pd
from apt_core import merge
from apt_core.models import recent

CFG = json.load(open("models/regression/v2/model_config.json", encoding="utf-8"))["recent"]
t = pd.read_parquet("data/v2_5year_seoul/processed/v2_trade.parquet", columns=["transaction_id", "단지일련번호", "전용면적", "계약일자"])
o = pd.read_parquet("models/regression/v2/oof_predictions.parquet").merge(t, on="transaction_id", validate="one_to_one")
v = pd.read_parquet("work/models/oof_served.parquet")
d = pd.concat([o, v], ignore_index=True)
d["계약일자"] = pd.to_datetime(d["계약일자"])
d["기준일"] = merge.serving_date(d["계약일자"]).to_numpy()
d["단지일련번호"] = d["단지일련번호"].astype(str)
d["r"] = d["y"] - d["p"]
d["공개일"] = recent.published_day(d, CFG["published_share"])
c = recent.correction(d, d, CFG)
d["res"] = d["r"] - c
d = d.sort_values("계약일자")
d["첫"] = ~d.assign(a=d["전용면적"].round()).duplicated(["단지일련번호", "a"])
d = d[d["거래유형"].eq("중개거래")]


def show(n, m, k="res"):
    a = np.abs(np.exp(-d.loc[m, k]) - 1) * 100
    print(f"{n:36s} n={m.sum():6d} 평균 {a.mean():.2f} 가운데 {a.median():.2f} 10%안 {(a <= 10).mean() * 100:.1f}")


m = d["계약일자"].between("2026-07-06", "2026-10-31")
show("서울 2026-07-06~10-31", m)
show("  같은 면적 첫 거래(2022년부터) 뺌", m & ~d["첫"])
m = d["계약일자"].between("2023-08-01", "2023-08-31")
show("서울 2023-08 보정 뒤", m)
show("서울 2023-08 보정 전", m, "r")
d = d.assign(g=d["단지일련번호"] + "|" + d["전용면적"].round().astype(int).astype(str))
d["gap"] = d.groupby("g")["계약일자"].diff().dt.days
m = d["계약일자"].between("2026-07-06", "2026-10-31")
for q in (0.85, 0.8, 0.75):
    k = d.loc[m, "gap"].fillna(9e9).quantile(q)
    show(f"서울 쉬운 {q:.0%} (직전 거래 {k:.0f}일 안)", m & d["gap"].le(k))
