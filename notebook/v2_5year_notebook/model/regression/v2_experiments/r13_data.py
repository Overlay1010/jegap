# 13 딥러닝 입력 만들기. 저장소 맨 위에서: uv run python notebook/v2_5year_notebook/model/regression/v2_experiments/r13_data.py
import os

os.makedirs("work/exp13", exist_ok=True)
# TabM 입력 만들기 (apt_core 환경): 201개 그대로 + 기준가(직전 시세보정 → 직전 → 예상 → 공시)와의 차이를 정답으로 쓸 수 있게 함께 저장
import json, numpy as np, pandas as pd
from jegap_pipeline.collect import ROOT

c = json.load(open(ROOT / "models/regression/v2/model_config.json", encoding="utf-8"))
t = pd.read_parquet(ROOT / "data/v2_5year_seoul/processed/v2_trade.parquet")
cat = c["categorical"]
num = [f for f in c["features"] if f not in cat]
X = t[num].apply(pd.to_numeric, errors="coerce").astype("float32").to_numpy()
C = np.stack([t[k].astype("category").cat.codes.to_numpy() + 1 for k in cat], 1).astype("int64")
A = np.full(len(t), np.nan)
kind = np.zeros(len(t), "int64")
for i, (f, adj) in enumerate((("직전거래가_시세보정", 0), ("직전거래가_동일면적", 0), ("예상가격_단지만", 0), ("공시기반_추정가", None)), 1):
    v = np.log(pd.to_numeric(t[f]).astype(float).to_numpy())
    m = np.isnan(A) & np.isfinite(v)
    A[m] = v[m]
    kind[m] = i
y = np.log(t.거래금액.to_numpy(float))
m = pd.to_datetime(t.거래월일자).dt.to_period("M")
mi = (m.dt.year * 12 + m.dt.month - 1).to_numpy()
np.savez(
    ROOT / "work/exp13/data.npz",
    X=X,
    C=C,
    A=A,
    kind=kind,
    y=y,
    mi=mi,
    tid=t.transaction_id.to_numpy(),
    broker=(t.거래유형 == "중개거래").to_numpy(),
    area=np.log(t.전용면적.to_numpy(float)),
)
json.dump(num, open(ROOT / "work/exp13/num.json", "w", encoding="utf-8"), ensure_ascii=False)
print(X.shape, C.max(0), np.bincount(kind), len(t))
