# 노트북 04: 새 시드로 확인(C) · 달마다 다시 배우기(시작달_끝달)
import sys, time, pickle
from o4_lib import *

d = load()
t0 = time.time()
a = sys.argv[1]
par = {**TUNED, "n_jobs": 3}
if a == "C":  # 새 시드로 다시 확인
    E = {}
    for n, p in {"기본 후버": HUB, "조정": TUNED}.items():
        out = []
        use = (d["거래유형"] != "직거래") & (d["계약일"] >= "2021-07-01")
        for x, y in FOLDS:
            tr = d[use & (d["계약일"] < x)]
            te = d[d["중개"] & d["계약일"].between(x, y)]
            P = np.stack([lgb.LGBMRegressor(**{**p, "n_jobs": 3}, random_state=s).fit(tr[COLS], np.log(tr["㎡당"])).predict(te[COLS]) for s in range(100, 108)])
            out.append(P)
        E[n] = out
        print(n, round(time.time() - t0), flush=True)
    pickle.dump(E, open("o4_confirm.pkl", "wb"))
else:
    s, e = a.split("_")
    ms = pd.period_range(s, e, freq="M")
    monthly(d, ms, par=par).to_parquet(f"o4_wf_{a}.parquet")
    print(round(time.time() - t0))
