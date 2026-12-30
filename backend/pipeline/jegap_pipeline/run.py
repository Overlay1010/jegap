"""로컬 끝단 연결 (설계 5-10 순서 2): 기준일 하나로 일괄 예측 → 서빙 표 채우기.

    python -m jegap_pipeline.run --day 2026-08-07

② 파이프라인은 같은 predict · complexes · serving 함수를 `monthly` · `predict-weekly` 작업에서 부른다 (이 파일은 로컬 실행용 묶음).
원본은 지금 저장소 파일(data/...)이다. 수집 폴더 · 재학습으로 최신 판을 만드는 것은 `monthly.py`.
V2 저장 모델은 매입자 4열을 M+2 시점으로 학습했다 — 2026-12-04부터 입력은 M+3 (demographics). 이 데모 판에서만 생기는 차이 (중요도 합 0.01%).
"""

from __future__ import annotations

import argparse
import json
import subprocess
import time
from datetime import date
from pathlib import Path

import pandas as pd
import psycopg
from apt_core import registry as reg
from apt_core import sources
from apt_core.models import regression

from jegap_pipeline import areas, complexes, db, facts, predict, serving

ROOT = Path(__file__).resolve().parents[3]
PROCESSED, EXTERNAL, MODEL_DIR = ROOT / "data/v2_5year_seoul/processed", ROOT / "data/external", ROOT / "models/regression/v2"
MODEL_FILE = "lgbm_regression_v2.txt.gz"


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--day", required=True, help="기준일 (금요일 또는 1일)")
    day = pd.Timestamp(ap.parse_args().day)
    month = day.to_period("M")
    step = time.time()

    def log(msg):
        nonlocal step
        print(f"[{time.time() - step:6.1f}s] {msg}", flush=True)
        step = time.time()

    cfg = regression.load_config(MODEL_DIR / "model_config.json")
    train_end = pd.Period(cfg["train_period"][1], "M")
    if train_end > month - 2:  # m월 판 = m-2월까지 확정 거래로 학습한 모델 (2-1)
        raise ValueError(f"저장 모델 학습 끝 {train_end} > 기준월 {month} - 2 → 이 기준일에 쓸 수 없는 모델")
    # 공시는 커밋된 중간 표 (호 단위 원본까지 읽으면 최대 메모리 5.3GiB → 3.3GiB, Feature는 같음 — 설계 5-1, 2026-12-02 실측)
    src = sources.build(sources.read(ROOT, official_raw=False), pd.PeriodIndex([month]))
    log("입력 표")
    booster = regression.load_model(MODEL_DIR / MODEL_FILE)
    cols = reg.model_columns(reg.load(PROCESSED / "v2_feature_registry.csv"))
    required = json.load(open(MODEL_DIR / "required_non_null.json", encoding="utf-8"))["columns"]
    trained = pd.read_parquet(PROCESSED / "v2_trade.parquet")  # 저장 모델의 학습 행 (T5: 이 표로 다시 학습하면 같은 트리)
    oof = predict.oof_reference(pd.read_parquet(MODEL_DIR / "oof_predictions.parquet"), trained)
    fair = predict.predict(day, src, booster, cfg, cols, required, oof)
    log(f"일괄 예측 {len(fair):,}행")
    raw = pd.read_parquet(PROCESSED / "apt_trade_raw.parquet")
    kapt = facts.read_kapt(ROOT)
    cx, sim = complexes.build(src, raw, kapt)
    log(f"단지 {len(cx):,} · 유사 {len(sim):,}")
    weekly = [
        pd.read_csv(EXTERNAL / "rone_weekly" / f, dtype={"주": str})
        for f in ("apt_sale_index_weekly_gu.csv", "apt_jeonse_index_weekly_gu.csv", "apt_supply_demand_weekly_seoul.csv")
    ]
    # 로컬 첫 적재의 처음 본 날짜 = 원본 파일이 저장소에 처음 커밋된 날 ('늦어도 이날엔 봤다'). 파일 수정일은 복제할 때마다 바뀌어 쓰지 않는다.
    # 실제 처음 본 날짜는 ② collect-daily부터 쌓인다 (2-4)
    seen = date.fromisoformat(
        subprocess.run(
            ["git", "log", "--diff-filter=A", "--format=%ad", "--date=short", "--", "data/v2_5year_seoul/processed/apt_trade_raw.parquet"],
            cwd=ROOT,
            capture_output=True,
            text=True,
            check=True,
        ).stdout.split()[-1]
    )
    version = {
        "version": str(month),
        "confirmed_month": str(train_end),
        "train_rows": len(trained),
        "model_file": f"models/regression/v2/{MODEL_FILE}",
        "note": "로컬 끝단 연결: V2 저장 모델(재학습 없이), 기준일 1개 고정",
    }
    with psycopg.connect(db.conninfo()) as conn:
        counts = serving.publish(
            conn,
            version,
            day.date(),
            cx,
            sim,
            fair,
            serving.trade_rows(raw, seen),
            serving.flow_rows(*weekly),
            pd.concat([serving.event_rows(pd.read_csv(EXTERNAL / "housing_policy_events_v2.csv", encoding="utf-8-sig")), serving.zone_event_rows()]),
            areas.school_rows(src["schools"]),
            facts.supply_rows(src["history"], kapt, ROOT),
        )
    log(f"서빙 표 쓰기 {counts}")


if __name__ == "__main__":
    main()
