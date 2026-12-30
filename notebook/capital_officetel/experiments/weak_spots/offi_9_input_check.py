"""오피스텔: 입력값을 원본에서 다른 방법으로 다시 세어 맞대기"""

import numpy as np
import pandas as pd
from apt_core import officetel as of

B = "data/snapshots/capital/2026-12/"
o = pd.read_parquet(B + "features/offi_rows.parquet")
# ② 입력 다시 세기
f = pd.read_parquet(B + "features/offi_inputs.parquet")
past = pd.read_parquet(B + "features/offi_past.parquet")
rent = pd.read_parquet(B + "merged/offi_rent.parquet")
c = lambda s: pd.to_numeric(rent[s].astype(str).str.replace(",", ""), errors="coerce")
rent["건물"] = of.building_id(rent)
rent["D"] = pd.to_datetime(dict(year=c("dealYear"), month=c("dealMonth"), day=c("dealDay")))
rent["면"] = c("excluUseAr")
rent["dep"] = c("deposit")
rent["mon"] = c("monthlyRent")
RG = dict(list(rent[["건물", "D", "면", "dep", "mon"]].groupby("건물")))
ref = pd.concat([past[["건물", "계약일", "거래금액", "면적", "거래유형"]], o[["건물", "계약일", "거래금액", "면적", "거래유형"]]])
ref = ref[ref["거래유형"].ne("직거래")]
TG = dict(list(ref.groupby("건물")))
bad = {k: 0 for k in ("직전 금액", "직전 경과일", "1년 건수", "건물 1년 ㎡당", "전세 1년 건수", "월세 1년 건수")}
cnt = 0
for i in np.random.default_rng(1).choice(np.flatnonzero(o["계약일"].ge("2022-01-01")), 1500, False):
    r = o.iloc[i]
    g = f.iloc[i]
    T = TG[r["건물"]] if r["건물"] in TG else ref.iloc[:0]
    day = r["계약일"]
    a = (day - T["계약일"]).dt.days
    s = T[(a >= 30) & (T["면적"].round() == round(r["면적"]))]
    cnt += 1
    z = lambda u, v: (pd.isna(u) and pd.isna(v)) or (pd.notna(u) and pd.notna(v) and abs(u - v) < 1e-6 * max(1, abs(v)))
    L = s[s["계약일"].eq(s["계약일"].max())] if len(s) else s
    bad["직전 금액"] += not (len(L) == 0 and pd.isna(g["직전가"]) or any(z(q, g["직전가"]) for q in L["거래금액"]))
    bad["직전 경과일"] += not z((day - s["계약일"].max()).days if len(s) else np.nan, g["직전경과일"])
    y1 = (day - s["계약일"]).dt.days <= 365
    bad["1년 건수"] += int(y1.sum()) != int(g["같은면적1년건수"])
    h = T[(a >= 30) & (a <= 365)]
    bad["건물 1년 ㎡당"] += not z((h["거래금액"] / h["면적"]).median() if len(h) else np.nan, g["건물365㎡당"])
    e = RG.get(r["건물"])
    if e is None:
        e = rent.iloc[:0]
    k = (day - e["D"]).dt.days
    e = e[(k >= 30) & (k <= 365) & (e["면"].round() == round(r["면적"]))]
    j = e[e["mon"] == 0]
    bad["전세 1년 건수"] += len(j) != int(g["전세1년건수"])
    bad["월세 1년 건수"] += (len(e) - len(j)) != int(g["월세1년건수"])
print("입력 다시 세기", cnt, "건 가운데 안 맞는 건수", bad)
