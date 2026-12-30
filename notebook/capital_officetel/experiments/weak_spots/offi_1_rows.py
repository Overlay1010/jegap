"""오피스텔: 달마다의 예측을 한 표로 (다른 offi_*가 쓴다)"""

import sys

sys.path.insert(0, "notebook/capital_officetel/experiments")

import offi_rest as R
import pandas as pd

OUT = "data/snapshots/capital/2026-12/model/weak_spots"
d = R.rows()
d = d.join(pd.DataFrame(index=d.index))
d.to_parquet(OUT + "/o.parquet")
print(d.columns.tolist(), len(d))
