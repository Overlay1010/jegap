# 노트북 04: 일괄 매매 빼기 시험 (now, drop)
import sys, pickle
from o4_lib import *

d = load()
n = pd.read_parquet("o4_feat_nb.parquet")
n["구c"] = d["구c"]
par = {**TUNED, "n_jobs": 3}
a = sys.argv[1]
if a == "now":
    e = run(d, COLS, par=par)
else:  # 묶음 거래를 학습에서 빼고(중개 표시는 그대로), 참고값에서도 뺌
    n.loc[n["묶음"] & (n["거래유형"] != "중개거래"), "거래유형"] = "직거래"
    out = []
    for x, y in FOLDS:
        tr = n[(n["거래유형"] != "직거래") & ~n["묶음"] & (n["계약일"] >= "2021-07-01") & (n["계약일"] < x)]
        te = n[n["중개"] & n["계약일"].between(x, y)]
        out.append(np.stack([ape(te["㎡당"], np.exp(lgb.LGBMRegressor(**par, random_state=s).fit(tr[COLS], np.log(tr["㎡당"])).predict(te[COLS]))) for s in range(8)]))
    e = out
pickle.dump(e, open(f"o4_bulk_{a}.pkl", "wb"))
