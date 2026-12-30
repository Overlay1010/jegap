"""경기 · 인천 아파트를 국내 서비스 발표와 같은 조건으로 재기"""

import json

import numpy as np
import pandas as pd

OUT = "data/snapshots/capital/2026-12/model/weak_spots"
CFG = json.load(open("models/regression/v2/model_config.json", encoding="utf-8"))


def show(n, r, m):
    a = np.abs(np.exp(-r[m]) - 1) * 100
    print(f"{n:34s} n={m.sum():6d} 평균 {a.mean():.2f} 가운데 {a.median():.2f} 10%안 {(a <= 10).mean() * 100:.1f}")


d = pd.read_parquet(OUT + "/d2.parquet")
per = d["계약일자"].between("2026-07-06", "2026-11-30")
for s in ("경기", "인천"):
    z = d["시도"].eq(s) & per
    show(s + " 전체", d["res"], z)
    show(s + " 같은 면적 첫 거래 뺌", d["res"], z & d["직전거래_경과일"].notna())
    show(s + " 비교해 주는 집", d["res"], z & d["판정"])
