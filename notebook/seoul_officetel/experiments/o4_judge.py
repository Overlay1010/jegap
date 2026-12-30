# 노트북 04: 검증 · 시험 판정
import sys
from o4_lib import *

d = load()
seg = sys.argv[1]
a = {"검증": "2025-07_2025-12", "시험": "2026-01_2026-06"}[seg]
w = pd.read_parquet(f"o4_fin_{a}.parquet").set_index("i")
s = pd.read_parquet(f"o4_serve_{a}.parquet").set_index("i")
x = d.loc[w.index].copy()
P = x["㎡당"]
assert (x["구분"] == seg).all() and len(x) == ((d["구분"] == seg) & d["중개"]).sum()
tr = d[(d["구분"] == "학습") & d["중개"]]
gr = (tr["㎡당"] / tr["기준시가㎡당"]).groupby(tr["구"]).median()
x["A"] = x["직전㎡당"]
x["D"] = x["A"].fillna(x["기준시가㎡당"] * x["구"].map(gr))
x["M"] = np.exp(w["p0"])
x["M5"] = np.exp(w["p"])
x["MS"] = np.exp(s["ps"])
gap = x["직전경과일"]
bld365 = x["건물365건수"] > 0
G = {
    "전체": x["A"].notna() | True,
    "직전가 있음": x["A"].notna(),
    "1년 안 있음 (판정 대상)": gap <= 365,
    " 180일 안": gap <= 180,
    " 181~365일": (gap > 180) & (gap <= 365),
    "1년 안 없음": ~(gap <= 365),
    "  그중 같은 건물 1년 안 거래 있음": ~(gap <= 365) & bld365,
    "  그중 건물 거래도 없음": ~(gap <= 365) & ~bld365,
}
R = []
for g, k in G.items():
    r = {"집단": g, "건수": int(k.sum())}
    for n in ("A", "D", "M", "M5", "MS"):
        e = ape(P[k], x.loc[k, n])
        ok = ~np.isnan(e)
        r[n] = e[ok].mean() if ok.mean() > 0.5 else np.nan
    e = ape(P[k], x.loc[k, "M"])
    r["중앙"] = np.median(e)
    r["10%안"] = 100 * (e <= 10).mean()
    R.append(r)
print(seg)
print(pd.DataFrame(R).round(2).to_string(index=False))


def boot(k, base):
    e = pd.DataFrame({"b": x.loc[k, "건물"], "v": ape(P[k], x.loc[k, "M"]) - ape(P[k], x.loc[k, base])}).dropna()
    g = e.groupby("b")["v"].agg(["sum", "size"]).to_numpy()
    rng = np.random.default_rng(0)
    i = rng.integers(0, len(g), (2000, len(g)))
    q = g[i].sum(1)
    return len(e), e["v"].mean().round(3), np.percentile(q[:, 0] / q[:, 1], [2.5, 97.5]).round(3).tolist()


print("① 직전가 있음: 모델 − 직전가", boot(x["A"].notna(), "A"))
print("② 1년 안 없음: 모델 − 단순 규칙", boot(~(gap <= 365), "D"))
m = x["계약일"].dt.to_period("M")
e = pd.DataFrame({"모델": ape(P, x["M"]), "직전가": ape(P, x["A"])}, index=x.index)[x["A"].notna()]
print(e.groupby(m[x["A"].notna()]).mean().round(2).T.to_string())
