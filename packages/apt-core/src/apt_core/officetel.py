"""오피스텔 예상 거래가 (노트북 officetel/04 · 05 · 06, 설계 v4-design 1-6).

자료 읽기(read) → 입력 34개(features) → 모델(train) → 80% 범위(band), 비슷한 건물(neighbors) · 규칙 태그(tags).
학습 행(기준일 = 계약일)과 서비스 행(기준일 = 판 날짜)이 같은 함수를 쓴다.
참고하는 거래는 계약일이 기준일 30일 전까지인 것만 — 신고 기한이 30일이라 그 전에는 다 알 수 없다. 직거래는 참고하지 않는다.

2026-12-21 다시 만듦(실험 o9): 1년 넘은 같은 건물 거래와 2016 ~ 2020 거래를 오래될수록 약하게 쓰고(history), 학습을 2021-01부터 한다.
"""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path

import lightgbm as lgb
import numpy as np
import pandas as pd
from sklearn.neighbors import BallTree
from sklearn.preprocessing import StandardScaler

from apt_core.features.base import SEOUL_GU
from apt_core.features.last_trade import CHEAP
from apt_core.models import interval as iv

LAG, YEAR = 30, 365
RENT_YIELD = 0.05  # 월세 → 보증금 환산 (노트북 04)
KEYS = ["sggCd", "umdNm", "jibun", "offiNm"]  # 실거래 응답에 단지 번호가 없어 이 네 칸이 같으면 같은 건물
LEVELS = [["층", "면적키"], ["면적키"], []]  # 기준시가를 붙이는 순서: 같은 지번의 같은 층 · 면적 → 같은 면적 → 건물 전체
COLS = [
    "구c", "위도", "경도", "면적", "층", "연식", "월번호", "기준시가㎡당", "직전㎡당", "직전경과일", "전세㎡당",
    "층차", "직전_기준시가보정㎡당", "직전3건중위㎡당", "같은면적1년건수",
    "건물180비율", "건물180㎡당", "건물180건수", "건물365비율", "건물365㎡당", "건물365건수", "건물추정㎡당",
    "전세5건㎡당", "전세1년건수", "월세환산㎡당", "월세1년건수", "건물전세㎡당", "건물월세환산㎡당",
    "긴건물_기준시가", "긴건물_㎡당", "긴건물_무게", "긴면적_기준시가", "긴면적_㎡당", "긴면적_무게",
]  # fmt: skip
PARAMS = dict(
    objective="huber", alpha=0.244, n_estimators=900, learning_rate=0.03, num_leaves=95, min_child_samples=10, subsample=0.8, subsample_freq=1,
    colsample_bytree=0.6, reg_lambda=40.0, cat_smooth=30.0, random_state=0, verbose=-1,
    n_jobs=min(4, os.cpu_count() or 1),  # 코어를 다 쓰면 다른 프로그램이 도는 PC에서 크게 느려진다
    deterministic=True, force_row_wise=True,  # 없으면 스레드 수에 따라 나무가 갈려 어떤 달은 예측이 2% 넘게 달라진다
)  # fmt: skip
TRAIN_START = pd.Timestamp("2021-01-01")
MARKET = 120  # 구 시세 = 그날 30 ~ 120일 전 거래의 가운데값
SEGMENTS, ALPHA, WINDOW = ["직전", "흐름"], 0.08, 3  # 80% 범위: m-4 ~ m-2월 잔차의 8% · 92% (노트북 05)
OOF_MONTHS = 17  # 판 하나에 필요한 달별 예측: 범위 창 3개월 + 그보다 395일 앞까지의 흐름 · 12달의 크기
PULL_GU, PULL_DIRECT, BULK = 100, 30, 5  # 범위 크기를 1로 당기는 건수, 통째로 넘긴 거래 = 한 건물이 하루에 5건 이상 (노트북 capital/14)
K = 5
AXES = {"위치": ["역거리", "중심거리"], "건물": ["평균전용", "연식", "호수", "최고층", "전용률"]}  # 비슷한 건물의 조건 (노트북 06). 가격 · 좌표는 쓰지 않는다
LOG_COLS = {"역거리", "중심거리", "평균전용", "호수", "최고층"}
CENTERS = [(37.5717, 126.9764), (37.4979, 127.0276), (37.5216, 126.9243)]  # 광화문 · 강남역 · 여의도 중 가까운 곳까지
EARTH_M = 6_371_000


# ---- 자료
def building_id(d: pd.DataFrame) -> pd.Series:
    """{구 코드}-O{지번 · 이름 해시 8자리}. 아파트 단지 번호처럼 앞 5자리가 구 코드다."""
    k = d[KEYS].fillna("").agg("|".join, axis=1)
    h = {v: f"{v[:5]}-O{hashlib.sha1(v.encode()).hexdigest()[:8]}" for v in k.unique()}
    return k.map(h)


def price_levels(price: pd.DataFrame) -> list[pd.DataFrame]:
    """호별 기준시가(연도 · 법정동코드 · 번지 · 호 · 층 · 면적키 · 고시㎡당) → 단계별 가운데 값."""
    lot = ["연도", "법정동코드", "번지", "호"]
    return [price.groupby(lot + k)["고시㎡당"].median().rename("v").reset_index() for k in LEVELS]


def base_price(rows: pd.DataFrame, levels: list[pd.DataFrame], when: pd.Series) -> np.ndarray:
    """rows마다 when이 속한 해의 기준시가(만원/㎡). 그해 파일이 아직 없으면(해마다 2 ~ 3월에 올라온다) 가장 최근 것."""
    out = np.full(len(rows), np.nan)
    have = np.sort(levels[-1]["연도"].unique())
    if not len(have):
        return out
    i = np.searchsorted(have, when.dt.year, side="right") - 1
    q = rows[["법정동코드", "번지", "호", "층", "면적키"]].astype({"층": float}).assign(연도=np.where(i >= 0, have[i], np.nan))
    for keys, level in zip(LEVELS, levels, strict=True):
        on = ["연도", "법정동코드", "번지", "호", *keys]
        v = q.merge(level, on=on, how="left", validate="many_to_one")["v"].to_numpy()
        out = np.where(np.isnan(out), v, out)
    return out


def read_price(path: Path, year: int) -> pd.DataFrame:
    b = pd.read_parquet(path, columns=["법정동코드", "번지", "호", "건물층구분코드", "상가건물층주소", "고시가격", "전용면적", "공유면적"])
    b = b[b["건물층구분코드"] == "지상층"]
    num = lambda c: pd.to_numeric(b[c], errors="coerce")  # noqa: E731
    return pd.DataFrame(
        {
            "연도": year,
            "법정동코드": b["법정동코드"],
            "번지": b["번지"].str.zfill(4),
            "호": b["호"].str.zfill(4),
            "층": num("상가건물층주소"),
            "면적키": num("전용면적").round(),
            "고시㎡당": num("고시가격") / 1e4,  # 원 → 만원
            "전용": num("전용면적"),
            "공유": num("공유면적"),
        }
    )


def read(folder: Path, dong_geojson: Path) -> dict:
    """data/officetel_seoul 모양의 폴더 → trades(해제 뺀 매매, 원본 줄 순서) · past(2016 ~ 2020 매매, 참고만) · rents · levels · price(최근 고시분, 호별)."""
    files = {}
    for p in sorted((folder / "processed").glob("officetel_base_price_seoul_*.parquet")):
        files.setdefault(int(p.stem[-8:-4]), p)  # 2022년은 1월 · 2월 파일이 같은 내용이라 앞의 것
    price = [read_price(p, y) for y, p in files.items()]
    levels = price_levels(pd.concat(price, ignore_index=True))
    dong = {k: v + "00" for k, v in dong_table(dong_geojson).items()}

    raw = pd.read_parquet(folder / "processed" / "officetel_trade_raw.parquet")
    trades = _trades(raw[raw["cdealType"].fillna("") != "O"].reset_index(drop=True), dong)
    geo = pd.read_csv(folder / "raw" / "geocode.csv", dtype={k: str for k in KEYS}).drop_duplicates(KEYS)
    trades[["위도", "경도"]] = trades[KEYS].merge(geo, on=KEYS, how="left", validate="many_to_one")[["위도", "경도"]].to_numpy()
    trades["기준시가㎡당"] = base_price(trades, levels, trades["계약일"])
    past = _trades(pd.read_parquet(folder / "processed" / "officetel_trade_2016_2020.parquet").assign(dealingGbn=None), dong)
    past["기준시가㎡당"] = base_price(past, levels, past["계약일"].clip(lower=pd.Timestamp(min(files), 1, 1)))  # 2016 ~ 2019에는 2020년 값

    r = pd.read_parquet(folder / "processed" / "officetel_rent_raw.parquet", columns=[*KEYS, "excluUseAr", "deposit", "monthlyRent", "계약일"])
    rents = r[["계약일", "deposit", "monthlyRent"]].assign(건물=building_id(r), 면적=r["excluUseAr"].astype(float))
    rents["면적키"] = rents["면적"].round()
    return {"trades": trades, "past": past, "rents": rents, "levels": levels, "price": price[-1]}


def _trades(t: pd.DataFrame, dong: dict) -> pd.DataFrame:
    lot = t["jibun"].str.split("-", expand=True).reindex(columns=[0, 1])
    area = t["excluUseAr"].astype(float)
    trades = t[[*KEYS, "계약일", "거래금액"]].assign(
        건물=building_id(t),
        구=t["sggCd"].map(SEOUL_GU),
        법정동코드=[dong.get(k) for k in zip(t["sggCd"], t["umdNm"], strict=True)],
        번지=lot[0].str.zfill(4),
        호=lot[1].fillna("0").str.zfill(4),
        면적=area,
        면적키=area.round(),
        층=pd.to_numeric(t["floor"]),
        준공=pd.to_numeric(t["buildYear"]),
        거래유형=t["dealingGbn"].fillna("빈칸"),  # 2021-11 전에는 비어 있다
        **{"㎡당": t["거래금액"] / area},
    )
    if (bad := trades["법정동코드"].isna()).any():
        raise ValueError(f"경계 파일에 없는 법정동: {sorted(trades.loc[bad, 'umdNm'].unique())[:5]}")
    return trades


def dong_table(path: Path) -> dict[tuple[str, str], str]:
    """(구 코드, 법정동 이름) → 법정동 코드 8자리."""
    p = [f["properties"] for f in json.loads(Path(path).read_text(encoding="utf-8"))["features"]]
    return {(d["emd_cd"][:5], d["emd_kor_nm"]): d["emd_cd"] for d in p}


# ---- 입력
class _Past:
    """열쇠(건물 또는 건물 × 평형)마다 계약일이 [기준일 − window, 기준일 − 30일]인 참고 거래를 찾는다."""

    STEP = 100_000  # 열쇠 × STEP + 날짜(1970년부터의 일수) 한 줄로 정렬해 두고 찾는다

    def __init__(self, rows: pd.DataFrame, ref: pd.DataFrame, keys: list[str]):
        n = len(rows)
        k = pd.concat([rows[keys], ref[keys]], ignore_index=True).groupby(keys, sort=False, dropna=False).ngroup().to_numpy()
        self.key, self.day = k[:n] * self.STEP, _days(rows["기준일"])
        at = k[n:] * self.STEP + _days(ref["계약일"])
        self.order = np.argsort(at, kind="stable")  # 같은 날이면 원본 줄 순서
        self.at, self.ref = at[self.order], ref

    def find(self, window: int | None) -> tuple[np.ndarray, np.ndarray]:
        lo = np.searchsorted(self.at, self.key + (self.day - window if window else 0), side="left")
        return lo, np.searchsorted(self.at, self.key + self.day - LAG, side="right")

    def last(self, col: str, window: int | None = None) -> np.ndarray:
        lo, hi = self.find(window)
        v = self.ref[col].to_numpy()[self.order]
        out = np.full(len(lo), np.nan)
        out[hi > lo] = v[hi[hi > lo] - 1].astype(float)
        return out

    def count(self, window: int) -> np.ndarray:
        lo, hi = self.find(window)
        return np.maximum(hi - lo, 0).astype(float)

    def median(self, col: str, window: int, last: int | None = None) -> np.ndarray:
        """last가 있으면 그중 마지막 몇 건만. 값이 빈 거래는 뺀다."""
        lo, hi = self.find(window)
        lo = np.maximum(lo, hi - last) if last else lo
        v = self.ref[col].to_numpy(float)[self.order]
        span, back = np.unique(np.column_stack([lo, hi]), axis=0, return_inverse=True)  # 층만 다른 행은 같은 거래를 본다
        med = np.full(len(span), np.nan)
        for i, (a, b) in enumerate(span):
            x = v[a:b]
            x = x[~np.isnan(x)]
            if len(x):
                med[i] = np.median(x)
        return med[back.ravel()]


def _days(s: pd.Series) -> np.ndarray:
    return s.to_numpy().astype("datetime64[D]").astype(np.int64)


def features(rows: pd.DataFrame, src: dict) -> pd.DataFrame:
    """rows(건물 · 구 · 법정동코드 · 번지 · 호 · 위도 · 경도 · 준공 · 면적 · 면적키 · 층 · 기준일) → COLS 34칸 + 직전가(실제 금액) · 직전층."""
    unit, f = ["건물", "면적키"], rows[["위도", "경도", "면적", "층"]].copy()
    day = rows["기준일"]
    f["구c"] = pd.Categorical(rows["구"], categories=sorted(SEOUL_GU.values()))
    f["연식"] = day.dt.year - rows["준공"]
    f["월번호"] = (day.dt.year - 2021) * 12 + day.dt.month
    f["기준시가㎡당"] = base_price(rows, src["levels"], day)

    ref = pd.concat([d for d in (src["past"], src["trades"]) if len(d)], ignore_index=True)
    ref = ref[ref["거래유형"].ne("직거래")]
    ref = ref.assign(비율=ref["㎡당"] / ref["기준시가㎡당"], 일=_days(ref["계약일"]))
    same, building = _Past(rows, ref, unit), _Past(rows, ref, ["건물"])
    f["직전가"], f["직전㎡당"], f["직전층"] = same.last("거래금액"), same.last("㎡당"), same.last("층")
    f["직전경과일"] = same.day - same.last("일")
    f["층차"] = f["층"] - f["직전층"]
    f["직전_기준시가보정㎡당"] = f["직전㎡당"] * (f["기준시가㎡당"] / same.last("기준시가㎡당"))
    f["직전3건중위㎡당"], f["같은면적1년건수"] = same.median("㎡당", YEAR, last=3), same.count(YEAR)
    for w in (180, YEAR):
        f[f"건물{w}비율"], f[f"건물{w}㎡당"] = building.median("비율", w), building.median("㎡당", w)
        f[f"건물{w}건수"] = building.count(w)
    f["건물추정㎡당"] = f["건물365비율"] * f["기준시가㎡당"]
    f = f.join(history(rows, ref, f["기준시가㎡당"]))

    r = src["rents"]
    r = r.assign(환산=(r["deposit"] + r["monthlyRent"] * 12 / RENT_YIELD) / r["면적"])
    full, monthly = r[r["monthlyRent"] == 0], r[r["monthlyRent"] != 0]
    a, b = _Past(rows, full, unit), _Past(rows, monthly, unit)
    f["전세㎡당"] = a.last("deposit", YEAR) / f["면적"]
    f["전세5건㎡당"], f["전세1년건수"] = a.median("환산", YEAR, last=5), a.count(YEAR)
    f["월세환산㎡당"], f["월세1년건수"] = b.median("환산", YEAR, last=5), b.count(YEAR)
    f["건물전세㎡당"] = _Past(rows, full, ["건물"]).median("환산", YEAR)
    f["건물월세환산㎡당"] = _Past(rows, monthly, ["건물"]).median("환산", YEAR)
    return f


def _market(ref: pd.DataFrame, value: np.ndarray, rows: pd.DataFrame, day: np.ndarray) -> np.ndarray:
    """rows마다 구의 [day − 120일, day − 30일] 거래의 value 가운데값 (5건부터)."""
    out, ref_gu, gu, ref_day = np.full(len(rows), np.nan), ref["구"].to_numpy(), rows["구"].to_numpy(), _days(ref["계약일"])
    for g in pd.unique(gu):
        k = np.flatnonzero((ref_gu == g) & ~np.isnan(value))
        k = k[np.argsort(ref_day[k], kind="stable")]
        at, v, q = ref_day[k], value[k], np.flatnonzero(gu == g)
        u, back = np.unique(day[q], return_inverse=True)
        span = zip(np.searchsorted(at, u - MARKET), np.searchsorted(at, u - LAG, side="right"), strict=True)
        out[q] = np.array([np.median(v[a:b]) if b - a >= 5 else np.nan for a, b in span])[back]
    return out


def history(rows: pd.DataFrame, ref: pd.DataFrame, price: pd.Series) -> pd.DataFrame:
    """같은 건물의 모든 옛 거래로 본 지금 ㎡당 가격 (실험 o9). 거래마다 '그때 구 시세보다 얼마나 비쌌나'를 무게로 평균 내 지금 구 시세에 더한다.
    긴건물 = 오래될수록(1년에 절반) · 면적이 다를수록 약하게, 긴면적 = 같은 평형만(2년에 절반). _기준시가는 기준시가 대비, _㎡당은 ㎡당 가격으로."""
    names = ["긴건물_기준시가", "긴건물_㎡당", "긴건물_무게", "긴면적_기준시가", "긴면적_㎡당", "긴면적_무게"]
    ref_day, day = _days(ref["계약일"]), _days(rows["기준일"])
    p, r = np.log(ref["㎡당"].to_numpy(float)), np.log((ref["㎡당"] / ref["기준시가㎡당"]).to_numpy(float))
    gap = np.column_stack([r - _market(ref, r, ref, ref_day), p - _market(ref, p, ref, ref_day)])  # 기준시가 대비 · ㎡당
    ref_area, ref_key = np.log(ref["면적"].to_numpy(float)), ref["면적키"].to_numpy()
    order = np.argsort(ref_day, kind="stable")
    by = pd.Series(order).groupby(ref["건물"].to_numpy()[order]).apply(np.array).to_dict()

    def mean(w, v):
        ok = ~np.isnan(v)
        s = w[ok].sum()
        return (w[ok] @ v[ok] / s if s > 1e-6 else np.nan), s

    one = rows.groupby(["건물", "면적", "면적키", "기준일"], sort=False).ngroup().to_numpy()  # 층만 다른 행은 같은 이력을 본다
    first = np.unique(one, return_index=True)[1]
    v = np.full((len(first), 6), np.nan)
    unit = zip(rows["건물"].to_numpy()[first], np.log(rows["면적"].to_numpy(float)[first]), rows["면적키"].to_numpy()[first], day[first], strict=True)
    for e, (b, area, key, d) in zip(v, unit, strict=True):
        h = by.get(b)
        if h is None or not len(h := h[: np.searchsorted(ref_day[h], d - LAG, side="right")]):
            continue
        w = 0.5 ** ((d - ref_day[h]) / YEAR) * np.exp(-np.abs(ref_area[h] - area) / 0.2)
        (e[0], e[2]), e[1] = mean(w, gap[h, 0]), mean(w, gap[h, 1])[0]
        if len(h := h[ref_key[h] == key]):
            w = 0.5 ** ((d - ref_day[h]) / (2 * YEAR))
            (e[3], e[5]), e[4] = mean(w, gap[h, 0]), mean(w, gap[h, 1])[0]
    v = v[one]
    by_price, by_m2 = _market(ref, r, rows, day)[:, None], _market(ref, p, rows, day)[:, None]
    v[:, [0, 3]] = np.exp(v[:, [0, 3]] + by_price + np.log(price.to_numpy(float))[:, None])
    v[:, [1, 4]] = np.exp(v[:, [1, 4]] + by_m2)
    return pd.DataFrame(v, columns=names, index=rows.index)


# ---- 모델 · 80% 범위
def training_rows(trades: pd.DataFrame, month: pd.Period) -> np.ndarray:
    """m월 모델 = m-2월까지의 거래, 직거래 빼고."""
    return (trades["거래유형"].ne("직거래") & trades["계약일"].ge(TRAIN_START) & trades["계약일"].lt((month - 1).start_time)).to_numpy()


def train(feat: pd.DataFrame, trades: pd.DataFrame, month: pd.Period) -> lgb.Booster:
    """feat = 모든 거래의 입력 (trades와 같은 줄). 정답은 log(㎡당 가격)."""
    use = training_rows(trades, month)
    return lgb.LGBMRegressor(**PARAMS).fit(feat.loc[use, COLS], np.log(trades.loc[use, "㎡당"])).booster_


def predict_log(booster: lgb.Booster, feat: pd.DataFrame) -> np.ndarray:
    return booster.predict(feat[COLS])


def last_trade(feat: pd.DataFrame) -> np.ndarray:
    gap = feat["직전경과일"]
    return np.select([gap <= 180, gap <= YEAR, feat["건물365건수"] > 0], ["180일 안", "181~365일", "같은 건물만"], "건물 거래 없음")


def segment(rows: pd.DataFrame, feat: pd.DataFrame, oof: pd.DataFrame) -> pd.DataFrame:
    """rows(건물 · 기준일)의 범위 구간. 건물 거래가 없으면 흐름으로 나누지 않는다 (몇 건뿐인 칸이 생긴다)."""
    last = last_trade(feat)
    recent = iv.recent_residual(pd.DataFrame({"단지일련번호": rows["건물"], "기준일": rows["기준일"]}), oof)["단지_최근잔차"]
    return pd.DataFrame({"직전": last, "흐름": np.where(last == "건물 거래 없음", iv.NO_FLOW, iv.flow_band(recent))}, index=rows.index)


def cheap_last(rows: pd.DataFrame, trades: pd.DataFrame, feat: pd.DataFrame) -> np.ndarray:
    """직전 거래가 이상하게 싼가 = 그날 알 수 있던 직전 3건 가운데값의 CHEAP 미만인가. feat = trades와 같은 줄의 입력. 이런 집의 80% 범위 포함률 58.5%."""
    ref = trades.assign(싼=(trades["㎡당"] < CHEAP * feat["직전3건중위㎡당"]).astype(float))[trades["거래유형"].ne("직거래")]
    return _Past(rows, ref, ["건물", "면적키"]).last("싼") == 1


def marks(trades: pd.DataFrame) -> pd.DataFrame:
    """화면 = 그 거래 전에 이미 보여 주던 집(같은 건물 · 전용면적이 5년 안에 거래됨), 통째 = 한 건물이 하루에 BULK건 이상 팔림."""
    unit = ["건물", "면적", "계약일"]
    every = trades[unit].drop_duplicates().sort_values(unit)
    every["앞"] = every.groupby(unit[:2])["계약일"].shift()
    before = trades[unit].merge(every, on=unit, how="left", validate="many_to_one")["앞"].to_numpy()
    sold = trades.groupby(["건물", "계약일"])["면적"].transform("size")
    return pd.DataFrame({"화면": (trades["계약일"] - before).dt.days.le(5 * YEAR + 1), "통째": sold.ge(BULK)}, index=trades.index)


def walk_forward(feat: pd.DataFrame, trades: pd.DataFrame, months: pd.PeriodIndex) -> pd.DataFrame:
    """달마다 m-2월까지로 다시 배워 그달 중개거래를 맞힌 잔차 r = log(실제 ÷ 예측)와 그 거래의 범위 구간."""
    out, per, mark = [], trades["계약일"].dt.to_period("M"), marks(trades).join(feat["직전경과일"])
    for m in months:
        t = trades[per.eq(m) & trades["거래유형"].eq("중개거래")]
        if len(t):
            out.append(t[["건물", "구", "계약일"]].assign(월=m, r=np.log(t["㎡당"]) - predict_log(train(feat, trades, m), feat.loc[t.index])))
    o = pd.concat(out).rename(columns={"계약일": "기준일"})
    o = o.assign(단지일련번호=o["건물"], 계약일자=o["기준일"], 거래유형="중개거래")
    return o.join(mark).join(segment(o, feat.loc[o.index], o))


def band(seg: pd.DataFrame, oof: pd.DataFrame, month: pd.Period) -> pd.DataFrame:
    """구간마다 log(실제 ÷ 예측)의 아래 · 위 끝 (lo · hi)."""
    return iv.attach(seg, *iv.table(oof, month, SEGMENTS, ALPHA, WINDOW), SEGMENTS)


def size(rows: pd.DataFrame, oof: pd.DataFrame, month: pd.Period) -> np.ndarray:
    """범위에 곱할 크기. rows = 구 · 직전경과일 · 화면. 지난 12달(m-13 ~ m-2) 잔차로 센다.
    구 = 비교해 줄 집이 서울 평균보다 얼마나 더 틀렸나, 직거래(또는 최근 30일 거래)뿐인 집 = 같은 '직전' 칸의 나머지 집보다 얼마나 더 틀렸나."""
    # shortcut: 서울 하나의 평균과 견준다, 경기 · 인천을 넣을 때 시도별 평균 · 30건 미만 칸 · 경과 크기를 더한다 (노트북 capital/14)
    w = oof[oof["월"].between(month - 13, month - 2) & oof["화면"]]
    miss, same = w["r"].abs(), w["직전경과일"].le(YEAR)
    gu = (miss[same] / miss[same].mean()).groupby(w.loc[same, "구"]).agg(["sum", "size"])
    out = rows["구"].map((gu["sum"] + PULL_GU) / (gu["size"] + PULL_GU)).fillna(1.0).to_numpy(float)
    rest = w[~same & ~w["통째"]]
    more = (rest["r"].abs() / rest["r"].abs().groupby(rest["직전"]).transform("mean"))[rest["직전경과일"].isna()]
    return out * np.where(rows["직전경과일"].isna() & rows["화면"], (more.sum() + PULL_DIRECT) / (len(more) + PULL_DIRECT), 1.0)


def scaled_band(rows: pd.DataFrame, feat: pd.DataFrame, seg: pd.DataFrame, oof: pd.DataFrame, month: pd.Period) -> pd.DataFrame:
    """band에 크기를 곱한 80% 범위 (노트북 capital/14). 잔차도 그달의 크기로 나눈 뒤 분위수를 낸다. rows는 모두 화면에 있는 집."""
    r = oof["r"].copy()
    for m in pd.period_range(month - (WINDOW + 1), month - 2, freq="M"):
        now = oof["월"].eq(m)
        r[now] /= size(oof[now], oof, m)
    mine = size(pd.DataFrame({"구": rows["구"], "직전경과일": feat["직전경과일"], "화면": True}, index=rows.index), oof, month)
    return band(seg, oof.assign(r=r), month).mul(mine, axis=0)


# ---- 비슷한 건물 · 태그
def buildings(trades: pd.DataFrame, price: pd.DataFrame, day: pd.Timestamp, exits: pd.DataFrame) -> pd.DataFrame:
    """좌표가 있는 건물마다 한 줄: 구 · 좌표 · 준공 · 연식 · 호수 · 최고층 · 평균전용 · 전용률 · 역거리 · 중심거리.
    호수 ~ 전용률은 가장 최근 기준시가의 같은 지번 오피스텔 호, 없으면 최고층 · 평균전용만 거래 기록으로. exits = 역 출입구 위도 · 경도."""
    lot = ["법정동코드", "번지", "호"]
    b = trades.sort_values("계약일", kind="stable").groupby("건물").agg(
        **{c: (c, "last") for c in ["구", *lot, "위도", "경도", "준공"]}, 거래면적=("면적", "median"), 거래최고층=("층", "max")
    )  # fmt: skip
    b = b.dropna(subset=["위도", "경도"])
    p = price.assign(전용률=price["전용"] / (price["전용"] + price["공유"])).groupby(lot)
    p = p.agg(호수=("전용", "size"), 최고층=("층", "max"), 평균전용=("전용", "mean"), 전용률=("전용률", "median"))
    b = b.join(p, on=lot)
    b["최고층"], b["평균전용"] = b["최고층"].fillna(b["거래최고층"]), b["평균전용"].fillna(b["거래면적"])
    b["연식"] = (day.year - b["준공"]).clip(lower=0)
    at = np.radians(b[["위도", "경도"]].to_numpy(float))
    b["역거리"] = BallTree(np.radians(exits[["위도", "경도"]].dropna().to_numpy(float)), metric="haversine").query(at)[0][:, 0] * EARTH_M
    b["중심거리"] = np.min([np.hypot((b["위도"] - y) * 111.0, (b["경도"] - x) * 88.2) for y, x in CENTERS], axis=0)  # km
    return b.drop(columns=["거래면적", "거래최고층"])


def neighbors(b: pd.DataFrame) -> pd.DataFrame:
    """b(index = 건물 번호, 구 + AXES) → 같은 구에서 조건이 가장 가까운 5곳 (모자라면 있는 만큼). 두 묶음(위치 · 건물)의 비중은 같다."""
    parts = []
    for cols in AXES.values():
        m = b[cols].astype(float)
        m = m.fillna(m.median())
        for c in LOG_COLS.intersection(cols):
            m[c] = np.log1p(m[c])
        parts.append(StandardScaler().fit_transform(m) / len(cols) ** 0.5)
    Z, gu, ids, out = np.hstack(parts), b["구"].to_numpy(), b.index.to_numpy(), []
    for i in range(len(b)):
        o = np.flatnonzero((gu == gu[i]) & (np.arange(len(b)) != i))
        d = np.linalg.norm(Z[o] - Z[i], axis=1)
        out += [(ids[i], "same_gu", r + 1, ids[o[j]], d[j]) for r, j in enumerate(np.argsort(d, kind="stable")[:K])]
    return pd.DataFrame(out, columns=["complex_id", "scope", "rank", "similar_id", "distance"])


def tags(b: pd.DataFrame) -> pd.Series:
    """규칙 태그. 연식 · 역은 아파트(tags.rule_tags)와 같은 기준 · 말. 150실 = 아파트의 작은 단지 경계와 같은 수 (집합건물법 제26조의2도 150개에서 나눈다)."""
    t = pd.DataFrame(index=b.index)
    t["규모"] = np.where(b["호수"] >= 150, "150실 이상", "")
    t["연식"] = np.select([b["연식"] <= 5, b["연식"] <= 10], ["신축", "준신축"], "")
    t["교통"] = np.select([b["역거리"] <= 250, b["역거리"] <= 500], ["역 출입구 250m 이내", "역 출입구 500m 이내"], "")
    return t.agg(lambda r: " · ".join(x for x in r if x), axis=1)
