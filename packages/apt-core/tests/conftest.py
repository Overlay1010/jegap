"""일치 테스트 공용: 기준값 = 커밋된 노트북 산출물."""

import os
import platform
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

# 기준값(노트북 산출물)은 Windows x64에서 만들었다. Linux는 수학 함수(sin · exp · log · 거리 계산) 결과의 마지막 비트가 다를 수 있어
# (2026-12-01 첫 CI), Windows는 완전 일치 · 다른 플랫폼은 MAX_ULP 이내 또는 열 최댓값의 SCALE_REL 이내로 본다 — 0 근처 값(가까운 두 수의 차)은
# ULP가 커지므로 열 크기 기준을 함께 쓴다 (전세_4주_% 81.9만 ULP = 2.2e-14). 설계 1-4 완료 기준: 허용 오차로 덮은 곳은 원인과 함께 기록
REFERENCE_PLATFORM = platform.system() == "Windows"
MAX_ULP = 1e6
SCALE_REL = 1e-12


def float_eq(a, b, name: str = "") -> np.ndarray:
    """원소별 같음 (결측끼리 같음). 다른 플랫폼에서 차이가 있으면 최대 ULP를 출력한다 (CI 로그에 남김)."""
    a, b = np.asarray(a, float), np.asarray(b, float)
    same = (np.isnan(a) & np.isnan(b)) | (a == b)
    if REFERENCE_PLATFORM or same.all():
        return same
    with np.errstate(invalid="ignore", divide="ignore"):
        ulp = np.where(same, 0.0, np.abs(a - b) / np.spacing(np.maximum(np.abs(a), np.abs(b))))
        gap = np.where(same, 0.0, np.abs(a - b))
    ok = same | (ulp <= MAX_ULP) | (gap <= SCALE_REL * np.nanmax(np.abs(b)))
    print(f"ULP {name}: 다른 값 {int((~same).sum())}개 (허용 밖 {int((~ok).sum())}개), 허용한 값 중 최대 {np.nanmax(np.where(ok, ulp, 0)):.0f} ULP · "
          f"최대 차 {np.nanmax(np.where(ok, gap, 0)):.3e}")
    return ok


def assert_float_equal(a, b, name: str):
    a, b = np.asarray(a, float), np.asarray(b, float)
    assert np.array_equal(np.isnan(a), np.isnan(b)), f"{name}: 결측 위치 다름"
    ok = float_eq(a, b, name)
    assert ok.all(), f"{name}: 다른 값 {int((~ok).sum())}개, 최대 차 {np.nanmax(np.abs(a - b)[~ok])}"


def _root() -> Path:
    for p in Path(__file__).resolve().parents:
        if (p / "data" / "v2_5year_seoul" / "processed").is_dir():
            return p
    raise FileNotFoundError("프로젝트 루트(data/v2_5year_seoul/processed)를 찾을 수 없습니다")


ROOT = _root()
PROCESSED = ROOT / "data" / "v2_5year_seoul" / "processed"
EXTERNAL = ROOT / "data" / "external"
MODEL_DIR = ROOT / "models" / "regression" / "v2"


@pytest.fixture(scope="session")
def v2_trade() -> pd.DataFrame:
    t = pd.read_parquet(PROCESSED / "v2_trade.parquet")
    t["단지일련번호"] = t["단지일련번호"].astype(str)
    return t


@pytest.fixture(scope="session")
def registry() -> pd.DataFrame:
    from apt_core import registry as reg
    return reg.load(PROCESSED / "v2_feature_registry.csv")


@pytest.fixture(scope="session")
def model_config() -> dict:
    from apt_core.models import regression
    return regression.load_config(MODEL_DIR / "model_config.json")


@pytest.fixture(scope="session")
def trades_raw() -> pd.DataFrame:
    return pd.concat([pd.read_parquet(PROCESSED / "apt_trade_warmup_raw.parquet"),
                      pd.read_parquet(PROCESSED / "apt_trade_raw.parquet")], ignore_index=True)


@pytest.fixture(scope="session")
def weekly_index() -> pd.DataFrame:
    return pd.read_csv(EXTERNAL / "rone_weekly" / "apt_sale_index_weekly_gu.csv", dtype={"주": str})
