"""오피스텔 판 만들기 (설계 v4-design 1-6): 입력 → 달별 예측 잔차 → 이번 달 모델 → 일괄 예측 · 80% 범위 → 서빙 표. 아파트의 monthly와 같은 자리.

    uv run python -m jegap_pipeline.collect --day 2026-12-18 --kind officetel     # 먼저 수집
    uv run python -m jegap_pipeline.officetel --day 2026-12-18
    uv run python -m jegap_pipeline.officetel --day 2026-08-07 --repo   # 수집 없이 저장소 자료로 (CI · 로컬 확인)

학습 한 번이 10초쯤이라 지난 모델 · 잔차를 저장하지 않고 판마다 다시 계산한다. 계산은 모두 apt_core.officetel.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import time
from datetime import date

import numpy as np
import pandas as pd
import psycopg
from apt_core import officetel as of
from apt_core.features import location
from apt_core.models.grade import REASON_CHEAP, STALE_DAYS

from jegap_pipeline import db, gates, serving
from jegap_pipeline.collect import EXT, ROOT, WORK
from jegap_pipeline.collect.officetel import DATA
from jegap_pipeline.complexes import DONG_GEOJSON

LOT = ["법정동코드", "번지", "호"]
# 아파트 문구("최근 1년 거래가 없어")를 쓰면 틀린다 — 직거래나 30일 안 거래는 목록에 보인다
REASON = "비교에 쓸 거래가 1년 안에 없어 예상 거래가가 덜 정확해요 (직거래와 최근 30일 거래는 빼고 봐요)"
MUTABLE = ["cdealType", "cdealDay", "계약일", "거래금액"]  # 나중에 바뀌는 칸 · 우리가 더한 칸은 거래 줄 번호에서 뺀다


def grid(trades: pd.DataFrame, price: pd.DataFrame, day: pd.Timestamp) -> pd.DataFrame:
    """5년 안에 거래된 (건물, 전용면적)마다 보여 줄 층: 기준시가에 그 평형이 있는 층 + 거래된 층.
    기준시가에 그 평형이 없으면 1층 ~ 건물의 거래 최고층."""
    t = trades[trades["계약일"] > day - pd.DateOffset(years=5)]
    unit = ["건물", "면적키"]
    pairs = t[["건물", "면적", "면적키", *LOT]].drop_duplicates(["건물", "면적"])
    units = pairs.drop_duplicates(unit)[[*unit, *LOT]]
    listed = units.merge(price[[*LOT, "면적키", "층"]].dropna().drop_duplicates(), on=[*LOT, "면적키"])[[*unit, "층"]]
    rest = units.merge(listed[unit].drop_duplicates(), on=unit, how="left", indicator=True).query("_merge == 'left_only'")[unit]
    rest["층"] = [range(1, int(f) + 1) for f in rest["건물"].map(t.groupby("건물")["층"].max())]
    floors = pd.concat([listed, rest.explode("층"), t[[*unit, "층"]]]).astype({"층": int}).drop_duplicates()
    out = pairs.merge(floors[floors["층"] >= 1], on=unit)
    return out.assign(기준일=day).sort_values(["건물", "면적", "층"], ignore_index=True)


def fair_rows(rows: pd.DataFrame, feat: pd.DataFrame, log_m2: np.ndarray, seg: pd.DataFrame, band: pd.DataFrame, cheap: np.ndarray) -> pd.DataFrame:
    """serving.fair_price 모양. log_m2 = 예측 log(만원/㎡), cheap = 직전 거래가 이상하게 싼가."""
    p = log_m2 + np.log(rows["면적"].to_numpy(float))
    fresh = (feat["직전경과일"] <= STALE_DAYS).to_numpy()
    return pd.DataFrame(
        {
            "base_date": rows["기준일"].dt.date.to_numpy(),
            "complex_id": rows["건물"].to_numpy(),
            "area_m2": rows["면적"].to_numpy(float),
            "floor": rows["층"].to_numpy(int),
            "fair_price": np.rint(np.exp(p)).astype(int),
            "range_low": np.rint(np.exp(p + band["lo"].to_numpy())).astype(int),
            "range_high": np.rint(np.exp(p + band["hi"].to_numpy())).astype(int),
            "log_lo": band["lo"].to_numpy(),
            "log_hi": band["hi"].to_numpy(),
            "pred_log": p,
            "segment_kind": seg["직전"].to_numpy(),
            "segment_band": "",  # 가격대로는 나누지 않는다
            "segment_flow": seg["흐름"].to_numpy(),
            "judgeable": fresh & ~cheap,
            "reference_reason": np.select([~fresh, cheap], [REASON, REASON_CHEAP], ""),
            "last_price": feat["직전가"].to_numpy(),
            "last_days": feat["직전경과일"].to_numpy(),
            "last_floor": feat["직전층"].to_numpy(),
            "index_change": np.nan,  # 오피스텔은 지수로 보정하지 않는다
            "last_price_adjusted": feat["직전가"].to_numpy(),
        }
    )


def building_rows(b: pd.DataFrame, trades: pd.DataFrame) -> pd.DataFrame:
    """serving.complex 모양. b = apt_core.officetel.buildings. 실거래에 없는 칸(도로명 · 주차)과 아파트 전용 칸(학교 · 재건축)은 비운다."""
    n = trades.drop_duplicates("건물", keep="last").set_index("건물").loc[b.index]
    jibun = n["umdNm"] + " " + n["jibun"]
    count = lambda c: b[c].astype("Int64")  # noqa: E731
    out = pd.DataFrame(
        {
            "name": n["offiNm"].where(~n["offiNm"].str.match(r"^\([\d-]+\)$"), jibun),  # '(2-3)'처럼 이름이 지번뿐인 건물
            "gu": b["구"],
            "dong": n["umdNm"],
            "address_jibun": jibun,
            "lat": b["위도"],
            "lon": b["경도"],
            "households": count("호수"),
            "top_floor": count("최고층"),
            "built_year": count("준공"),
            "tags": of.tags(b),
            "rebuild_stage": "",
            "main_complex": False,
            "station_exit_m": b["역거리"],
            "dong_code": b["법정동코드"].str[:8],
        }
    )
    return out.rename_axis("complex_id").reset_index()


def trade_rows(raw: pd.DataFrame, first_seen: date) -> pd.DataFrame:
    """serving.trade 모양 (해제 거래 포함). 줄 번호 = 바뀌지 않는 칸의 해시 + 같은 해시 안 순번."""
    text = raw[sorted(set(raw.columns) - set(MUTABLE))].fillna("").astype(str).agg("\x1f".join, axis=1)
    h = text.map(lambda s: hashlib.sha1(s.encode()).hexdigest()[:20])
    return pd.DataFrame(
        {
            "trade_key": "o" + h + "-" + h.groupby(h).cumcount().astype(str),
            "complex_id": of.building_id(raw),
            "area_m2": raw["excluUseAr"].astype(float),
            "floor": raw["floor"].astype(int),
            "building": None,
            "contract_date": raw["계약일"].dt.date,
            "price": raw["거래금액"].astype(int),
            "trade_type": raw["dealingGbn"].astype(object).where(raw["dealingGbn"].notna(), None),
            "cancelled": raw["cdealType"].eq("O"),
            "cancel_date": serving._date(raw["cdealDay"]),
            "registered_date": None,
            "first_seen": first_seen,
        }
    )


def exits(folder, day: pd.Timestamp) -> pd.DataFrame:
    """그날 열려 있는 역 출입구 (아파트 역 거리와 같은 자료)."""
    st = location.stations(pd.read_excel(folder / "subway_stations.xlsx"))
    e = pd.read_csv(folder / "subway_entrances.csv", dtype={"지하철역ID": str, "출입구번호": str})
    p = location.entry_points(e, st, pd.read_csv(folder / "subway_station_ids_v2.csv", dtype=str)["지하철역ID"])
    return p[p["개통일"].isna() | (p["개통일"] <= day)]


def compute(day: pd.Timestamp, src: dict, stations: pd.DataFrame, scaled_band, log) -> tuple[pd.DataFrame, pd.DataFrame, int]:
    """(건물 표 of.buildings, serving.fair_price 행, 학습 거래 수). scaled_band = 80% 범위를 만드는 함수 (서울 · 경기 인천이 다르다)."""
    month, t = day.to_period("M"), src["trades"]
    feat = of.features(t.assign(기준일=t["계약일"]), src)
    log(f"거래 {len(t):,}건의 입력")
    oof = of.walk_forward(feat, t, pd.period_range(month - of.OOF_MONTHS, month - 1, freq="M"))
    for m in (month - 3, month - 2):
        log(f"{m} 중개거래 오차 {100 * np.expm1(-oof.loc[oof['월'].eq(m), 'r']).abs().mean():.2f}%")
    booster, n = of.train(feat, t, month), int(of.training_rows(t, month).sum())
    log(f"{month} 모델 (학습 ~{month - 2}, {n:,}건)")

    recent = t[(t["계약일"] > day - pd.DateOffset(years=5)) & (t["계약일"] <= day)]
    b = of.buildings(recent, src["price"], day, stations)
    rows = grid(recent, src["price"], day)
    rows = rows[rows["건물"].isin(b.index)].join(b[["구", "위도", "경도", "준공"]], on="건물").reset_index(drop=True)
    x = of.features(rows, src)
    seg = of.segment(rows, x, oof)
    fair = fair_rows(rows, x, of.predict_log(booster, x), seg, scaled_band(rows, x, seg, oof, month), of.cheap_last(rows, t, feat))
    if not np.isfinite(fair[["pred_log", "log_lo", "log_hi"]]).all(axis=None):
        raise RuntimeError("오피스텔 예측에 NaN · 무한대")
    log(f"건물 {len(b):,}곳 · 예상 거래가 {len(fair):,}행 (비교해 줄 수 있는 행 {100 * fair['judgeable'].mean():.1f}%)")
    return b, fair, n


def publish(day: pd.Timestamp, kind: str, complexes, similar, fair, trades, n: int, collected: date, force: bool, log) -> None:
    month = day.to_period("M")
    version = {
        "version": f"{month}-{kind}",
        "confirmed_month": str(month - 2),
        "train_rows": n,
        "model_file": "",
        "note": f"수집 {collected} · 판마다 다시 학습 (apt_core.{kind})",
    }
    with psycopg.connect(db.conninfo()) as conn:
        if not force:
            gates.check(conn, trades, fair, kind)
            log("공개 전 검사 통과")
        empty = pd.DataFrame({"complex_id": pd.Series(dtype=object), "pyeong": pd.Series(dtype=int), "supply_m2": pd.Series(dtype=float)})
        counts = serving.publish(conn, version, day.date(), complexes, similar, fair, trades, None, None, None, empty, kind=kind)
    log(f"서빙 표 쓰기 {counts}")


def timer():
    start = time.time()

    def log(msg):
        nonlocal start
        print(f"[{time.time() - start:6.1f}s] {msg}", flush=True)
        start = time.time()

    return log


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--day", required=True, help="판 기준일 = 수집 폴더 이름")
    ap.add_argument("--no-publish", action="store_true", help="서빙 표에 쓰지 않고 예상 거래가만 수집 폴더에 저장")
    ap.add_argument("--repo", action="store_true", help="수집 폴더 대신 저장소 자료(data/...)로. 처음 본 날짜 = 기준일")
    ap.add_argument("--force", action="store_true", help="공개 전 검사(gates)를 건너뛴다 — 걸린 값을 사람이 확인한 뒤에만")
    a = ap.parse_args()
    day = pd.Timestamp(a.day)
    snap = ROOT if a.repo else WORK / f"{day:%Y-%m-%d}"
    collected = (
        day.date()
        if a.repo
        else date.fromisoformat(json.loads((snap / "manifest.json").read_text(encoding="utf-8"))["steps"]["officetel_trade"]["finished"][:10])
    )
    log = timer()
    src = of.read(snap / DATA, DONG_GEOJSON)
    b, fair, n = compute(day, src, exits(snap / EXT, day), of.scaled_band, log)
    if a.no_publish:
        (out := WORK / f"{day:%Y-%m-%d}").mkdir(parents=True, exist_ok=True)
        fair.to_parquet(out / "officetel_fair_price.parquet", index=False)
        return
    trades = trade_rows(pd.read_parquet(snap / DATA / "processed" / "officetel_trade_raw.parquet"), collected)
    publish(day, "officetel", building_rows(b, src["trades"]), of.neighbors(b), fair, trades, n, collected, a.force, log)


if __name__ == "__main__":
    main()
