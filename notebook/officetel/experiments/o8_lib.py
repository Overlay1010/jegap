"""나머지(1년 안 같은 면적 거래가 없는 집)의 오차 줄이기 — 그 집만 맡는 모델을 따로 둔다. 비교해 줄 집의 예측은 그대로다.

[판정 기준 — 결과를 보기 전에 고정, 2026-12-21]
  고르기(학습 기간 안 반기 3묶음, 시드 4개, 나머지 중개거래의 평균 오차): 지금 모델보다 0.2%p 이상 낮고, 2묶음 이상에서 낮고, 줄어든 폭이 시드 표준오차의 2배를 넘는 것 중 가장 낮은 하나
  채택: 검증(2025-07 ~ 12)에서 건물 재추출 95% 구간이 0 아래, 시험(2026-01 ~ 06)에서도 낮음. 시험 기간은 노트북 04 ~ 05에서 이미 봤다(처음 보는 자료가 아님)

후보
  전용       나머지 거래로만 배움
  가림       모든 거래로 배우되 1년 안 거래가 없던 것처럼 입력을 가림 (같은 면적 직전 거래는 1년보다 앞의 것으로 바꿈)
  가림+      가림 + 실제 나머지 거래의 원래 입력 (같은 건물 다른 면적 거래가 있는 집까지)
  ~주변      위에 주변 · 구 시세 입력을 더함 (전체 모델에서는 탈락했지만 최근 거래가 없는 집에는 쓸모가 있을 수 있다)
"""

import sys
from pathlib import Path

import lightgbm as lgb
import numpy as np
import pandas as pd

HERE8 = Path(__file__).resolve().parent
ROOT = HERE8.parents[2]
sys.path[:0] = [str(HERE8), str(ROOT / "packages/apt-core/src")]
from o4_lib import BLOCKS, COLS, FOLDS, TUNED, ape, load  # noqa: E402 — 작업 폴더도 work/officetel04로 옮긴다

NEAR = BLOCKS["주변 · 구 시세"]
PAR8 = {**TUNED, "n_jobs": 4}
SEEN = [c for c in COLS if c.startswith("건물") and c[2:5].isdigit()] + ["건물추정㎡당", "직전3건중위㎡당"]
LAST = ["직전㎡당", "직전경과일", "층차", "직전_기준시가보정㎡당"]


def data():
    """(거래 전체 + 입력, 1년 안 거래를 가린 입력). 가린 것은 처음 한 번 만들어 둔다."""
    d = load()
    d["나머지"] = ~(d["직전경과일"] <= 365)
    f = Path("o8_masked.parquet")
    if not f.exists():
        from apt_core import officetel as of

        src = of.read(ROOT / "data/officetel_seoul", ROOT / "data/external/boundary/seoul_dong.geojson")
        t = src["trades"]
        rows = t.assign(기준일=t["계약일"])
        now = of.features(rows, src)
        assert len(now) == len(d) and np.allclose(now["직전㎡당"], d["직전㎡당"], equal_nan=True) and np.allclose(now["층차"], d["층차"], equal_nan=True), (
            "줄이 다르다"
        )
        old = of.features(
            rows, {**src, "trades": t.assign(계약일=t["계약일"] + pd.Timedelta(days=336))}
        )  # 원래 최근 30일을 빼므로 366일보다 앞의 거래만 보인다
        old["직전경과일"] += 336
        old[LAST].set_axis(d.index).to_parquet(f)
    m = d.copy()
    m[LAST] = pd.read_parquet(f)
    m[SEEN] = np.nan
    m[["건물180건수", "건물365건수", "같은면적1년건수"]] = 0
    return d, m


def table(d, m, kind, use):
    """(입력 칸, 학습 줄)"""
    cols = COLS + NEAR * kind.endswith("주변")
    k = kind.split("~")[0]
    real = d[use & d["나머지"]]
    return cols, {"지금": d[use], "전용": real, "가림": m[use], "가림+": pd.concat([m[use], real[real["건물365건수"] > 0]])}[k]


def fit(d, m, kind, use, seed):
    cols, tr = table(d, m, kind, use)
    return cols, lgb.LGBMRegressor(**PAR8, random_state=seed).fit(tr[cols], np.log(tr["㎡당"]))
