"""아파트: 같은 달 같은 면적의 다른 거래로 맞히면 얼마나 틀리나, 틀림이 어디에 몰리나"""

import numpy as np
import pandas as pd

OUT = "data/snapshots/capital/2026-12/model/weak_spots"
d = pd.read_parquet(OUT + "/d.parquet")
d = d[d["계약일자"].between("2026-01-01", "2026-11-30")].copy()
e = lambda p, y: np.abs(np.exp(p - y) - 1) * 100  # |예측-실제|/실제
d["ape"] = e(d["적정가"], d["y"])
d["ape3"] = e(d["평균적정가"], d["y"])


def line(n, x):
    print(
        f"{n:28s} n={len(x):6d} 평균 {x.ape.mean():.2f} 가운데 {x.ape.median():.2f} 5%안 {(x.ape <= 5).mean() * 100:.0f} 10%안 {(x.ape <= 10).mean() * 100:.0f} | 난수3평균 {x.ape3.mean():.2f}"
    )


for s, x in d.groupby("시도"):
    line(s, x)
line("전체", d)
line("비교해 주는 집", d[d["판정"]])
d["g"] = d["단지일련번호"].astype(str) + "|" + d["전용면적"].round().astype(int).astype(str)
d["gm"] = d["g"] + "|" + d["월"].astype(str)
g = d.groupby("gm")["y"]
n = g.transform("size")
d["loo"] = np.where(n > 1, e((g.transform("sum") - d["y"]) / (n - 1).where(n > 1), d["y"]), np.nan)
x = d[n > 1]
print(
    "\n같은 달 같은 면적 다른 거래가 있는 것",
    len(x),
    "모델",
    round(x.ape.mean(), 2),
    "다른 거래 평균",
    round(x.loo.mean(), 2),
    "잡음 뺀 추정",
    round((x.loo / np.sqrt(1 + 1 / (n[n > 1] - 1))).mean(), 2),
)
print("\n직전 거래 경과")
for lab, m in (
    ("180일 안", d["직전거래_경과일"] <= 180),
    ("181~365", d["직전거래_경과일"].between(181, 365)),
    ("1년 넘음", d["직전거래_경과일"] > 365),
    ("없음", d["직전거래_경과일"].isna()),
):
    x = d[m]
    print(f"  {lab} 건 {len(x) / len(d) * 100:.1f}% 평균 {x.ape.mean():.2f} 오차 몫 {x.ape.sum() / d.ape.sum() * 100:.1f}%")
t = d.sort_values("ape", ascending=False)
print("가장 틀린 1% / 5% / 10%의 오차 몫", [round(t.ape.head(int(len(t) * q)).sum() / t.ape.sum() * 100, 1) for q in (0.01, 0.05, 0.1)])
print("방향: 싸게 봄/비싸게 봄 평균 로그차", round((d["y"] - d["적정가"]).mean() * 100, 2))
print(d.groupby("월").ape.mean().round(2).to_dict())
