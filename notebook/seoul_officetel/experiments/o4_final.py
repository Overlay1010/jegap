# 노트북 04: 검증 · 시험 예측 (시작달_끝달)
import sys, time
from o4_lib import *

t0 = time.time()
d = load()
s = pd.read_parquet("o4_feat_serve.parquet")
s["구c"] = d["구c"]
a = sys.argv[1]
ms = pd.period_range(*a.split("_"), freq="M")
par = {**TUNED, "n_jobs": 3}
monthly(d, ms, par=par).to_parquet(f"o4_fin_{a}.parquet")
print("계약일 기준 끝", round(time.time() - t0), flush=True)
out = []
use = (d["거래유형"] != "직거래") & (d["계약일"] >= "2021-07-01")
for m in ms:
    tr = d[use & (d["계약일"] < (m - 1).start_time)]
    te = s[s["중개"] & (s["계약일"].dt.to_period("M") == m)]
    out.append(pd.DataFrame({"i": te.index, "ps": lgb.LGBMRegressor(**par, random_state=0).fit(tr[COLS], np.log(tr["㎡당"])).predict(te[COLS])}))
pd.concat(out).to_parquet(f"o4_serve_{a}.parquet")
print(round(time.time() - t0))
