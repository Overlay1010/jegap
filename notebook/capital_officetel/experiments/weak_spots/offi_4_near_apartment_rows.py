"""오피스텔: 근처 아파트 시세 · 주간 지수 칸 만들기

오피스텔 줄마다 근처 아파트 입력 8칸. 거래일 30일 전까지의 아파트 중개거래와 이미 공표된 주간 지수만 쓴다."""

import numpy as np
import pandas as pd
from apt_core import capital
from sklearn.neighbors import BallTree

OUT = "data/snapshots/capital/2026-12/model/weak_spots"
D = OUT
F = "data/snapshots/capital/2026-12/features/"
o = pd.read_parquet(F + "offi_rows.parquet")
f = pd.read_parquet(F + "offi_inputs.parquet")
assert len(o) == len(f)
cols = ["단지일련번호", "계약일자", "시군구명", "전용면적", "거래금액", "거래유형", "해제여부", "위도", "경도"]
a = pd.read_parquet(F + "apt_trade_features.parquet", columns=cols)
s = pd.read_parquet(
    "data/v2_5year_seoul/processed/v2_trade.parquet",
    columns=["단지일련번호", "계약일자", "시군구명", "전용면적", "거래금액", "거래유형", "위도", "경도"],
)
a = pd.concat([a[a["해제여부"].ne("O")], s])
a = a[a["거래유형"].eq("중개거래") & a["위도"].notna()]
a["v"] = np.log(a["거래금액"].astype(float) / a["전용면적"].astype(float))
day = lambda x: (pd.to_datetime(x) - pd.Timestamp("2015-01-01")).dt.days.to_numpy()
# 단지마다 자리 하나, 거래는 단지별 날짜순
a["d"] = day(a["계약일자"])
a = a.sort_values(["단지일련번호", "d"])
cx = a.groupby("단지일련번호").agg(lat=("위도", "first"), lon=("경도", "first"))
a["c"] = cx.index.get_indexer(a["단지일련번호"])
# 단지 × 달 평균 → 넓은 표 (달은 끝난 뒤 30일이 지나야 쓴다)
a["m"] = (pd.to_datetime(a["계약일자"]).dt.year - 2020) * 12 + pd.to_datetime(a["계약일자"]).dt.month - 1
M = a["m"].max() + 1
N = np.zeros((len(cx), M))
V = np.zeros((len(cx), M))
np.add.at(N, (a["c"], a["m"]), 1)
np.add.at(V, (a["c"], a["m"]), a["v"])
cn, cv = np.cumsum(np.c_[np.zeros(len(cx)), N], 1), np.cumsum(np.c_[np.zeros(len(cx)), V], 1)
ok = (o["위도"].notna() & o["경도"].notna()).to_numpy()
b = o.loc[ok].drop_duplicates("건물")[["건물", "위도", "경도"]].reset_index(drop=True)
idx, km = BallTree(np.radians(cx.to_numpy()), metric="haversine").query_radius(
    np.radians(b[["위도", "경도"]].to_numpy(float)), 1.5 / 6371, return_distance=True
)
W = dict(zip(b["건물"], zip(idx, [np.exp(-k * 6371 / 0.5) for k in km])))


def mon(x):
    x = pd.to_datetime(x) - pd.Timedelta(30, "D")
    return ((x.dt.year - 2020) * 12 + x.dt.month - 1).clip(0, M).fillna(0).astype(int).to_numpy()  # 이 값보다 앞 달까지 쓴다


now = mon(o["계약일"])
last = pd.to_datetime(o["계약일"]) - pd.to_timedelta(f["직전경과일"], unit="D")
then = mon(last)
has = f["직전경과일"].notna().to_numpy()
L = np.full((len(o), 3), np.nan)
C = np.full(len(o), np.nan)
n = np.zeros(len(o))
for i, (h, t, u) in enumerate(zip(o["건물"], now, then)):
    if h not in W:
        continue
    j, w = W[h]
    if not len(j):
        continue
    lo = max(0, t - 12)
    k = cn[j, t] - cn[j, lo]
    z = cv[j, t] - cv[j, lo]
    q = k > 0
    if q.any():
        L[i, 0] = np.average(z[q] / k[q], weights=w[q] * np.minimum(k[q], 10))
        n[i] = k.sum()

    def chg(p):  # 같은 단지끼리만 견준 변화 (구성이 바뀐 탓을 뺀다)
        l1, l0 = max(0, t - 6), max(0, p - 6)
        k1, k0 = cn[j, t] - cn[j, l1], cn[j, p] - cn[j, l0]
        q = (k1 > 0) & (k0 > 0)
        return (
            np.average((cv[j, t] - cv[j, l1])[q] / k1[q] - (cv[j, p] - cv[j, l0])[q] / k0[q], weights=w[q] * np.minimum(np.minimum(k1, k0)[q], 10))
            if q.any()
            else np.nan
        )

    if has[i] and u > 6:
        C[i] = chg(u) if u < t else 0.0
    if t > 12:
        L[i, 1] = chg(t - 12)
g = o["구"].str.replace("경기도 ", "").str.replace("인천광역시 ", "")
areas = pd.DataFrame({"시도": np.where(o["구"].str.startswith("경기"), "경기", "인천"), "시군구명": g}).drop_duplicates()
raw = pd.read_parquet("data/snapshots/capital/2026-12/rone/" + capital.WEEKLY + ".parquet")
wk = capital.weekly_index(raw, areas)
wk["when"] = pd.to_datetime(wk["주"].astype(str).str.replace("-", "").str[:8])
P = wk.pivot_table(index="when", columns="자치구", values="지수").sort_index().ffill()
T = P.index.values


def at(x):
    i = np.searchsorted(T, (pd.to_datetime(x) - pd.Timedelta(10, "D")).to_numpy(), "right") - 1
    c = P.columns.get_indexer(g)
    r = np.log(P.to_numpy()[np.maximum(i, 0), c])
    r[(i < 0) | (c < 0) | pd.isna(x).to_numpy()] = np.nan
    return r


x = pd.DataFrame(
    {
        "아파트㎡당": L[:, 0],
        "아파트변화_직전뒤": C,
        "아파트변화_1년": L[:, 1],
        "아파트거래수": n,
        "지수변화_직전뒤": at(o["계약일"]) - at(last),
        "지수변화_13주": at(o["계약일"]) - at(o["계약일"] - pd.Timedelta(91, "D")),
        "지수변화_52주": at(o["계약일"]) - at(o["계약일"] - pd.Timedelta(364, "D")),
    }
)
x["아파트대비직전"] = np.log(f["직전㎡당"].astype(float)) - (x["아파트㎡당"] - x["아파트변화_직전뒤"].fillna(0))
x.to_parquet(D + "/apt_in.parquet")
print(x.describe().round(3).T[["count", "mean", "std", "min", "max"]])
