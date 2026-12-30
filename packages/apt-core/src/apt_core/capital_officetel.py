"""경기 · 인천 오피스텔 예상 거래가 (노트북 capital_officetel/01 ~ 03, 설계 v4-design 5-10). 입력 · 모델은 서울(apt_core.officetel)과 같은 함수 · 설정이고,
경기 · 인천을 함께 배운 모델 하나를 쓴다. 다른 것은 자료 읽기와 80% 범위뿐이다.

80% 범위 = 시도 × 직전 × 흐름 칸의 8% · 92% (30건 미만 칸은 직전 × 흐름) × 시군구 크기 × 경과 크기.
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd

from apt_core import officetel as of
from apt_core.models import interval as iv

SINCE = "2021-01"  # 이 앞의 거래는 다시 받지 않는다 (data/capital/offi_past)
SEGMENTS, MIN_CELL, PULL = ["시도", *of.SEGMENTS], 30, 100


def deals(raw: pd.DataFrame) -> pd.DataFrame:
    """수집이 합친 매매 (값은 모두 글자) → 서울 원본 표처럼 계약일 · 거래금액을 붙인다."""
    return raw.assign(계약일=_day(raw), 거래금액=_number(raw["dealAmount"]))


def _day(d: pd.DataFrame) -> pd.Series:
    return pd.to_datetime(d["dealYear"] + "-" + d["dealMonth"] + "-" + d["dealDay"])


def _number(s: pd.Series) -> pd.Series:
    return pd.to_numeric(s.str.replace(",", "")).astype(float)


def read(merged: Path, tables: Path) -> dict:
    """merged = 수집한 offi_trade · offi_rent, tables = data/capital 중간 표 → officetel.read와 같은 모양 + 시군구 목록(gu)."""
    town = pd.read_parquet(tables / "offi_town.parquet")
    dong = dict(zip(zip(town["sggCd"], town["umdNm"], strict=True), town["법정동코드"], strict=True))
    g = pd.read_parquet(tables / "gu.parquet").query("있음")
    names = dict(zip(g["법정동코드"].str[:5], g["이름"], strict=True))
    price = pd.read_parquet(tables / "offi_price.parquet")
    levels = of.price_levels(price)

    raw = pd.read_parquet(merged / "offi_trade.parquet")
    if unknown := set(raw["sggCd"]) - set(names):
        raise ValueError(f"시군구 이름을 모르는 코드 {sorted(unknown)[:5]} — data/capital/gu.parquet 갱신 필요")
    trades = of._trades(deals(raw[raw["cdealType"].fillna("") != "O"].reset_index(drop=True)), dong, names)
    geo = pd.read_parquet(tables / "offi_coords.parquet")
    trades[["위도", "경도"]] = trades[of.KEYS].fillna("").merge(geo, on=of.KEYS, how="left", validate="many_to_one")[["위도", "경도"]].to_numpy(float)
    trades["기준시가㎡당"] = of.base_price(trades, levels, trades["계약일"])

    r = pd.read_parquet(merged / "offi_rent.parquet", columns=[*of.KEYS, "excluUseAr", "deposit", "monthlyRent", "dealYear", "dealMonth", "dealDay"])
    rents = pd.DataFrame({"계약일": _day(r), "deposit": _number(r["deposit"]), "monthlyRent": _number(r["monthlyRent"]), "건물": of.building_id(r)})
    rents["면적"] = r["excluUseAr"].astype(float)
    rents["면적키"] = rents["면적"].round()
    last = price[price["연도"].eq(price["연도"].max())].reset_index(drop=True)
    past = pd.read_parquet(tables / "offi_past.parquet")
    return {"trades": trades, "past": past, "rents": rents, "levels": levels, "price": last, "gu": sorted(trades["구"].unique())}


def size(rows: pd.DataFrame, oof: pd.DataFrame, month: pd.Period) -> np.ndarray:
    """범위에 곱할 크기. rows = 구 · 직전경과일 · 화면. 지난 12달(m-13 ~ m-2) 잔차로 세고 100건만큼 1로 당긴다.
    시군구 = 비교해 줄 집이 그 시도 평균보다 얼마나 더 틀렸나, 경과 = 1년 안 거래가 없는 집이 마지막 거래가 오래될수록 얼마나 더 틀렸나."""
    w = oof[oof["월"].between(month - 13, month - 2) & oof["화면"]]
    miss, same = w["r"].abs(), w["직전경과일"].le(of.YEAR)
    pulled = lambda ratio, by: (g := ratio.groupby(by).agg(["sum", "size"]))["sum"].add(PULL) / (g["size"] + PULL)  # noqa: E731
    near = miss[same]
    gu = pulled(near / near.groupby(w.loc[same, "구"].str[:2]).transform("mean"), w.loc[same, "구"])
    rest = w[~same & ~w["통째"]]
    age = pulled(rest["r"].abs() / rest["r"].abs().mean(), _age(rest["직전경과일"]))
    old = rows["화면"] & ~rows["직전경과일"].le(of.YEAR)
    return rows["구"].map(gu).fillna(1.0).to_numpy(float) * _age(rows["직전경과일"]).map(age).where(old).fillna(1.0).to_numpy(float)


def _age(days: pd.Series) -> pd.Series:
    """마지막 거래의 경과: 1 ~ 2년 · 2 ~ 3년 · 3년 넘음 · 직거래(또는 최근 30일 거래)뿐."""
    year = np.select([days <= 730, days <= 1095, days > 1095], ["1 ~ 2년", "2 ~ 3년", "3년 넘음"], "직거래뿐")
    return pd.Series(year, index=days.index)


def scaled_band(rows: pd.DataFrame, feat: pd.DataFrame, seg: pd.DataFrame, oof: pd.DataFrame, month: pd.Period) -> pd.DataFrame:
    """rows마다 log(실제 ÷ 예측)의 아래 · 위 끝. 잔차를 그달의 크기로 나눈 뒤 분위수를 내고, 물어본 집의 크기를 곱한다."""
    w = oof[oof["월"].between(month - (of.WINDOW + 1), month - 2)]
    parts = [one.assign(r=one["r"] / size(one, oof, m)) for m, one in w.groupby("월")]
    w = pd.concat(parts).assign(시도=lambda d: d["구"].str[:2])
    band = iv.attach_filled(seg.assign(시도=rows["구"].str[:2]), w, SEGMENTS, of.SEGMENTS, of.ALPHA, MIN_CELL)
    mine = size(pd.DataFrame({"구": rows["구"], "직전경과일": feat["직전경과일"], "화면": True}, index=rows.index), oof, month)
    return band.mul(mine, axis=0)
