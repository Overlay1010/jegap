"""아파트: 싼 집 · 약한 시군구가 다른 거래로 맞힌 것보다 더 틀리나"""

import numpy as np
import pandas as pd

OUT = "data/snapshots/capital/2026-12/model/weak_spots"
d = pd.read_parquet(OUT + "/d2.parquet")
e = lambda r: np.abs(np.exp(-r) - 1) * 100
d["a"] = d["ar"].round().astype(int)
d["g"] = d["c"] + "|" + d["a"].astype(str) + "|" + d["월"].astype(str)
d = d.sort_values("계약일자")
d["ape"] = e(d["res"])
g = d.groupby("g")["y"]
n = g.transform("size")
d["loo"] = np.where(n > 1, e(d["y"] - (g.transform("sum") - d["y"]) / (n - 1).where(n > 1)), np.nan)
d["den"] = d["loo"] / np.sqrt(1 + 1 / (n - 1).where(n > 1))
# 지난 1년 단지의 평균 틀린 크기 (공개된 것만 어림: 60일 앞까지)
q = d[d["계약일자"].ge("2026-01-01")].copy()


def show(n, x):
    y = x[x["loo"].notna()]
    print(
        f"{n:24s} n={len(x):6d} ({len(x) / len(q) * 100:4.1f}%) 모델 {x.ape.mean():.2f} | 같은 달 비교 있는 것 {len(y):6d}: 모델 {y.ape.mean():.2f} 다른 거래 {y.loo.mean():.2f} 잡음 뺌 {y.den.mean():.2f}"
    )


show("전체", q)
for a, b in ((0, 1), (1, 1.5), (1.5, 2), (2, 3), (3, 6), (6, 99)):
    show(f"실제가 {a}~{b}억", q[q["거래금액"].between(a * 1e4, b * 1e4, inclusive="left")])
gu = q.groupby(["시도", "시군구명"]).ape.agg(["size", "mean"]).query("size>=300").sort_values("mean")
print(gu.tail(12).round(2).T.to_string())
for s in gu.tail(5).index:
    show(s[1], q[q["시군구명"].eq(s[1])])
q["치"] = q["res"]
b = q.groupby("값", observed=True)["치"].mean() * 100
print("가격대별 치우침", b.round(2).to_dict())
f = q["f"]
print("층별", q.groupby(pd.cut(f, [-9, 1, 2, 3, 5, 10, 20, 99])).ape.mean().round(2).to_dict())
print("층별 치우침", (q.groupby(pd.cut(f, [-9, 1, 2, 3, 5, 10, 20, 99])).res.mean() * 100).round(2).to_dict())
