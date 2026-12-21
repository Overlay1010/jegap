"""고른 모델로 달마다 다시 배워 그 달 중개거래를 맞힘 (두 달 앞까지 학습, 시드 0 하나 = 서비스와 같음): python o9_wf.py <입력> <모델> <첫 달> <끝 달>"""

from o9_run import *

name, model, a, b = sys.argv[1:]
d, out = data9(), []
for m in pd.period_range(a, b, freq="M"):
    te = d[d["중개"] & d["계약일"].dt.to_period("M").eq(m)]
    p = train9(model, use9(d, (m - 1).start_time, "2021-01-01" if model != "lgb" else "2021-07-01"), SETS[name], 0)(te)
    out.append(pd.DataFrame({"i": te.index, "월": str(m), "p0": p}))
pd.concat(out, ignore_index=True).to_parquet(f"o9_wf_{name}_{model}_{a}.parquet", index=False)
print(name, model, a, "끝")
