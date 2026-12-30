"""아파트: 거래에 동 · 층을 붙인다 (apt_4 · apt_5가 쓴다)"""

import numpy as np
import pandas as pd

OUT = "data/snapshots/capital/2026-12/model/weak_spots"
D = OUT
t = pd.read_parquet(
    "data/snapshots/capital/2026-12/merged/apt_trade.parquet",
    columns=["aptSeq", "aptDong", "dealAmount", "dealYear", "dealMonth", "dealDay", "excluUseAr", "floor", "rgstDate", "dealingGbn", "cdealType"],
)
t = t[t["cdealType"].astype(str).str.strip().ne("O")]
t["d"] = pd.to_datetime(dict(year=t.dealYear.astype(int), month=t.dealMonth.astype(int), day=t.dealDay.astype(int)))
t["y"] = np.log(t["dealAmount"].astype(str).str.replace(",", "").str.strip().astype(float))
t["a"] = t["excluUseAr"].astype(float)
t["f"] = pd.to_numeric(t["floor"], errors="coerce")
t["dong"] = t["aptDong"].astype("string").str.strip().replace("", pd.NA)
t["rg"] = pd.to_datetime(t["rgstDate"].astype("string").str.strip(), format="%y.%m.%d", errors="coerce")
b = t[t["dealingGbn"].astype(str).str.contains("중개") & t["d"].ge("2023-01-01")].sort_values("d").copy()
b["g"] = b["aptSeq"].astype(str) + "|" + b["a"].round().astype(int).astype(str)
lag = (b["rg"] - b["d"]).dt.days
print(
    "등기까지 날수 25·50·75·90%", lag.quantile([0.25, 0.5, 0.75, 0.9]).tolist(), "단지당 동 수 가운데", b.groupby("aptSeq")["dong"].nunique().median()
)
# 60일 안 짝: 바로 앞 1~5번째 거래
R = []
for k in range(1, 6):
    p = b.groupby("g")[["y", "d", "dong", "f"]].shift(k)
    m = (b["d"] - p["d"]).dt.days.le(60) & b["dong"].notna() & p["dong"].notna()
    R.append(
        pd.DataFrame({"e": np.abs(np.exp(p.y - b.y) - 1)[m] * 100, "same": (b["dong"] == p["dong"])[m], "near": (b["f"] - p["f"]).abs()[m] <= 3})
    )
R = pd.concat(R)
print(R.groupby(["same", "near"]).e.agg(["size", "mean", "median"]).round(2))
b.to_parquet(D + "/trades.parquet")
# 예측할 때 아는 것만: 같은 동의 지난 잔차(등기돼 동 번호가 공개된 것)로 고치기
d = pd.read_parquet(D + "/d.parquet").reset_index(drop=True)
d["i"] = d.index
key = ["c", "d", "ar", "pr"]
d["c"], d["d"], d["ar"], d["pr"] = d["단지일련번호"].astype(str), d["계약일자"], d["전용면적"].round(2), d["거래금액"].astype(float).round()
u = t.assign(c=t["aptSeq"].astype(str), ar=t["a"].round(2), pr=np.exp(t["y"]).round()).drop_duplicates(key, keep=False)
d = d.merge(u[key + ["dong", "rg", "f"]], on=key, how="left", validate="many_to_one")
d["dong"] = d["dong"].where(d["dong"].notna())
d["res"] = d["y"] - d["적정가"]
print("동 번호가 이어진 비율", round(d["dong"].notna().mean(), 3))
d.to_parquet(D + "/d2.parquet")
