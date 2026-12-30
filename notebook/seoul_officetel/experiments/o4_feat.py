"""오피스텔 모델 입력 표 (노트북 04). 모든 값은 계약일 30일 전까지의 거래로만 만든다.

python o4_feat.py          계약일 기준 (학습 · 공식 성적)
python o4_feat.py serve    화면에 걸린 판의 기준일 기준 (서비스 조건 확인)
python o4_feat.py nobulk   일괄 매매(같은 날 · 건물 · 면적 · 값 3건 이상)를 참고 거래에서 뺌 (시험, 떨어짐)
"""

import os
import sys
import time

import numpy as np
import pandas as pd
from apt_core import merge
from jegap_pipeline.collect import ROOT
from sklearn.neighbors import BallTree

PROC = ROOT / "data" / "officetel_seoul" / "processed"
LAG = 30  # 신고 기한(일)
KIND = sys.argv[1] if len(sys.argv) > 1 else ""
os.chdir(ROOT / "work" / "officetel04")
raw = pd.read_parquet(PROC / "officetel_trade_raw.parquet")
t = pd.read_parquet(PROC / "officetel_trade_location.parquet")
kind = raw.loc[raw["cdealType"].fillna("") != "O", ["dealingGbn", "거래금액"]].reset_index(drop=True)
assert (kind["거래금액"] == t["거래금액"]).all()  # 줄 순서가 같다
t["거래유형"] = kind["dealingGbn"].fillna("빈칸")
t["비율"] = t["㎡당"] / t["기준시가㎡당"]  # 기준시가로 나눈 값: 면적 · 층 · 건물이 달라도 견줄 수 있다
day = t["계약일"].to_numpy("datetime64[D]").astype(int)
qday = merge.serving_date(t["계약일"]).to_numpy("datetime64[D]").astype(int) if KIND == "serve" else day
t["묶음"] = (t.groupby(["계약일", "건물", "면적키", "거래금액"])["층"].transform("size") >= 3).to_numpy()
ref = (t["거래유형"] != "직거래").to_numpy()
if KIND == "nobulk":
    ref &= ~t["묶음"].to_numpy()


def recent(qk, qd, rk, rd, vals: dict, window: int, last: int | None = None) -> pd.DataFrame:
    """같은 열쇠의 거래 중 계약일이 [기준일 − window, 기준일 − 30일]인 것의 중앙값 · 건수 (last가 있으면 그중 마지막 몇 건만)."""
    order = np.lexsort((rd, rk))
    rk, rd = rk[order], rd[order]
    vals = {k: v[order] for k, v in vals.items()}
    keys, start = np.unique(rk, return_index=True)
    end = np.append(start[1:], len(rk))
    pos = {k: (a, b) for k, a, b in zip(keys, start, end, strict=True)}
    out = {k: np.full(len(qk), np.nan) for k in vals} | {"건수": np.zeros(len(qk))}
    for i, (k, d) in enumerate(zip(qk, qd, strict=True)):
        if k not in pos:
            continue
        a, b = pos[k]
        lo, hi = a + np.searchsorted(rd[a:b], d - window), a + np.searchsorted(rd[a:b], d - LAG, side="right")
        if hi <= lo:
            continue
        out["건수"][i] = hi - lo
        lo = max(lo, hi - last) if last else lo
        for n, v in vals.items():
            x = v[lo:hi]
            x = x[~np.isnan(x)]
            if len(x):
                out[n][i] = np.median(x)
    return pd.DataFrame(out)


code = lambda s: pd.factorize(s)[0]  # noqa: E731
unit = code(t["건물"] + "|" + t["면적키"].astype(str))
bld = code(t["건물"])
gu = code(t["구"])
ppm, ratio = t["㎡당"].to_numpy(float), t["비율"].to_numpy(float)

# --- 직전 같은 면적 거래 자세히
s0 = time.time()
r = pd.DataFrame({"u": unit, "사용": day + LAG, "직전층": t["층"].astype(float), "직전기준시가": t["기준시가㎡당"], "직전㎡당": t["㎡당"], "직전계약": day})[ref]
r = r.sort_values(["사용", "직전계약"], kind="stable").drop_duplicates(["u", "사용"], keep="last")
q = pd.DataFrame({"u": unit, "d": qday, "i": np.arange(len(t))}).sort_values("d", kind="stable")
j = pd.merge_asof(q, r, left_on="d", right_on="사용", by="u").sort_values("i").reset_index(drop=True)
f = pd.DataFrame(index=t.index)
f["직전㎡당"] = j["직전㎡당"]
f["직전경과일"] = j["d"] - j["직전계약"]
assert (f["직전경과일"].dropna() >= LAG).all()
if not KIND:
    assert np.isclose(f["직전경과일"], t["직전경과일"], equal_nan=True).all()  # 노트북 02와 같은 직전 거래
f["층차"] = t["층"] - j["직전층"]
f["직전_기준시가보정㎡당"] = j["직전㎡당"] * (t["기준시가㎡당"] / j["직전기준시가"])
x = recent(unit, qday, unit[ref], day[ref], {"m": ppm[ref]}, 365, last=3)
f["직전3건중위㎡당"] = x["m"]
f["같은면적1년건수"] = x["건수"]

# --- 같은 건물 (다른 면적 포함)
for w in (180, 365):
    x = recent(bld, qday, bld[ref], day[ref], {"비율": ratio[ref], "㎡당": ppm[ref]}, w)
    f[f"건물{w}비율"], f[f"건물{w}㎡당"], f[f"건물{w}건수"] = x["비율"], x["㎡당"], x["건수"]
f["건물추정㎡당"] = f["건물365비율"] * t["기준시가㎡당"]
print("건물", round(time.time() - s0), "초")

# --- 주변 500m (자기 건물 빼고), 구
B = t.drop_duplicates("건물")[["건물", "위도", "경도"]].assign(b=lambda d: bld[d.index]).dropna()
tree = BallTree(np.radians(B[["위도", "경도"]]), metric="haversine")
near = tree.query_radius(np.radians(B[["위도", "경도"]]), 500 / 6_371_008.8)
bs = B["b"].to_numpy()
rows_by = {k: v for k, v in pd.Series(np.arange(len(t))[ref]).groupby(bld[ref]).apply(np.array).items()}
q_by = {k: np.array(v) for k, v in pd.Series(np.arange(len(t))).groupby(bld).groups.items()}
for c in ("주변비율", "주변㎡당", "주변건수"):
    f[c] = np.nan
area = t["면적"].to_numpy()
nr, np_, nn = np.full(len(t), np.nan), np.full(len(t), np.nan), np.full(len(t), np.nan)
for me, nb in zip(bs, near, strict=True):
    o = [rows_by[k] for k in bs[nb] if k != me and k in rows_by]
    if not o:
        continue
    o = np.concatenate(o)
    o = o[np.argsort(day[o], kind="stable")]
    od = day[o]
    for i in q_by[me]:
        s = o[np.searchsorted(od, qday[i] - 365) : np.searchsorted(od, qday[i] - LAG, side="right")]
        nn[i] = len(s)
        if len(s):
            v = ratio[s]
            v = v[~np.isnan(v)]
            nr[i] = np.median(v) if len(v) else np.nan
            near_area = s[np.abs(np.log(area[s] / area[i])) < 0.3]  # 면적이 ±30%쯤인 것만
            np_[i] = np.median(ppm[near_area]) if len(near_area) else np.nan
f["주변비율"], f["주변㎡당"], f["주변건수"] = nr, np_, nn
f["주변추정㎡당"] = f["주변비율"] * t["기준시가㎡당"]
x = recent(gu, qday, gu[ref], day[ref], {"비율": ratio[ref], "㎡당": ppm[ref]}, 120)
f["구비율"], f["구㎡당"] = x["비율"], x["㎡당"]
print("주변", round(time.time() - s0), "초")

# --- 임대: 전세, 월세 환산 (보증금 + 월세 × 12 ÷ 5%)
rent = pd.read_parquet(PROC / "officetel_rent_raw.parquet", columns=["sggCd", "umdNm", "jibun", "offiNm", "excluUseAr", "deposit", "monthlyRent", "계약일"])
a = rent["excluUseAr"].astype(float)
rb = rent["sggCd"] + "|" + rent["umdNm"] + "|" + rent["jibun"] + "|" + rent["offiNm"]
rd = rent["계약일"].to_numpy("datetime64[D]").astype(int)
je = (rent["monthlyRent"] == 0).to_numpy()
jv = (rent["deposit"] / a).to_numpy(float)
cv = ((rent["deposit"] + rent["monthlyRent"] * 12 / 0.05) / a).to_numpy(float)
k = pd.factorize(pd.concat([t["건물"], rb], ignore_index=True))[0]
kb, krb = k[: len(t)], k[len(t) :]
k = pd.factorize(pd.concat([t["건물"] + "|" + t["면적키"].astype(str), rb + "|" + a.round().astype(str)], ignore_index=True))[0]
ku, kru = k[: len(t)], k[len(t) :]
f["전세㎡당"] = t["직전전세"] / t["면적"] if KIND != "serve" else recent(ku, qday, kru[je], rd[je], {"v": jv[je]}, 365, last=1)["v"]
x = recent(ku, qday, kru[je], rd[je], {"v": jv[je]}, 365, last=5)
f["전세5건㎡당"], f["전세1년건수"] = x["v"], x["건수"]
x = recent(ku, qday, kru[~je], rd[~je], {"v": cv[~je]}, 365, last=5)
f["월세환산㎡당"], f["월세1년건수"] = x["v"], x["건수"]
f["건물전세㎡당"] = recent(kb, qday, krb[je], rd[je], {"v": jv[je]}, 365)["v"]
f["건물월세환산㎡당"] = recent(kb, qday, krb[~je], rd[~je], {"v": cv[~je]}, 365)["v"]
print("임대", round(time.time() - s0), "초")

# --- 건물 정보: 기준시가 호별 표 (계약 연도 고시분)
BP = {2021: "20210101", 2022: "20220101", 2023: "20230228", 2024: "20240101", 2025: "20250101", 2026: "20260101"}
lot = t["jibun"].str.split("-", expand=True)
t["번지"], t["호"], t["연도"] = lot[0].str.zfill(4), lot[1].fillna("0").str.zfill(4), t["계약일"].dt.year
info, own = [], []
for yr, nm in BP.items():
    b = pd.read_parquet(PROC / f"officetel_base_price_seoul_{nm}.parquet")
    b = b[b["건물층구분코드"] == "지상층"]
    b = pd.DataFrame(
        {
            "연도": yr,
            "법정동코드": b["법정동코드"],
            "번지": b["번지"].str.zfill(4),
            "호": b["호"].str.zfill(4),
            "층": pd.to_numeric(b["상가건물층주소"], errors="coerce"),
            "면적키": pd.to_numeric(b["전용면적"]).round(),
            "전용": pd.to_numeric(b["전용면적"]),
            "공유": pd.to_numeric(b["공유면적"]),
        }
    )
    b["전용률"] = b["전용"] / (b["전용"] + b["공유"])
    g = b.groupby(["연도", "법정동코드", "번지", "호"])
    info.append(g.agg(호수=("전용", "size"), 최고층=("층", "max"), 평균전용=("전용", "mean"), 면적종류=("면적키", "nunique")).reset_index())
    own.append(b.groupby(["연도", "법정동코드", "번지", "호", "면적키"]).agg(전용률=("전용률", "median"), 같은면적호수=("전용", "size")).reset_index())
bk = ["연도", "법정동코드", "번지", "호"]
x = t[bk + ["면적키"]].merge(pd.concat(info), on=bk, how="left").merge(pd.concat(own), on=bk + ["면적키"], how="left")
assert len(x) == len(t)
for c in ("호수", "최고층", "평균전용", "면적종류", "전용률", "같은면적호수"):
    f[c] = x[c].to_numpy()
f["층비율"] = t["층"] / f["최고층"]

# --- 시장: 기준금리(전월) · 주담대 · 전세대출 금리(2개월 앞, 공표가 다음 달 말)
ext = ROOT / "data" / "external"
per = t["계약일"].dt.to_period("M")


def monthly(path, item):
    s = pd.read_csv(path)
    s = s[s["계정항목"].str.strip() == item].iloc[0].drop(["통계표", "계정항목", "단위", "변환"])
    s.index = pd.PeriodIndex(s.index.str.strip().str[:7].str.replace("/", "-"), freq="M")
    return s.astype(float)


base = monthly(ext / "base_rate_monthly.csv", "한국은행 기준금리")
loan = monthly(ext / "mortgage_rent_loan_rate_monthly.csv", "주택담보대출")
f["기준금리"] = base.reindex(per - 1).to_numpy()
f["주담대금리"] = loan.reindex(per - 2).to_numpy()
f["주담대3개월변화"] = f["주담대금리"] - loan.reindex(per - 5).to_numpy()
x = recent(np.zeros(len(t), int), qday, np.zeros(ref.sum(), int), day[ref], {"비율": ratio[ref]}, 120)
f["서울비율"], f["서울120일건수"] = x["비율"], x["건수"]

f["월번호"] = (t["계약일"].dt.year - 2021) * 12 + t["계약일"].dt.month
keep = [
    "묶음",
    "구분",
    "중개",
    "거래유형",
    "계약일",
    "구",
    "건물",
    "면적",
    "면적키",
    "층",
    "연식",
    "위도",
    "경도",
    "거래금액",
    "㎡당",
    "기준시가㎡당",
    "직전가",
    "직전전세",
    "승하차_1km",
    "아침하차비율_1km",
    "매출_500m",
    "청년매출비율_500m",
    "심야매출비율_500m",
    "1인세대비율",
]
d = pd.concat([t[keep], f], axis=1)
d.to_parquet({"": "o4_feat", "serve": "o4_feat_serve", "nobulk": "o4_feat_nb"}[KIND] + ".parquet")
ev = d[d["구분"].isin(["학습", "검증", "시험"]) & d["중개"]]
print(d.shape, round(time.time() - s0), "초")
print(ev[f.columns].notna().groupby(ev["구분"]).mean().T.mul(100).round(1).to_string())
