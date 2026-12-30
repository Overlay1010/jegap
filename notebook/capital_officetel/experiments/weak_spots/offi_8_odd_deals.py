"""오피스텔: 크게 틀린 거래가 비정상 거래인가"""

import numpy as np
import pandas as pd

OUT = "data/snapshots/capital/2026-12/model/weak_spots"
B = "data/snapshots/capital/2026-12/"
K = ["sggCd", "umdNm", "jibun", "offiNm"]
raw = pd.read_parquet(B + "merged/offi_trade.parquet")
n = lambda c: pd.to_numeric(raw[c].astype(str).str.replace(",", ""), errors="coerce")
raw["계약일"] = pd.to_datetime(dict(year=n("dealYear"), month=n("dealMonth"), day=n("dealDay")))
raw["거래금액"] = n("dealAmount").astype(float)
raw["면적"] = n("excluUseAr").round(2)
raw["층"] = n("floor").astype(float)
print("원본에서 매도자 칸이 채워진 비율(해마다)", raw["slerGbn"].notna().groupby(raw["계약일"].dt.year).mean().round(2).to_dict())
o = pd.read_parquet(B + "features/offi_rows.parquet")
o["면적"] = o["면적"].round(2)
o["층"] = o["층"].astype(float)
o["거래금액"] = o["거래금액"].astype(float)
J = ["umdNm", "jibun", "offiNm", "계약일", "거래금액", "면적", "층"]
info = raw[raw["cdealType"].ne("O")].drop_duplicates(J)[J + ["slerGbn", "buyerGbn", "estateAgentSggNm", "sggNm"]].assign(있음=1)
m = o.merge(info, on=J, how="left")
late = m["계약일"].ge("2025-07-01")
print(
    "줄이 이어진 비율 %",
    round(m["있음"].notna().mean() * 100, 1),
    "2025-07 뒤",
    round(m.loc[late, "있음"].notna().mean() * 100, 1),
    "그중 매도자 칸 있음",
    round(m.loc[late, "slerGbn"].notna().mean() * 100, 1),
)
print(
    raw.loc[raw["계약일"].ge("2025-07-01"), "slerGbn"].value_counts(dropna=False).to_dict(),
    raw.loc[raw["계약일"].ge("2025-07-01"), "buyerGbn"].value_counts(dropna=False).to_dict(),
)
d = pd.read_parquet(OUT + "/o.parquet")
d = d[d["모델"].eq("경기인천") & d["화면"] & ~d["통째"] & d["월"].astype(str).ge("2025-07")].copy()
d["면적"] = d["면적"].round(2)
d["층"] = d["층"].astype(float)
d["거래금액"] = d["거래금액"].astype(float)
key = ["건물", "계약일", "거래금액", "면적", "층"]
d = d.merge(m.drop_duplicates(key)[key + ["slerGbn", "buyerGbn", "estateAgentSggNm", "있음"]], on=key, how="left")
print("잰 거래에 이어진 비율", round(d["있음"].notna().mean() * 100, 1), len(d))
d["ape"] = (np.exp(-d.r) - 1).abs() * 100
g = np.where(d.ape <= 25, "나머지", np.where(d.r < 0, "싸게", "비싸게"))
biz = lambda c: d[c].notna() & d[c].ne("개인")
d["법인매도"], d["법인매수"] = biz("slerGbn"), biz("buyerGbn")
d["하루2채"] = d.groupby(["건물", "계약일"]).r.transform("size") > 1
print(d.groupby(g)[["법인매도", "법인매수", "하루2채"]].mean().mul(100).round(1).assign(건=pd.Series(g).value_counts()).to_string())
al = o[o["거래유형"].ne("직거래")]
G = {k: (x["계약일"].to_numpy(), np.log(x["㎡당"]).to_numpy()) for k, x in al.groupby(["건물", "면적키"])}


def rel(b, a, D, p):
    q = G.get((b, a))
    if q is None:
        return np.nan, 0
    k = np.abs((q[0] - D).astype("timedelta64[D]").astype(int)) <= 365
    j = np.flatnonzero(k & (q[0] == D) & np.isclose(q[1], p))
    k[j[:1]] = False
    return (np.exp(p - np.median(q[1][k])) - 1) * 100 if k.sum() >= 3 else np.nan, k.sum()


R = [rel(*x) for x in zip(d["건물"], d["면적키"], d["계약일"].to_numpy(), np.log(d["㎡당"]))]
d["견준"] = [r[0] for r in R]
x = d[g == "싸게"]
w = x["견준"]
print("싸게", len(x), "견줄 거래 3건↑", w.notna().sum(), "20%↓", (w < -20).sum(), "10~20%↓", ((w >= -20) & (w < -10)).sum(), "비슷", (w >= -10).sum())
print("나머지 거래 중 20%↓", round((d.loc[g == "나머지", "견준"] < -20).sum() / d.loc[g == "나머지", "견준"].notna().sum() * 100, 2), "%")
ex = d["법인매도"] | d["법인매수"] | d["하루2채"]
print(
    "법인이나 하루 여러 채",
    int(ex[g == "싸게"].sum()),
    "/",
    len(x),
    "| 빼면",
    round(d.ape.mean(), 2),
    "→",
    round(d[~ex].ape.mean(), 2),
    "| 25%↑ 모두 빼면",
    round(d[g == "나머지"].ape.mean(), 2),
)
alln = ex[g == "싸게"] | (w < -20)
print("셋 중 하나라도", int(alln.sum()))
for s, z in d.groupby("시도"):
    print(s, round(z.ape.mean(), 2), "→ 25%↑ 빼면", round(z[z.ape <= 25].ape.mean(), 2))
