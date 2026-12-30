"""오피스텔: 역 · 점포 · 일자리 · 학원 · 금리 · 인구 칸을 넣어 다시 배우기

경기 · 인천 오피스텔에 위치 · 시장 입력 (서울에서만 시험했던 것을 처음 시험). 규칙은 at.py와 같다 (2026-12-30, 결과 전):
2024상 · 2024하 · 2025상 × 난수 0 · 1, 화면에 있는 집 전체에서 평균 0.05%p 이상 낮고 두 묶음 이상에서 낮은 후보만 확인 기간으로."""

import sys
import re

sys.path.insert(0, "notebook/capital_officetel/experiments")
import lightgbm as lgb
import numpy as np
import pandas as pd
from offi_5_near_apartment import FEAT, ask, f, mon, of, t, y
from sklearn.neighbors import BallTree

OUT = "data/snapshots/capital/2026-12/model/weak_spots"
D = OUT
ok = (t["위도"].notna() & t["경도"].notna()).to_numpy()
at = np.radians(t.loc[ok, ["위도", "경도"]].to_numpy(float))
day = t.loc[ok, "계약일"].to_numpy()


def near(p, open_, close=None, k=40):
    d, i = BallTree(np.radians(p), metric="haversine").query(at, k=min(k, len(p)))
    live = (open_[i] <= day[:, None]) & ((close[i] > day[:, None]) if close is not None else True)
    d = np.where(live, d * 6371, np.inf)
    j = d.argmin(1)
    r = np.arange(len(d))
    v = d[r, j]
    return np.where(np.isfinite(v), v, np.nan), i[r, j]


def put(n, v):
    f[n] = np.nan
    f.loc[ok, n] = v


old = np.datetime64("1900-01-01")
C = "data/capital/"
s = pd.read_parquet(C + "stations.parquet")
so = pd.to_datetime(s["개통일"]).fillna(pd.Timestamp(old)).to_numpy()
km, i = near(s[["위도", "경도"]].to_numpy(float), so)
put("역거리", km)
z = pd.read_parquet("data/external/location/subway_monthly.parquet")
z = z.groupby(["역", "USE_MM"], as_index=False)[["전체", "아침승차", "아침하차"]].sum()
norm = lambda q: q.str.replace(r"\(.*\)|역$", "", regex=True).str.strip()
z["역"] = norm(z["역"])
z = z.groupby(["역", "USE_MM"], as_index=False)[["전체", "아침승차", "아침하차"]].sum()
q = pd.DataFrame({"역": norm(s["역사명"]).to_numpy()[i], "USE_MM": ((pd.DatetimeIndex(day) - pd.DateOffset(months=2)).strftime("%Y%m")).astype(int)})
z["USE_MM"] = z["USE_MM"].astype(int)
q = q.merge(z, on=["역", "USE_MM"], how="left")
put("역이용량", np.log1p(q["전체"].to_numpy(float)))
put("역출근지", (q["아침하차"] / (q["아침하차"] + q["아침승차"])).to_numpy(float))
b = pd.read_parquet(C + "stores.parquet")
b = b[b["위도"].notna()]
bo = pd.to_datetime(b["인허가일자"]).fillna(pd.Timestamp(old)).to_numpy()
bc = pd.to_datetime(b["폐업일자"]).fillna(pd.Timestamp("2100-01-01")).to_numpy()
put("대형점포거리", near(b[["위도", "경도"]].to_numpy(float), bo, bc)[0])
j = pd.read_parquet(FEAT / "jobs.parquet")
put("일자리거리", near(j[["위도", "경도"]].to_numpy(float), np.full(len(j), old))[0])
put(
    "강남거리",
    6371
    * 2
    * np.arcsin(
        np.sqrt(
            np.sin((at[:, 0] - np.radians(37.498)) / 2) ** 2
            + np.cos(at[:, 0]) * np.cos(np.radians(37.498)) * np.sin((at[:, 1] - np.radians(127.0276)) / 2) ** 2
        )
    ),
)
a = pd.read_parquet(C + "academy.parquet")
a["기준월"] = a["기준월"].astype(str)
qs = sorted(a["기준월"].unique())
use = (pd.DatetimeIndex(day) - pd.DateOffset(months=3)).strftime("%Y%m").to_numpy()
pick = np.searchsorted(qs, use, "right") - 1
v = np.full(len(at), np.nan)
for n, m in enumerate(qs):
    k = np.flatnonzero(pick == n)
    if len(k):
        p = a.loc[a["기준월"].eq(m), ["위도", "경도"]].dropna().to_numpy(float)
        v[k] = BallTree(np.radians(p), metric="haversine").query_radius(at[k], 1 / 6371, count_only=True)
put("학원수1km", v)
LOC = ["역거리", "역이용량", "역출근지", "대형점포거리", "일자리거리", "강남거리", "학원수1km"]
g = pd.read_parquet(FEAT / "region_month.parquet")
MK = [c for c in ("주담대금리_최근공표", "매매수급지수_lag2", "인구_12m증감률", "세대_12m증감률", "순이동률_6m", "전세수급지수_lag2") if c in g]
g["k"] = g["자치구"] + "|" + pd.PeriodIndex(g["기준월"].astype(str), freq="M").astype(str)
g = g.drop_duplicates("k").set_index("k")
key = t["구"].str.replace("경기도 ", "").str.replace("인천광역시 ", "") + "|" + mon.astype(str)
for c in MK:
    f[c] = pd.to_numeric(g[c], errors="coerce").reindex(key).to_numpy()
print("빈칸 %", (f[LOC + MK].isna().mean() * 100).round(1).to_dict(), flush=True)
SETS = {"위치·상권": LOC, "시장": MK, "둘 다": LOC + MK}
base = {}
for l in open(D + "/at.txt", encoding="utf-8"):
    if l.startswith("(") and "'지금'" in l:
        w = re.findall(r"'([^']+)', (\d), '지금'", l)[0]
        base[(w[0], int(w[1]))] = [float(x) for x in re.findall(r"float64\(([\d.]+)\)", l)]
R = []
for lab, p, q_ in (("2024상", "2024-01", "2024-06"), ("2024하", "2024-07", "2024-12"), ("2025상", "2025-01", "2025-06")):
    tr = of.training_rows(t, pd.Period(p, "M"))
    q = ask & mon.between(pd.Period(p, "M"), pd.Period(q_, "M"))
    comp = f.loc[q, "직전경과일"].le(365)
    inc = t.loc[q, "구"].str.startswith("인천")
    for seed in (0, 1):
        for k, add in SETS.items():
            m = lgb.LGBMRegressor(**{**of.PARAMS, "random_state": seed}).fit(f.loc[tr, of.COLS + add], y[tr])
            e = (np.exp(m.predict(f.loc[q, of.COLS + add]) - y[q]) - 1).abs() * 100
            R.append((lab, k, *(np.array([e.mean(), e[comp].mean(), e[~comp].mean(), e[inc].mean()]) - base[(lab, seed)])))
            print(seed, R[-1][:2], np.round(R[-1][2:], 3), flush=True)
r = pd.DataFrame(R, columns=["묶음", "입력", "전체", "비교", "나머지", "인천"])
print(r.groupby(["입력", "묶음"]).mean().round(3).to_string())
print(r.groupby("입력")[["전체", "비교", "나머지", "인천"]].mean().round(3).to_string())
