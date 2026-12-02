"""11 회귀 학습 · 추론 (LightGBM, 정답 log(거래금액)).

- 입력 열 순서 = model_config.json "features", 범주형 = "categorical"
- 범주 코드는 모델에 저장된 pandas_categorical로 맞춰진다 → 1행 질의와 전체 배치의 예측이 같다 (T4)
"""

from __future__ import annotations

import gzip
import json
from pathlib import Path

import lightgbm as lgb
import numpy as np
import pandas as pd


def train(rows: pd.DataFrame, config: dict, n_jobs: int | None = None) -> lgb.Booster:
    """11 최종 학습 셀 그대로: 입력 열 · 범주형은 to_matrix, 정답 log(거래금액), 설정 params (반복 횟수 고정, 조기 종료 없음).
    rows를 고르는 일(매달 m-2월까지 확정 거래)은 호출하는 쪽이 한다. n_jobs는 재현성 확인용 — 바꾸면 트리 텍스트가 달라진다 (설계 1-5)"""
    from lightgbm import LGBMRegressor

    params = config["params"] if n_jobs is None else {**config["params"], "n_jobs": n_jobs}
    y = np.log(rows["거래금액"].to_numpy(float))
    return LGBMRegressor(**params).fit(to_matrix(rows, config), y).booster_


def model_text(booster: lgb.Booster) -> str:
    """저장 파일과 같은 형식 (11은 booster_.model_to_string()을 gzip으로 저장)."""
    return booster.model_to_string()


def load_config(path: str | Path) -> dict:
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def load_model(path: str | Path) -> lgb.Booster:
    path = Path(path)
    if path.suffix == ".gz":
        with gzip.open(path, "rt", encoding="utf-8") as f:
            return lgb.Booster(model_str=f.read())
    return lgb.Booster(model_file=str(path))


def to_matrix(rows: pd.DataFrame, config: dict) -> pd.DataFrame:
    features, cat = config["features"], set(config["categorical"])
    missing = [c for c in features if c not in rows.columns]
    if missing:
        raise KeyError(f"모델 입력 열 없음: {missing[:10]}{' …' if len(missing) > 10 else ''}")
    X = rows[features].copy()
    for c in features:
        X[c] = X[c].astype("category") if c in cat else pd.to_numeric(X[c], errors="coerce")
    return X


def predict_log(booster: lgb.Booster, rows: pd.DataFrame, config: dict, num_threads: int = 0) -> np.ndarray:
    return booster.predict(to_matrix(rows, config), num_threads=num_threads)


def predict_price(booster: lgb.Booster, rows: pd.DataFrame, config: dict, num_threads: int = 0) -> np.ndarray:
    """적정가 (만원)."""
    return np.exp(predict_log(booster, rows, config, num_threads))
