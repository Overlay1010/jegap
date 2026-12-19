# LightGBM, 정답 = log(실제) - log(기준가). 반기 4개 × 시드 3개 (lgbw = 지금 모델, lgbdw = 차이로 배우기). 2023 두 구간은 시드 42만
import numpy as np, lightgbm as lgb, pandas as pd, time
from apt_core.models import regression
from jegap_pipeline.collect import ROOT

cfg = regression.load_config(ROOT / "models/regression/v2/model_config.json")
D = dict(np.load(ROOT / "work/exp13/data.npz"))
t = pd.read_parquet(ROOT / "data/v2_5year_seoul/processed/v2_trade.parquet", columns=cfg["features"])
X0 = regression.to_matrix(t, cfg)
M = lambda s: int(s[:4]) * 12 + int(s[5:]) - 1
y, mi, b = D["y"], D["mi"], D["broker"]
for nm, cut, a, z in (
    ("23상", "2022-11", "2023-01", "2023-06"),
    ("23하", "2023-05", "2023-07", "2023-12"),
    ("24상", "2023-11", "2023-12", "2024-06"),
    ("24하", "2024-05", "2024-06", "2024-12"),
    ("25상", "2024-11", "2024-12", "2025-06"),
    ("25하", "2025-05", "2025-06", "2025-12"),
):
    tr, ev = mi <= M(cut), (mi >= M(a)) & (mi <= M(z))
    A = D["A"].copy()
    ms = np.isnan(A)
    A[ms] = np.median((y - D["area"])[tr]) + D["area"][ms]
    A += np.array([np.median((y - A)[tr & (D["kind"] == k)]) if (tr & (D["kind"] == k)).any() else 0 for k in range(5)])[D["kind"]]
    for s in (42,) if nm[:2] == "23" else (42, 43, 44):
        for k, B, XA in (("lgbw", 0 * A, lambda m: X0[m]), ("lgbdw", A, lambda m: X0[m].assign(_A=A[m]))):
            f = ROOT / f"work/exp13/{k[:-1] if nm[:2] == '23' else k}_{nm}_{s}.npy"
            if f.exists():
                continue
            st = time.time()
            p = lgb.LGBMRegressor(**{**cfg["params"], "random_state": s, "n_jobs": 5}).fit(XA(tr), (y - B)[tr]).predict(XA(ev)) + B[ev]
            np.save(f, p)
            print(k, nm, s, round(time.time() - st), "초", flush=True)
