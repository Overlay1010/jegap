"""아파트: 난수 3개의 예측과 남은 차이를 한 표로 (다른 apt_*가 쓴다)"""

import sys

sys.path.insert(0, "notebook/capital_apartment/experiments")

import numpy as np
import range_rows as rr

OUT = "data/snapshots/capital/2026-12/model/weak_spots"
ds = [rr.residuals(s) for s in (42, 101, 202)]
d = ds[0].copy()
d["평균적정가"] = np.mean([x["적정가"].to_numpy() for x in ds], axis=0)
for i, x in enumerate(ds):
    d[f"s{i}"] = x["적정가"].to_numpy()
d.to_parquet(OUT + "/d.parquet")
print(d.shape, d.columns.tolist())
