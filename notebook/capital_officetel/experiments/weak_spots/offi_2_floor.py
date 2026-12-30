"""오피스텔: 앞뒤 45일 다른 거래로 맞히면 얼마나 틀리나, 틀림이 어디에 몰리나"""

import numpy as np
import pandas as pd

OUT = "data/snapshots/capital/2026-12/model/weak_spots"
d = pd.read_parquet(OUT + "/o.parquet")
d["y"] = np.log(d["㎡당"])
d["ape"] = (np.exp(d.p - d.y) - 1).abs() * 100
q = d[d["화면"] & ~d["통째"] & d["월"].astype(str).ge("2025-07")].copy()


def line(n, x):
    print(
        f"{n:22s} n={len(x):5d} 평균 {x.ape.mean():.2f} 가운데 {x.ape.median():.2f} 10%안 {(x.ape <= 10).mean() * 100:.0f} 치우침 {(x.y - x.p).mean() * 100:+.2f}"
    )


for s, x in q.groupby("시도"):
    line(s, x)
    line(s + " 비교", x[x["비교"]])
    line(s + " 나머지", x[~x["비교"]])
q["g"] = q["건물"].astype(str) + "|" + q["면적키"].astype(str)
for s, x in q.groupby("시도"):
    x = x.sort_values("계약일")
    e = []
    for _, h in x.groupby("g"):
        if len(h) < 2:
            continue
        D = h["계약일"].to_numpy()
        Y = h.y.to_numpy()
        A = h.ape.to_numpy()
        for i in range(len(h)):
            k = np.abs((D - D[i]).astype("timedelta64[D]").astype(int)) <= 45
            k[i] = False
            if k.any():
                e.append((abs(np.exp(Y[k].mean() - Y[i]) - 1) * 100, A[i], k.sum()))
    e = np.array(e)
    print(
        s,
        "앞뒤 45일 같은 면적 다른 거래 평균",
        round(e[:, 0].mean(), 2),
        "잡음 뺌",
        round((e[:, 0] / np.sqrt(1 + 1 / e[:, 2])).mean(), 2),
        "모델",
        round(e[:, 1].mean(), 2),
        "n",
        len(e),
    )
c = q[q["시도"].ne("서울")]
tot = c.ape.sum()
for n, k in (
    ("총액", pd.cut(c["거래금액"], [0, 7000, 10000, 15000, 25000, 50000, 1e9])),
    ("면적", pd.cut(c["면적"], [0, 20, 30, 45, 60, 85, 400])),
    ("시도", c["시도"]),
):
    print(c.groupby(k, observed=True).ape.agg(["size", "mean"]).assign(몫=c.groupby(k, observed=True).ape.sum() / tot * 100).round(1).to_string())
b = c.groupby("건물").agg(n=("ape", "size"), ape=("ape", "mean"), bias=("r", "mean"))
b = b[b.n >= 8]
print(
    "8건 이상 건물", len(b), "|치우침| 5% 넘는 건물", (b.bias.abs() > 0.05).sum(), "그 거래 비율", round(b[b.bias.abs() > 0.05].n.sum() / len(c), 3)
)
t = c.ape.sort_values(ascending=False)
print("가장 틀린 5·10%의 몫", [round(t.head(int(len(t) * k)).sum() / tot * 100) for k in (0.05, 0.1)])
gu = c.groupby("구").agg(n=("ape", "size"), ape=("ape", "mean")).query("n>=100").sort_values("ape")
print(gu.tail(8).round(1).T.to_string())
