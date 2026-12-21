"""공용 코드(apt_core.officetel)가 다시 만든 모델(o9)과 같은지 보는 비교용 표본 → packages/apt-core/tests/officetel_expected.parquet

먼저: o9_feat.py → o9_wf.py 이력 lgb2021 2023-09 2025-06 · 2025-07 2026-06 (달별 예측, 나란히 돌려 4분쯤)
"""

from o5_lib import *
from o9_run import PAST, SETS, data9

x = rows([f"o9_wf_이력_lgb2021_{p}.parquet" for p in ("2023-09", "2025-07")])
y = by_table(x, ("2026-06", "2026-06"), SEGS["직전 × 흐름"], 3, 0.08)[["p", "lo", "hi", "직전", "흐름"]]
d = data9()
d = d.drop(columns=[c[:-2] for c in PAST if c.endswith("_긴")]).rename(columns={c: c[:-2] for c in PAST if c.endswith("_긴")})
pick = y.index.union(d.sample(2000, random_state=0).index)
cols = [c.removesuffix("_긴") for c in SETS["이력"] if c != "구c"]
e = d.loc[pick, list(dict.fromkeys(["계약일", "구", "건물", "거래금액", *cols]))].join(y)
e.index.name = "줄"  # 해제 거래를 뺀 매매 원본의 줄 번호
e.reset_index().to_parquet(HERE5.parents[2] / "packages/apt-core/tests/officetel_expected.parquet", index=False)
print(len(e), "줄 ·", len(y), "예측 ·", len(cols) + 1, "칸")
