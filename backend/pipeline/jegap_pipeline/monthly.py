"""② `monthly` 계산 (설계 2-5): OOF 추가 → 재학습 → 최근 두 달 잔차 → 일괄 예측(보정 B · 범위표) → 서빙 표. 지금은 개발 PC에서 손으로 (5-10 2-1).

    uv run python -m jegap_pipeline.collect --day 2026-12-04     # 먼저 수집
    uv run python -m jegap_pipeline.monthly --day 2026-12-04

- 입력 = 수집 폴더 work/collect/<day> (apt_core.sources.read가 그대로 읽는다). 모델 · OOF는 work/models (gitignore)
- m월 모델 = m-2월까지 확정 거래로 학습 (2-1). 모델 파일은 버전(YYYY-MM)마다 남겨, 다음 달 OOF 추가에 다시 쓴다 (2-5 '최소 3개월 보관')
- OOF 추가 = 새로 확정된 달 M의 거래를 M월에 서빙했을 모델 · 그날 걸려 있던 판의 입력(merge.serving_date)으로 예측한 잔차 (2-1 '서빙한 입력 기준').
  V2 OOF(2026-06까지)는 계약일 입력 · 매입자 M+2 시점이라 정의가 조금 다르다 → 열 `입력`으로 구분해 둔다
"""

from __future__ import annotations

import argparse
import gzip
import json
import time
from datetime import date

import numpy as np
import pandas as pd
import psycopg
from apt_core import merge, sources
from apt_core import registry as reg
from apt_core.models import interval as iv
from apt_core.models import regression

from jegap_pipeline import areas, complexes, db, facts, gates, predict, serving
from jegap_pipeline.collect import EXT, PROC, ROOT, WORK
from jegap_pipeline.run import MODEL_DIR, MODEL_FILE

MODELS = ROOT / "work" / "models"
SERVED_OOF = MODELS / "oof_served.parquet"
FIRST_SEEN_REPO = date(2026, 8, 27)  # 저장소 원본(2026-06까지)이 처음 커밋된 날 — run.py와 같은 '늦어도 이날엔 봤다'
OOF_ALERT_MAPE = 6.4  # 2-6 감시 기준 (공개는 막지 않음)


def training_rows(src: dict, cols: list[str]) -> pd.DataFrame:
    """이력 전체의 학습 행 (계약일 입력, 11과 같은 정의) + 정답 · 월."""
    h = src["history"]
    X = merge.features(h, src, cols)
    return X.assign(거래금액=h["거래금액"].to_numpy(), 월=pd.to_datetime(h["거래월일자"]).dt.to_period("M").to_numpy())


def model_for(month: pd.Period, rows: pd.DataFrame, cfg: dict):
    """m월에 서빙할 모델. 이미 학습해 둔 버전이 있으면 그것을 쓴다 (그달 실제로 서빙한 모델 = OOF 정의)."""
    path = MODELS / str(month) / MODEL_FILE
    if path.exists():
        return regression.load_model(path)
    train = rows[rows["월"] <= month - 2]
    b = regression.train(train, cfg)
    if b.num_trees() != cfg["params"]["n_estimators"]:  # 2-6 게이트: 트리 2,080개 완료
        raise RuntimeError(f"{month} 모델 트리 {b.num_trees()}개")
    path.parent.mkdir(parents=True, exist_ok=True)
    with gzip.open(path, "wt", encoding="utf-8") as f:
        f.write(regression.model_text(b))
    (path.parent / "train.json").write_text(json.dumps({"confirmed_month": str(month - 2), "train_rows": len(train)}), encoding="utf-8")
    return b


def served_oof(month: pd.Period, src: dict, booster, cfg: dict, cols: list[str]) -> pd.DataFrame:
    """M월 확정 거래 → M월에 서빙했던 모델 · 그 거래일에 걸려 있던 판(금요일 · 1일)의 입력으로 예측한 잔차 r = log(실제 / 예측)."""
    h = src["history"]
    per = pd.to_datetime(h["거래월일자"]).dt.to_period("M")
    sel = h[per.eq(month)]
    day = pd.to_datetime(sel["계약일자"])
    q = sel[["단지일련번호", "전용면적", "층"]].assign(기준일=merge.serving_date(day).to_numpy())
    rows = merge.query_rows(q, merge.complex_table(h))
    rows["거래유형"] = sel["거래유형"].to_numpy()  # 실제 거래유형 (V2 OOF와 같은 정의 — 범위표는 중개거래만 쓴다)
    p = regression.predict_log(booster, merge.features(rows, src, cols), cfg)
    if not np.isfinite(p).all():
        raise RuntimeError(f"{month} OOF 예측에 NaN · 무한대")
    y = np.log(sel["거래금액"].to_numpy(float))
    return pd.DataFrame(
        {
            "transaction_id": sel["transaction_id"].to_numpy(),
            "월": month,
            "p": p,
            "y": y,
            "단지": iv.complex_kind(sel["단지일련번호"], h.loc[per <= month - 2, "단지일련번호"]),
            "거래유형": sel["거래유형"].to_numpy(),
            "r": y - p,
            "가격대": iv.price_band(p, cfg["interval"]["price_band_억"]),
            "ape": np.abs(1 - np.exp(p - y)) * 100,
            "단지일련번호": sel["단지일련번호"].astype(str).to_numpy(),
            "전용면적": sel["전용면적"].to_numpy(),
            "계약일자": day.to_numpy(),
            "입력": "판(금요일 · 1일)",
        }
    )


def recent_oof(month: pd.Period, src: dict, rows: pd.DataFrame, cfg: dict, cols: list[str]) -> list[pd.DataFrame]:
    """아직 확정 전인 m-1 · m월에 이미 신고된 거래의 잔차 (최근 거래 보정 B의 입력). 신고가 더 들어오므로 저장하지 않고 판마다 다시 만든다."""
    per = pd.to_datetime(src["history"]["거래월일자"]).dt.to_period("M")
    return [served_oof(m, src, model_for(m, rows, cfg), cfg, cols) for m in (month - 1, month) if per.eq(m).any()]


def load_served() -> pd.DataFrame | None:
    """저장해 둔 확정 달 OOF. 전용면적이 없던 때(2026-12-19 전) 만든 파일이면 처음부터 다시 만든다."""
    served = pd.read_parquet(SERVED_OOF) if SERVED_OOF.exists() else None
    return served if served is not None and "전용면적" in served else None


def v2_oof() -> pd.DataFrame:
    trades = pd.read_parquet(ROOT / PROC / "v2_trade.parquet", columns=["transaction_id", "단지일련번호", "전용면적", "계약일자"])
    o = pd.read_parquet(MODEL_DIR / "oof_predictions.parquet")
    t = trades.set_index("transaction_id").loc[o["transaction_id"]]
    return o.assign(
        단지일련번호=t["단지일련번호"].astype(str).to_numpy(),
        전용면적=t["전용면적"].to_numpy(),
        계약일자=pd.to_datetime(t["계약일자"]).to_numpy(),
        입력="계약일 (V2)",
    )


def trade_rows(raw: pd.DataFrame, collected: date, repo_raw: pd.DataFrame | None = None) -> pd.DataFrame:
    """trade 표. 처음 본 날짜: 저장소 원본에 있던 행 키는 그 커밋일, 새로 받은 행은 이번 수집일 (2-4 행 키 그대로)."""
    repo_raw = pd.read_parquet(ROOT / PROC / "apt_trade_raw.parquet") if repo_raw is None else repo_raw
    old = set(serving.trade_rows(repo_raw, FIRST_SEEN_REPO)["trade_key"])
    t = serving.trade_rows(raw, collected)
    return t.assign(first_seen=np.where(t["trade_key"].isin(old), FIRST_SEEN_REPO, collected))


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--day", required=True, help="판 기준일 = 수집 폴더 이름")
    ap.add_argument("--no-publish", action="store_true", help="서빙 표에 쓰지 않고 결과만 work/models/<월>/에 저장")
    ap.add_argument("--force", action="store_true", help="공개 전 검사(gates)를 건너뛴다 — 걸린 값을 사람이 확인한 뒤에만")
    a = ap.parse_args()
    day = pd.Timestamp(a.day)
    month = day.to_period("M")
    snap = WORK / day.strftime("%Y-%m-%d")
    collected = date.fromisoformat(json.loads((snap / "manifest.json").read_text(encoding="utf-8"))["steps"]["trade"]["finished"][:10])
    step = time.time()

    def log(msg):
        nonlocal step
        print(f"[{time.time() - step:6.1f}s] {msg}", flush=True)
        step = time.time()

    cfg = regression.load_config(MODEL_DIR / "model_config.json")
    cols = reg.model_columns(reg.load(ROOT / PROC / "v2_feature_registry.csv"))
    required = json.load(open(MODEL_DIR / "required_non_null.json", encoding="utf-8"))["columns"]
    src = sources.build(sources.read(snap, official_raw=False), pd.period_range("2021-07", month, freq="M"))
    rows = training_rows(src, cols)
    log(f"입력 표 · 학습 행 {len(rows):,}")

    # 1) OOF 추가: V2 OOF 끝 다음 달 ~ m-2월 중 아직 없는 달
    v2 = v2_oof()
    served = load_served()
    have = set(v2["월"].astype(str)) | (set(served["월"].astype(str)) if served is not None else set())
    for m in pd.period_range(v2["월"].max() + 1, month - 2, freq="M"):
        if str(m) in have:
            continue
        o = served_oof(m, src, model_for(m, rows, cfg), cfg, cols)
        served = o if served is None else pd.concat([served, o], ignore_index=True)
        MODELS.mkdir(parents=True, exist_ok=True)
        served.to_parquet(SERVED_OOF, index=False)
        broker = o["거래유형"].eq("중개거래")
        mape = o.loc[broker, "ape"].mean()
        log(f"OOF {m}: {len(o):,}건 · 중개 MAPE {mape:.2f}%" + (f" ⚠ 감시 기준 {OOF_ALERT_MAPE}% 초과" if mape > OOF_ALERT_MAPE else ""))
    confirmed = [v2[v2["월"] < served["월"].min()], served] if served is not None else [v2]

    # 2) 재학습 · 3) 최근 거래 보정 + 범위표 + 일괄 예측 (predict가 oof로 만든다)
    booster = model_for(month, rows, cfg)
    log(f"{month} 모델 (학습 ~{month - 2})")
    fresh = recent_oof(month, src, rows, cfg, cols)
    oof = predict.oof_reference(pd.concat([*confirmed, *fresh], ignore_index=True))
    log(f"최근 거래 잔차 {sum(map(len, fresh)):,}건 (확정 전 {month - 1} ~ {month})")
    fair = predict.predict(day, src, booster, cfg, cols, required, oof)
    if not np.isfinite(fair["pred_log"]).all():
        raise RuntimeError("일괄 예측에 NaN · 무한대")
    out = MODELS / str(month)
    fair.to_parquet(out / f"fair_price_{day:%Y-%m-%d}.parquet", index=False)
    log(f"일괄 예측 {len(fair):,}행 (참고용 {int((~fair['judgeable']).sum()):,})")
    if a.no_publish:
        return

    raw = pd.read_parquet(snap / PROC / "apt_trade_raw.parquet")
    kapt = facts.read_kapt(snap)
    cx, sim = complexes.build(src, raw, kapt, latest=month.to_timestamp())
    log(f"단지 {len(cx):,} · 유사 {len(sim):,}")
    weekly = [
        pd.read_csv(snap / EXT / "rone_weekly" / f, dtype={"주": str})
        for f in ("apt_sale_index_weekly_gu.csv", "apt_jeonse_index_weekly_gu.csv", "apt_supply_demand_weekly_seoul.csv")
    ]
    trades = trade_rows(raw, collected)
    train = json.loads((out / "train.json").read_text(encoding="utf-8"))
    version = {
        "version": str(month),
        "confirmed_month": train["confirmed_month"],
        "train_rows": train["train_rows"],
        "model_file": f"work/models/{month}/{MODEL_FILE}",
        "note": f"수집 {collected} · 재학습 (매입자 4열 M+3, 2026-12-04) · OOF {served['월'].min()}~ 판 입력",
    }
    with psycopg.connect(db.conninfo()) as conn:
        if not a.force:
            gates.check(conn, trades, fair)
            log("공개 전 검사 통과")
        counts = serving.publish(
            conn,
            version,
            day.date(),
            cx,
            sim,
            fair,
            trades,
            serving.flow_rows(*weekly),
            pd.concat([serving.event_rows(pd.read_csv(snap / EXT / "housing_policy_events_v2.csv", encoding="utf-8-sig")), serving.zone_event_rows()]),
            areas.school_rows(src["schools"]),
            facts.supply_rows(src["history"], kapt, snap),
        )
    log(f"서빙 표 쓰기 {counts}")


if __name__ == "__main__":
    main()
