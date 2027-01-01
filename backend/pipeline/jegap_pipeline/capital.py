"""경기 · 인천 아파트 판 만들기 (설계 v4-design 5-10): 학습 행 → 그달 모델 → 달별 예측 잔차 → 일괄 예측 · 80% 범위 → 서빙 표. 서울의 monthly와 같은 자리.

    uv run python -m jegap_pipeline.collect --day 2026-12-25                    # 먼저 수집 (금리 · 심리 · 서울 거래를 함께 쓴다)
    uv run python -m jegap_pipeline.collect --day 2026-12-25 --kind capital
    uv run python -m jegap_pipeline.capital --day 2026-12-25

- 모델 = 서울 + 경기 + 인천 거래로 배운 하나 (노트북 capital_apartment/07). 서울 판은 서울 모델 그대로다
- 한 번에 다 들면 서버 한도(4.5GiB)를 넘는다 → 서울 학습 행 · 경기 · 인천 학습 행 · 학습 · 예측을 따로 띄워 차례로 한다
- 잔차(OOF) = 그 거래를 그달에 서비스했을 모델 · 그날 걸려 있던 판의 입력으로 예측한 차이. 저장소의 표(SEED_OOF) 뒤로 확정된 달만 새로 만든다
- 80% 범위 = 서울 방식 + 가격대 1.5 · 3 · 6 · 9 · 15억 + 거래 30건 미만 칸은 넓은 칸으로 + 유독 갈리는 단지는 넓게 (노트북 capital_apartment/09 · 10)
"""

from __future__ import annotations

import argparse
import gzip
import hashlib
import json
import time
from datetime import date
from pathlib import Path

import numpy as np
import pandas as pd
import psycopg
import pyarrow.dataset as ds
from apt_core import capital as core
from apt_core import guards, merge, similar, sources, tags
from apt_core import region_flow as rf
from apt_core.features import last_trade
from apt_core.models import grade as gr
from apt_core.models import interval as iv
from apt_core.models import regression

from jegap_pipeline import db, gates, monthly, predict, refresh, schools, serving
from jegap_pipeline.collect import ROOT, WORK, capital_weekly
from jegap_pipeline.run import MODEL_DIR, MODEL_FILE

KIND = "capital"
MODELS = ROOT / "work" / "models_capital"
SEED_OOF, SERVED_OOF = ROOT / "models" / "regression" / "capital" / "oof.parquet", MODELS / "oof_served.parquet"
FIRST_OOF = pd.Period("2025-07", "M")  # 잔차를 만들기 시작하는 달 (범위의 단지 흐름이 13개월 전까지 본다)
EDGES = [1.5, 3, 6, 9, 15]  # 억. 사용자 결정 2026-12-28
TREES = {"num_leaves": 288, "min_child_samples": 100}  # 서울 모델(72 · 24)보다 잘게 나눈다 (노트북 capital_apartment/14)
WIDE_SEGMENTS, MIN_CELL = ["단지", "흐름"], 30
SPREAD, SPREAD_MONTHS = {"min_rows": 20, "ratio": 1.5, "pull": 20}, 12
FLOW_TABLES = [core.WEEKLY, "T247713133046872", "T248163133074619", "T245423133086632"]  # 부동산원 주간 매매 · 전세 지수, 매매 · 전세 수급
SIMILAR = [c for cols in similar.AXES.values() for c in cols if c != "기준연식"]  # 비슷한 단지를 찾는 입력 (연식은 준공연도로)
MUTABLE = ["cdealType", "cdealDay", "rgstDate"]  # 나중에 바뀌는 칸은 거래 줄 번호에서 뺀다


def config() -> dict:
    cfg = regression.load_config(MODEL_DIR / "model_config.json")
    return cfg | {"params": cfg["params"] | TREES, "interval": cfg["interval"] | {"price_band_억": EDGES}}


def months_to(month: pd.Period) -> pd.PeriodIndex:
    return pd.period_range("2021-07", month, freq="M")


def source(snap: Path, month: pd.Period) -> dict:
    return core.build(core.read(snap / capital_weekly.RAW, snap), months_to(month))


# ---------------- 학습 ----------------
def rows_path(snap: Path, who: str) -> Path:
    return snap / "train" / f"{who}.parquet"


def write_rows(snap: Path, who: str, month: pd.Period, cols: list[str]) -> None:
    """학습 행(입력 float32 + 거래금액 + 월)을 파일로. who = seoul | capital."""
    if who == "seoul":
        x = monthly.training_rows(sources.build(sources.read(snap, official_raw=False), months_to(month)), cols)
        price, when = x.pop("거래금액"), x.pop("월")
        x = x.astype({c: np.float32 for c in cols if c not in core.CATEGORICAL})
    else:
        src = source(snap, month)
        h = src["history"].loc[lambda d: d["계약일자"].ge(core.TRADES_FROM)]
        x, price, when = core.features(h, src, cols), h["거래금액"], h["계약일자"].dt.to_period("M")
    x["거래금액"], x["월"] = price.to_numpy(float), (when.dt.year * 100 + when.dt.month).to_numpy(np.int32)
    path = rows_path(snap, who)
    path.parent.mkdir(exist_ok=True)
    x.to_parquet(path.with_suffix(".part"), index=False)
    path.with_suffix(".part").replace(path)
    print(f"  학습 행 {who} {len(x):,}", flush=True)


def train(snap: Path, month: pd.Period, cfg: dict) -> None:
    """m월 모델 = m-2월까지의 서울 + 경기 + 인천 거래로."""
    last = month - 2
    number = lambda m: m.year * 100 + m.month  # noqa: E731
    until = ds.field("월") <= number(last)
    recent = until & (ds.field("월") > number(last - 12))  # 최근 12개월에 한 번도 비지 않은 입력은 예측할 때도 비면 안 된다
    mine = ds.dataset(rows_path(snap, "capital")).to_table(filter=recent).to_pandas()
    required = guards.required_columns(mine, [c for c in cfg["features"] if c not in core.CATEGORICAL], month_col="월")
    del mine
    x = ds.dataset([rows_path(snap, w) for w in ("seoul", "capital")]).to_table(filter=until).to_pandas(split_blocks=True, self_destruct=True)
    b = regression.train(x, cfg)
    if b.num_trees() != cfg["params"]["n_estimators"]:
        raise RuntimeError(f"{month} 모델 나무 {b.num_trees()}개")
    out = MODELS / str(month)
    out.mkdir(parents=True, exist_ok=True)
    info = {"confirmed_month": str(last), "train_rows": len(x), "required": required}
    (out / "train.json").write_text(json.dumps(info, ensure_ascii=False), encoding="utf-8")
    with gzip.open(out / "model.part", "wt", encoding="utf-8") as f:
        f.write(regression.model_text(b))
    (out / "model.part").replace(out / MODEL_FILE)  # 다 쓴 뒤에만 이름을 바꾼다
    print(f"  {month} 모델: 거래 {len(x):,}건으로 학습", flush=True)


# ---------------- 잔차 ----------------
def load_oof() -> pd.DataFrame | None:
    path = SERVED_OOF if SERVED_OOF.exists() else SEED_OOF
    if not path.exists():
        return None
    o = pd.read_parquet(path)
    return o.assign(월=pd.PeriodIndex(o["월"].astype(str), freq="M"))


def missing_oof(have: pd.DataFrame | None, month: pd.Period) -> list[pd.Period]:
    """확정됐는데(m-2월까지) 잔차가 없는 달."""
    done = set() if have is None else set(have["월"])
    return [m for m in pd.period_range(FIRST_OOF, month - 2, freq="M") if m not in done]


def month_oof(m: pd.Period, src: dict, booster, cfg: dict) -> pd.DataFrame:
    h = src["history"]
    per = h["계약일자"].dt.to_period("M")
    sel = h[per.eq(m)].reset_index(drop=True)
    rows = core.query_rows(sel[["단지일련번호", "전용면적", "층"]].assign(기준일=merge.serving_date(sel["계약일자"]).to_numpy()), h)
    rows["거래유형"] = sel["거래유형"].to_numpy()
    p, y = regression.predict_log(booster, core.features(rows, src, cfg["features"]), cfg), np.log(sel["거래금액"].to_numpy(float))
    if not np.isfinite(p).all():
        raise RuntimeError(f"{m} 잔차 예측에 NaN · 무한대")
    trained = h.loc[h["계약일자"].ge(core.TRADES_FROM) & per.le(m - 2), "단지일련번호"]
    keep = sel[["단지일련번호", "전용면적", "계약일자", "거래유형", "시도"]]
    return keep.assign(월=m, p=p, y=y, r=y - p, 단지=iv.complex_kind(sel["단지일련번호"], trained))


def mape(o: pd.DataFrame) -> dict:
    o = o[o["거래유형"].eq("중개거래")]
    return (100 * np.expm1(-o["r"]).abs()).groupby(o["시도"]).mean().round(2).to_dict()


# ---------------- 일괄 예측 ----------------
def bands(day: pd.Timestamp, seg: pd.DataFrame, ids: pd.Series, corrected: pd.DataFrame, cfg: dict) -> pd.DataFrame:
    """행마다 80% 범위 (log). corrected = 보정 뒤 잔차 (m-13 ~ m-2월 중개거래, 가격대 · 단지 · 흐름)."""
    icfg, m = cfg["interval"], day.to_period("M")
    w = corrected[corrected["월"].between(m - (icfg["window_months"] + 1), m - 2)]
    band = iv.attach_filled(seg, w, icfg["segments"], WIDE_SEGMENTS, icfg["alpha"], MIN_CELL)
    return band.mul(iv.spread(ids, corrected, **SPREAD), axis=0)


def homes(trades: pd.DataFrame, places: pd.DataFrame) -> pd.DataFrame:
    """예상 가격을 만들 (단지, 면적, 층). 좌표를 못 찾은 단지는 뺀다: 지도에 놓을 수 없고 위치 · 학교 입력이 모두 비어 예측할 수 없다."""
    placed = places.dropna(subset=["위도", "경도"])
    has = trades["단지일련번호"].isin(placed["단지일련번호"])
    if n := trades.loc[~has, "단지일련번호"].nunique():
        print(f"  좌표가 없어 뺀 단지 {n}곳", flush=True)
    return predict.grid(trades[has], placed)


def fair_price(day: pd.Timestamp, src: dict, booster, cfg: dict, required: list[str], oof: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame]:
    """(serving.fair_price 행, 단지마다 화면에 쓸 입력 값). oof = predict.oof_reference 출력."""
    h = src["history"].loc[lambda d: d["계약일자"].ge(core.TRADES_FROM)]
    q = homes(h, src["complex"]).assign(기준일=day)
    rows = core.query_rows(q, h)
    x = core.features(rows, src, cfg["features"], required=required)
    p, corrected = predict.apply_recent(day, q, regression.predict_log(booster, x, cfg), oof, cfg, months=SPREAD_MONTHS)
    trained = h.loc[h["계약일자"].dt.to_period("M").le(day.to_period("M") - 2), "단지일련번호"]
    seg = pd.DataFrame(
        {
            "단지": iv.complex_kind(q["단지일련번호"], trained),
            "가격대": iv.price_band(p, EDGES),
            "흐름": iv.flow_band(iv.recent_residual(q, oof[oof["거래유형"].ne("직거래")])["단지_최근잔차"]),
        },
        index=q.index,
    )
    band = bands(day, seg, q["단지일련번호"], corrected, cfg)
    cheap = last_trade.cheap_last(rows, src["last_trade_ref"], src["weekly_index"])
    fair = predict.fair_rows(day, q, p, band, seg, gr.reference_reason(seg["단지"], x["직전거래_경과일"], cheap), x)
    first = ~q["단지일련번호"].duplicated()
    shown = x.loc[first, ["역출입구거리_m", "재건축_단계", *SIMILAR]].astype(float).set_axis(q.loc[first, "단지일련번호"].astype(str))
    return fair, shown


# ---------------- 서빙 표 ----------------
def complex_rows(src: dict, raw: pd.DataFrame, shown: pd.DataFrame, assigned: pd.DataFrame, index_region: dict[str, str]) -> pd.DataFrame:
    """serving.complex 모양. assigned = schools.assigned_capital. 규칙 태그 · 주차는 비운다 (서울 기준 규칙이거나 맞대 보지 않은 자료)."""
    n = src["history"].drop_duplicates("단지일련번호", keep="last").set_index("단지일련번호").loc[shown.index]
    a = src["complex"].set_index("단지일련번호").reindex(shown.index)
    r = raw.drop_duplicates("aptSeq", keep="last").set_index("aptSeq").loc[shown.index]
    road = capital_weekly.road(r.rename(columns={"roadNm": "road", "roadNmBonbun": "no", "roadNmBubun": "sub"}))
    count = lambda s: s.astype(float).round().astype("Int64")  # noqa: E731
    return pd.DataFrame(
        {
            "complex_id": shown.index,
            "name": n["단지명"].to_numpy(),
            "gu": n["시군구명"].to_numpy(),
            "dong": n["법정동"].to_numpy(),
            "address_jibun": (r["umdNm"].str.strip() + " " + r["jibun"].str.strip()).to_numpy(object, na_value=None),
            "address_road": road.to_numpy(object, na_value=None),
            "lat": a["위도"].to_numpy(float),
            "lon": a["경도"].to_numpy(float),
            "households": count(a["세대수"]).array,
            "top_floor": count(a["최고층"]).array,
            "built_year": count(n["건축년도"]).array,
            "tags": "",
            "rebuild_stage": shown["재건축_단계"].map(tags.REBUILD_STAGE_NAMES).fillna("").to_numpy(),
            "main_complex": a["세대수"].ge(tags.MAIN_MIN_HOUSEHOLDS).to_numpy(),
            "station_exit_m": shown["역출입구거리_m"].to_numpy(),
            "dong_code": a["lot"].str[:8].to_numpy(),  # 읍 · 면 · 동까지 (리는 경계가 없다)
            "index_region": n["시군구명"].map(index_region).astype(object).where(lambda s: s.notna(), None).to_numpy(),
        }
    ).merge(assigned.rename(columns={"assigned_m": "assigned_school_m", "zone_date": "school_zone_date"}), on="complex_id", how="left", validate="one_to_one")


def places(src: dict, ids: pd.Index) -> pd.DataFrame:
    """단지 좌표와 지역 (배정 학교를 찾을 때)."""
    a = src["complex"].set_index("단지일련번호").loc[ids]
    area = np.where(ids.str.startswith("28"), "incheon", "gyeonggi")
    return pd.DataFrame({"complex_id": ids, "lat": a["위도"].to_numpy(float), "lon": a["경도"].to_numpy(float), "area": area})


def similar_rows(x: pd.DataFrame, cx: pd.DataFrame, year: int) -> pd.DataFrame:
    """비슷한 단지: 서울과 같은 계산(apt_core.similar)을 경기 · 인천 단지에 맞춰, 같은 시군구 안에서만. x = 단지마다 SIMILAR 입력."""
    c = cx.set_index("complex_id").loc[x.index]
    v = x.assign(기준연식=year - c["built_year"].to_numpy(float), 시군구명=c["gu"].to_numpy())
    s = similar.neighbors(similar.fit_space(v), v).query("범위 == '같은 구'")
    s = s.rename(columns={"단지일련번호": "complex_id", "순위": "rank", "유사단지일련번호": "similar_id", "거리": "distance"})
    return s.assign(scope="same_gu")[["complex_id", "scope", "rank", "similar_id", "distance"]]


def flow_rows(folder: Path, areas: pd.DataFrame) -> pd.DataFrame:
    """최근 4주 집값 (serving.region_flow_weekly 모양 + area). folder = 받은 부동산원 표. 자기 지수가 있는 시군구만, 순위는 시도 안에서."""
    sale, jeonse, buy, rent = (pd.read_parquet(folder / f"{code}.parquet") for code in FLOW_TABLES)
    sd = buy.merge(rent, on=["경로", "주"], how="left", suffixes=("", "_전세")).rename(columns={"값": "매매수급", "값_전세": "전세수급"})
    sd["권역"] = sd["경로"].str.replace(">", " ")
    without, out = core.index_region(sale, areas), []
    for sido, d in areas[~areas["시군구명"].isin(without)].groupby("시도"):
        # 경기>경부1권>안양시>만안구 → 경기 경부1권, 인천>연수구 → 인천
        regions = {g: " ".join(core._paths(sale["경로"].unique(), sido, g)[0].split(">")[: -len(g.split())]) for g in d["시군구명"]}
        top = max(1, round(len(regions) * rf.TOP_N / 25))  # 서울(25개 구 중 8)과 같은 비율
        rows = serving.flow_rows(core.weekly_index(sale, d), core.weekly_index(jeonse, d), sd, regions=regions, top_n=top)
        out.append(rows.assign(area={"경기": "gyeonggi", "인천": "incheon"}[sido]))
    return pd.concat(out, ignore_index=True)


def trade_rows(raw: pd.DataFrame, first_seen: date, chunk: int = 100_000) -> pd.DataFrame:
    """serving.trade 모양 (해제 거래 포함). 줄 번호 = 바뀌지 않는 칸의 해시 + 같은 해시 안 순번. 나눠 계산한다 (글자 칸 32개를 통째로 이으면 무겁다)."""
    stable = sorted(set(raw.columns) - set(MUTABLE))
    text = (raw[stable].iloc[i : i + chunk].fillna("").agg("\x1f".join, axis=1) for i in range(0, len(raw), chunk))
    h = pd.Series([hashlib.sha1(s.encode()).hexdigest()[:20] for part in text for s in part], index=raw.index)
    none = lambda c: raw[c].astype(object).where(raw[c].notna(), None)  # noqa: E731
    return pd.DataFrame(
        {
            "trade_key": "c" + h + "-" + h.groupby(h).cumcount().astype(str),
            "complex_id": raw["aptSeq"].astype(str),
            "area_m2": raw["excluUseAr"].astype(float),
            "floor": raw["floor"].astype(int),
            "building": none("aptDong"),
            "contract_date": pd.to_datetime(raw["dealYear"] + "-" + raw["dealMonth"] + "-" + raw["dealDay"]).dt.date,
            "price": raw["dealAmount"].str.replace(",", "").astype(int),
            "trade_type": none("dealingGbn"),
            "cancelled": raw["cdealType"].eq("O").fillna(False).astype(bool),
            "cancel_date": serving._date(none("cdealDay")),
            "registered_date": serving._date(none("rgstDate")),
            "first_seen": first_seen,
        }
    )


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--day", required=True, help="판 기준일 = 수집 폴더 이름")
    ap.add_argument("--no-publish", action="store_true", help="서빙 표에 쓰지 않고 예상 가격만 모델 폴더에 저장")
    ap.add_argument("--force", action="store_true", help="공개 전 검사(gates)를 건너뛴다 — 걸린 값을 사람이 확인한 뒤에만")
    ap.add_argument("--step", choices=["seoul", "capital", "train"], help="(안에서 따로 띄울 때만) 학습 행 만들기 · 학습")
    ap.add_argument("--month", help="(--step train) 배울 달")
    a = ap.parse_args()
    day = pd.Timestamp(a.day)
    month, snap, cfg = day.to_period("M"), WORK / f"{day:%Y-%m-%d}", config()
    if a.step == "train":
        return train(snap, pd.Period(a.month, "M"), cfg)
    if a.step:
        return write_rows(snap, a.step, month, cfg["features"])
    step = time.time()

    def log(msg):
        nonlocal step
        print(f"[{time.time() - step:6.1f}s] {msg}", flush=True)
        step = time.time()

    # 1) 없는 모델만 배운다: 새로 확정된 달의 잔차 · 최근 두 달의 잔차 · 이번 판
    oof, model = load_oof(), lambda m: MODELS / str(m) / MODEL_FILE
    todo = missing_oof(oof, month)
    if new := [m for m in [*todo, month - 1, month] if not model(m).exists()]:
        for who in ("seoul", "capital"):
            if not rows_path(snap, who).exists():
                refresh.run("jegap_pipeline.capital", "--day", a.day, "--step", who)
        for m in new:
            refresh.run("jegap_pipeline.capital", "--day", a.day, "--step", "train", "--month", str(m))
        log(f"모델 {len(new)}개 학습: {new[0]} ~ {new[-1]}")

    # 2) 잔차
    src = source(snap, month)
    log(f"입력 표, 거래 {len(src['history']):,}건")
    for m in todo:
        o = month_oof(m, src, regression.load_model(model(m)), cfg)
        oof = o if oof is None else pd.concat([oof, o], ignore_index=True)
        MODELS.mkdir(parents=True, exist_ok=True)
        oof.assign(월=oof["월"].astype(str)).to_parquet(SERVED_OOF, index=False)
        log(f"잔차 {m}: {len(o):,}건 · 중개거래 오차 {mape(o)}%")
    last = src["history"]["계약일자"].dt.to_period("M")
    fresh = [month_oof(m, src, regression.load_model(model(m)), cfg) for m in (month - 1, month) if last.eq(m).any()]  # 아직 신고 중인 달
    ref = predict.oof_reference(pd.concat([oof, *fresh], ignore_index=True))
    log(f"최근 거래 잔차 {sum(map(len, fresh)):,}건")

    # 3) 일괄 예측
    info = json.loads((MODELS / str(month) / "train.json").read_text(encoding="utf-8"))
    fair, shown = fair_price(day, src, regression.load_model(model(month)), cfg, info["required"], ref)
    if not np.isfinite(fair[["pred_log", "log_lo", "log_hi"]]).all(axis=None):
        raise RuntimeError("일괄 예측에 NaN · 무한대")
    log(f"단지 {len(shown):,}곳 · 예상 가격 {len(fair):,}행 (참고용 {int((~fair['judgeable']).sum()):,})")
    if a.no_publish:
        fair.to_parquet(MODELS / str(month) / f"fair_price_{day:%Y-%m-%d}.parquet", index=False)
        return

    # 4) 공개
    raw = pd.read_parquet(snap / capital_weekly.RAW / "merged" / "apt_trade.parquet")
    raw = raw[(raw["dealYear"] + raw["dealMonth"].str.zfill(2)).ge(core.TRADES_FROM[:7].replace("-", ""))].reset_index(drop=True)
    table = schools.capital_schools(src["schools"], pd.read_csv(schools.CAPITAL_PATCH))
    cx = complex_rows(src, raw, shown, schools.assigned_capital(places(src, shown.index), table), src["index_region"])
    similar_cx = similar_rows(shown[SIMILAR], cx, day.year)
    flow = flow_rows(snap / capital_weekly.RAW / "rone", src["areas"])
    school = table[["name", "area", "lat", "lon", "year"]].assign(kind="초등학교")
    del src, ref, oof, fresh
    collected = date.fromisoformat(json.loads((snap / "manifest.json").read_text(encoding="utf-8"))["steps"]["capital_trade"]["finished"][:10])
    trades = trade_rows(raw, collected)
    del raw
    version = {
        "version": f"{month}-{KIND}",
        "confirmed_month": info["confirmed_month"],
        "train_rows": info["train_rows"],
        "model_file": f"work/models_capital/{month}/{MODEL_FILE}",
        "note": f"수집 {collected} · 서울 + 경기 + 인천으로 학습",
    }
    with psycopg.connect(db.conninfo()) as conn:
        if not a.force:
            gates.check(conn, trades, fair, KIND)
            log("공개 전 검사 통과")
        supply = pd.DataFrame({"complex_id": pd.Series(dtype=object), "pyeong": pd.Series(dtype=int), "supply_m2": pd.Series(dtype=float)})
        counts = serving.publish(conn, version, day.date(), cx, similar_cx, fair, trades, flow, None, school, supply, kind=KIND)
    log(f"서빙 표 쓰기 {counts}")


if __name__ == "__main__":
    main()
