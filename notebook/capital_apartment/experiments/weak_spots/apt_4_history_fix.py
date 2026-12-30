"""아파트: 같은 동 · 비슷한 층의 지난 차이로 고치기, 틀릴 집을 다섯 묶음으로 미리 가르기"""

import numpy as np
import pandas as pd

OUT = "data/snapshots/capital/2026-12/model/weak_spots"
d = pd.read_parquet(OUT + "/d2.parquet")
d["i"] = np.arange(len(d))
D0 = pd.Timestamp("2026-01-01")
ape = lambda r: np.abs(np.exp(-r) - 1) * 100  # r = y - 예측
q = d[d["계약일자"] >= D0][["i", "c", "dong", "f", "ar", "기준일", "res"]]
past = d[["c", "dong", "f", "ar", "공개일", "rg", "res", "계약일자"]].rename(columns=lambda x: x if x == "c" else x + "_p")
# 단지마다 앞선 거래 (단지당 많은 곳은 최근 40건)
past = past.sort_values("계약일자_p")
past["n"] = past.groupby("c").cumcount()
out = []
cs = q["c"].unique()
for part in np.array_split(cs, 60):
    m = q[q["c"].isin(part)].merge(past[past["c"].isin(part)], on="c")
    m = m[m["공개일_p"] <= m["기준일"]]
    m["sd"] = (m["dong"] == m["dong_p"]).fillna(False).astype(bool) & m["dong"].notna() & (m["rg_p"] <= m["기준일"])
    m["sf"] = (m["f"] - m["f_p"]).abs() <= 2
    m["sa"] = m["ar"] == m["ar_p"]
    m["ab"] = m["res_p"].abs()
    g = m.groupby("i")
    a = pd.DataFrame({"all": g["res_p"].mean(), "n": g.size(), "ab": g["ab"].mean()})
    for k in ("sd", "sf", "sa"):
        h = m[m[k]].groupby("i")["res_p"]
        a[k], a[k + "n"] = h.sum(), h.size()
    out.append(a)
a = pd.concat(out)
x = d.join(a, on="i")
x = x[x["계약일자"] >= D0].copy()
pick, test = x["계약일자"] < "2026-07-01", x["계약일자"] >= "2026-07-01"
base = ape(x["res"])
print("지금: 고르기", round(base[pick].mean(), 3), "확인", round(base[test].mean(), 3))
for k, name in (("sd", "같은 동"), ("sf", "비슷한 층"), ("sa", "소수점까지 같은 면적")):
    best = None
    for pull in (1, 2, 4, 8, 16, 32):
        n = x[k + "n"].fillna(0)
        c = (x[k].fillna(0) - n * x["all"].fillna(0)) / (n + pull)
        for w in (0.5, 1):
            e = ape(x["res"] - w * c)
            r = (e[pick].mean(), e[test].mean(), pull, w)
            best = min(best, r) if best else r
    print(
        name,
        "이력 있는 거래",
        round((x[k + "n"].fillna(0) > 0).mean(), 2),
        "고르기",
        round(best[0], 3),
        "확인",
        round(best[1], 3),
        "당김",
        best[2:],
        "| 나아짐",
        round(base[test].mean() - best[1], 3),
        "%p",
    )
# 미리 가를 수 있나: 그 단지의 지난 틀린 크기 + 경과일
x["ape"] = base
m = x["ab"].fillna(0.12)
n = x["n"].fillna(0)
x["exp"] = (
    (m * n + 0.045 * 10) / (n + 10) * np.where(x["직전거래_경과일"].fillna(999) > 365, 1.8, np.where(x["직전거래_경과일"].fillna(999) > 180, 1.35, 1))
)
cut = x.loc[pick, "exp"].quantile([0.25, 0.5, 0.75, 0.9]).to_numpy()
x["등급"] = np.digitize(x["exp"], cut)
t = x[test]
print(t.groupby("등급").ape.agg(["size", "mean", "median", lambda s: (s <= 10).mean() * 100]).round(2))
print("시도별 비율", t.groupby("시도")["등급"].value_counts(normalize=True).unstack().round(2).to_string())
print("같은 단지 평균값 구분별 가격대")
print(t.groupby("값").ape.agg(["size", "mean"]).round(2))
