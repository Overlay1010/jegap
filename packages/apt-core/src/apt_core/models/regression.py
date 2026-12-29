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

CHUNK = 20_000  # 한 번에 숫자 표로 바꾸는 줄 수. 통째로 바꾸면 입력 표의 2배가 더 들어 수도권 98만 줄이 서버 한도를 넘었다 (2026-12-29)
# seed 42에서 LightGBM이 정하는 구간표 표본 seed (저장 모델의 [data_random_seed]). 나눠 넘길 때는 seed가 표본 뽑기에 전달되지 않아
# 직접 준다 — 빠지면 다른 줄로 구간을 나눠 저장 모델과 달라진다 (T5가 잡는다)
DATA_SEED = 175


class _Rows(lgb.Sequence):
    """입력 표를 CHUNK 줄씩 숫자로 바꿔 넘긴다. 범주 코드는 표 전체의 범주로 매긴다."""

    batch_size = CHUNK

    def __init__(self, rows: pd.DataFrame, config: dict):
        self.rows, self.config, self._at = rows, config, None
        self.cats = {c: rows[c].astype("category").cat.categories for c in config["features"] if c in set(config["categorical"])}

    def __len__(self) -> int:
        return len(self.rows)

    def _block(self, s: slice) -> np.ndarray:
        X = to_matrix(self.rows.iloc[s], self.config)
        for c, cats in self.cats.items():
            codes = X[c].cat.set_categories(cats).cat.codes
            X[c] = codes.where(codes >= 0)  # 없음 = NaN
        return X.to_numpy(float)

    def __getitem__(self, i):
        if isinstance(i, slice):
            return self._block(i)
        k = i // CHUNK  # 표본은 앞에서부터 한 줄씩 온다 → 덩어리 하나를 들고 있는다
        if self._at != k:
            self._at, self._buf = k, self._block(slice(k * CHUNK, (k + 1) * CHUNK))
        return self._buf[i % CHUNK]


def train(rows: pd.DataFrame, config: dict, n_jobs: int | None = None) -> lgb.Booster:
    """11 최종 학습 셀과 같은 모델 (T5: 트리 텍스트 완전 일치): 정답 log(거래금액), 설정 params (반복 횟수 고정, 조기 종료 없음).
    rows를 고르는 일(매달 m-2월까지 확정 거래)은 호출하는 쪽이 한다. n_jobs는 재현성 확인용 — 바꾸면 트리 텍스트가 달라진다 (설계 1-5)"""
    params = {**config["params"], "objective": "regression", "data_random_seed": DATA_SEED}
    trees = params.pop("n_estimators")
    if n_jobs is not None:
        params["n_jobs"] = n_jobs
    x = _Rows(rows, config)
    y = np.log(rows["거래금액"].to_numpy(float))
    cat = [config["features"].index(c) for c in x.cats]
    data = lgb.Dataset(x, y, feature_name=list(config["features"]), categorical_feature=cat, params=params).construct()
    data.pandas_categorical = [list(c) for c in x.cats.values()]  # 모델에 남아 예측 때 범주 코드를 맞춘다 (T4)
    return lgb.train(params, data, trees)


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
    parts = (rows.iloc[i : i + CHUNK] for i in range(0, max(len(rows), 1), CHUNK))
    return np.concatenate([booster.predict(to_matrix(q, config), num_threads=num_threads) for q in parts])


def predict_price(booster: lgb.Booster, rows: pd.DataFrame, config: dict, num_threads: int = 0) -> np.ndarray:
    """적정가 (만원)."""
    return np.exp(predict_log(booster, rows, config, num_threads))
