"""경기 · 인천 아파트 딥러닝(TabM). 규칙은 mix.py 맨 위. 서울에서 쓴 학습 함수(r13_tabm.run)와 설정을 그대로 쓴다.

work/dl_venv/Scripts/python notebook/capital_apartment/experiments/mix_tabm.py          # 저장소 맨 위에서, 한 번에 하나. 종료 코드 9 = 모두 끝
"""

import sys
import time
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, "notebook/seoul_apartment/model/regression/v2_experiments")
import r13_tabm as T  # noqa: E402

OUT = Path("data/snapshots/capital/2026-12/model/mix")
FOLDS = {"2024상": ("2023-11", "2023-12", "2024-06"), "2024하": ("2024-05", "2024-06", "2024-12"), "2025상": ("2024-11", "2024-12", "2025-06")}

if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    for seed in (0, 1):
        for part, (cut, a, z) in FOLDS.items():
            path = OUT / f"{part}_딥러닝_{seed}.parquet"
            if path.exists():
                continue
            t0 = time.time()
            full = np.load("work/exp14/data.npz")
            use = (full["mi"] <= T.MM(cut)) | ((full["mi"] >= T.MM(a)) & (full["mi"] <= T.MM(z)))  # 메모리를 아끼려고 쓸 거래만 남긴다
            T.FULL = {c: full[c][use] for c in full.files}
            p, ix = T.run(cut, (a, z), {}, epochs=12, seed=seed)
            ask = T.FULL["broker"][ix]  # 재는 거래(경기 · 인천 중개거래)만
            pd.DataFrame({"row": T.FULL["tid"][ix[ask]], "p": p[-1][ask]}).to_parquet(path)
            print(part, seed, f"{time.time() - t0:.0f}초", flush=True)
            sys.exit(0)
    sys.exit(9)
