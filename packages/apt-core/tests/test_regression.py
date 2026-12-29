"""T4 추론: apt-core 예측 ↔ 노트북 방식 예측(저장 모델에 범주형만 바꿔 넣기), 1행 질의 ↔ 배치."""

import gzip
import os
import platform
import tracemalloc

import numpy as np
import pytest
from apt_core.models import regression
from conftest import MODEL_DIR


@pytest.fixture(scope="module")
def booster():
    return regression.load_model(MODEL_DIR / "lgbm_regression_v2.txt.gz")


@pytest.fixture(scope="module")
def sample(v2_trade):
    return v2_trade[v2_trade["데이터구분"].eq("test")].sample(2_000, random_state=0)


def test_matches_notebook_way(booster, sample, model_config):
    # 11 노트북 방식: v2_trade[FEATURES]에서 object 열만 category로 바꿔 predict
    X = sample[model_config["features"]].copy()
    for c in model_config["categorical"]:
        X[c] = X[c].astype("category")
    expected = booster.predict(X)
    got = regression.predict_log(booster, sample, model_config)
    assert np.array_equal(got, expected)


def test_prediction_does_not_depend_on_chunks(booster, sample, model_config, monkeypatch):
    # 직거래만 든 덩어리 · 마지막 자투리 덩어리가 생기게 정렬하고 700줄씩 자른다
    rows = sample.sort_values("거래유형", kind="stable")
    whole = regression.predict_log(booster, rows, model_config)
    monkeypatch.setattr(regression, "CHUNK", 700)
    assert np.array_equal(regression.predict_log(booster, rows, model_config), whole)


def test_single_row_equals_batch(booster, sample, model_config):
    batch = regression.predict_log(booster, sample, model_config)
    for i in range(0, len(sample), 100):
        one = regression.predict_log(booster, sample.iloc[[i]], model_config)
        assert one[0] == batch[i], (i, one[0], batch[i])


def test_missing_feature_raises(booster, sample, model_config):
    with pytest.raises(KeyError):
        regression.predict_log(booster, sample.drop(columns=["층"]), model_config)


# ---------------- T5 재학습 재현 (설계 1-5, 기준 결과 전 고정 2026-11-18) ----------------


@pytest.fixture(scope="module")
def retrained(v2_trade, model_config):
    # 11 최종 모델 = 학습 기간 전체(v2_trade 234,302행 — T2로 원본 → merge 출력과 완전 일치 확인된 표), 저장 설정 n_jobs=8
    return regression.train(v2_trade, model_config)


def test_t5_retrain_reproduces_saved_model(retrained, booster, v2_trade, model_config):
    # 기준 1 (x64): 같은 설정이면 트리 텍스트 완전 일치. 기준 3 (arm64): LightGBM 문서상 시스템이 다르면 같은 결과를 보장하지 않으므로
    # 저장 모델과 전체 행 예측 최대 |Δlog| ≤ 1e-9 (기준 2와 같음). 넘으면 기준을 늘리지 않고 차이를 기록 (설계 1-5)
    # force_row_wise: LightGBM은 열/행 병렬 방식을 시간을 재서 자동으로 고른다 → 다른 테스트가 메모리 · CPU를 쓴 뒤에는 다른 방식을 골라
    # 트리가 달라졌다 (2026-12-01 전체 테스트에서 실패). 저장 모델은 행 방식으로 학습됐다(행 고정 = 트리 완전 일치, 열 고정 = 다름) → 설정에 고정.
    # 그래서 텍스트 비교는 그 파라미터 한 줄만 빼고 한다
    if platform.system() == "Windows" and platform.machine().lower() in ("x86_64", "amd64"):
        with gzip.open(MODEL_DIR / "lgbm_regression_v2.txt.gz", "rt", encoding="utf-8") as f:
            saved = f.read()
        text = regression.model_text(retrained)
        strip = lambda s: [ln for ln in s.splitlines() if not ln.startswith("[force_row_wise:")]  # noqa: E731
        assert "[force_row_wise: 1]" in text and "[force_row_wise: 0]" in saved
        assert strip(text) == strip(saved)
    else:
        d = np.abs(regression.predict_log(retrained, v2_trade, model_config) - regression.predict_log(booster, v2_trade, model_config))
        print(f"T5 {platform.machine()}: 저장 모델과 예측 최대 |Δlog| = {d.max():.3e}")
        assert d.max() <= 1e-9, d.max()


@pytest.mark.skipif(not os.environ.get("APT_CORE_SLOW"), reason="APT_CORE_SLOW=1일 때만 (재학습 한 번 더, 약 2분)")
def test_t5_other_thread_count_within_tolerance(retrained, v2_trade, model_config):
    # 기준 2: 스레드 수만 다르면 트리 텍스트는 달라도 전체 행 예측 최대 |Δlog| ≤ 1e-9 (10억 원 집에서 약 1원).
    # 시험의 시험: 트리 텍스트가 실제로 달라야 위 완전 일치 검사가 '같은 설정'을 구분한다는 뜻
    other = regression.train(v2_trade, model_config, n_jobs=2)
    assert regression.model_text(other) != regression.model_text(retrained)
    d = np.abs(regression.predict_log(other, v2_trade, model_config) - regression.predict_log(retrained, v2_trade, model_config))
    assert d.max() <= 1e-9, d.max()


def test_t5_changed_setting_is_caught(v2_trade, model_config):
    # 시험의 시험: 설정 하나(반복 1회 줄임)만 바꿔도 완전 일치 검사가 실패해야 한다. 빠르게 보려고 반복 수를 줄인 두 모델로 확인
    small = {**model_config, "params": {**model_config["params"], "n_estimators": 20}}
    a = regression.model_text(regression.train(v2_trade, small))
    b = regression.model_text(regression.train(v2_trade, {**small, "params": {**small["params"], "n_estimators": 19}}))
    assert a == regression.model_text(regression.train(v2_trade, small)) and a != b


# ---------------- 메모리 (2026-12-29): 수도권 98만 줄이 갱신 Job 한도 4.5GiB에 들어가야 한다 ----------------


def _peak_ratio(rows, work) -> float:
    """work가 새로 잡은 메모리의 최대값 ÷ 입력 표 크기."""
    tracemalloc.start()
    try:
        work()
        return tracemalloc.get_traced_memory()[1] / rows.memory_usage().sum()
    finally:
        tracemalloc.stop()


def test_train_and_predict_do_not_copy_the_whole_table(v2_trade, model_config):
    rows = v2_trade[[*model_config["features"], "거래금액"]]
    # 구간표 표본(20만 줄)은 표가 커져도 늘지 않는 몫이라 줄여 두고, 표 크기를 따라 느는 몫만 본다
    small = {**model_config, "params": {**model_config["params"], "n_estimators": 1, "bin_construct_sample_cnt": 20_000}}
    models = []
    assert _peak_ratio(rows, lambda: models.append(regression.train(rows, small, n_jobs=2))) < 0.6
    assert _peak_ratio(rows, lambda: regression.predict_log(models[0], rows, small, num_threads=2)) < 0.6
