# 노트북 04: 설정 무작위 탐색 44개 (0, 1 나눠 돌림)
import sys, time, pickle
from o4_lib import *

d = load()
t0 = time.time()
w = int(sys.argv[1])
rng = np.random.default_rng(100 + w)
out = []
for k in range(22):
    p = dict(
        alpha=float(np.exp(rng.uniform(np.log(0.04), np.log(0.3)))),
        learning_rate=float(rng.choice([0.02, 0.03, 0.05])),
        n_estimators=int(rng.choice([400, 600, 900, 1300])),
        num_leaves=int(rng.choice([15, 31, 63, 95])),
        min_child_samples=int(rng.choice([10, 20, 40, 80])),
        colsample_bytree=float(rng.choice([0.3, 0.45, 0.6, 0.8])),
        subsample=float(rng.choice([0.6, 0.8, 1.0])),
        reg_lambda=float(rng.choice([0, 1, 10, 40])),
        cat_smooth=float(rng.choice([10, 30])),
    )
    e = run(d, COLS, seeds=2, par={**HUB, "n_jobs": 3, **p})
    m = [float(x.mean()) for x in e]
    out.append((np.mean(m), m, p))
    print(k, round(np.mean(m), 3), np.round(m, 3).tolist(), p, round(time.time() - t0), flush=True)
    if time.time() - t0 > 540:
        break
pickle.dump(out, open(f"o4_tune_{w}.pkl", "wb"))
