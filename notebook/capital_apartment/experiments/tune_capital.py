"""경기 · 인천에 쓰는 수도권 모델의 설정값: 서울에서 고른 값 그대로가 나은가 (노트북 08이 결과를 읽는다).

    python notebook/capital_apartment/experiments/tune_capital.py          # 끊기면 다시 돌린다. 끝난 학습은 건너뛴다

결과를 보기 전에 정한 규칙 (2026-12-28)
- 배우는 거래는 서울 + 경기 + 인천, 재는 거래는 경기 + 인천 중개거래의 평균 오차율(|예측 / 실제 - 1|)
- 지금 설정(서울 23만 건으로 고른 값)은 잎 72개, 나무 2,080개. 자료가 네 배라 더 큰 나무 · 더 많은 나무 · 약한 규제가 나을 수 있다

1. 고르기 (2025년): 상반기 = 2024-12까지 배워 2025-01 ~ 06, 하반기 = 2025-06까지 배워 2025-07 ~ 12 예측. 최근 거래 보정은 하지 않는다
   - 후보는 아래 CANDS 7개 × 나무 수 6가지(TREES). 난수 42로 모두 배우고 두 기간 평균이 가장 낮은 후보 하나를 고른다
   - 고른 것과 지금 설정만 난수 101 · 202로 더 배운다. 난수 3개 평균이 지금보다 0.1%p 이상 낫고 두 기간 모두 나아야 2로 간다. 아니면 지금 설정을 그대로 쓴다
2. 판정 (2026년, 고를 때 쓰지 않은 기간): 서비스처럼 매달 다시 배우고 최근 거래 보정까지 한 2026-07 ~ 11. 지금 설정의 예측은 one_vs_seoul_monthly의 '하나'
   - 경기 + 인천이 0.1%p 이상 낫고, 난수 3개가 모두 같은 방향이고, 다섯 달 중 네 달 이상 같은 방향이면 바꾼다
   - 다만 경기 · 인천 · 분당과천 가운데 하나라도 0.05%p 넘게 나빠지면 바꾸지 않는다
"""

import sys
import time

import lightgbm as lgb
import numpy as np
import pandas as pd
from one_vs_region import CONFIG, ROOT, SEEDS, table

OUT = ROOT / "data/snapshots/capital/2026-12/model/tune"
FOLDS = {"상반기": ("2025-01-01", "2025-06-30"), "하반기": ("2025-07-01", "2025-12-31")}
TREES = [1000, 1500, 2080, 3000, 4000, 5000]
CANDS = {
    "지금": {},
    "잎144": {"num_leaves": 144},
    "잎288": {"num_leaves": 288},
    "잎144_규제5": {"num_leaves": 144, "reg_lambda": 5.0},
    "잎288_최소100": {"num_leaves": 288, "min_child_samples": 100},
    "잎144_입력25": {"num_leaves": 144, "colsample_bytree": 0.25},
    "잎144_입력70": {"num_leaves": 144, "colsample_bytree": 0.7},
}


def scores() -> pd.Series:
    """끝난 학습의 경기 + 인천 중개거래 오차율(%). 후보 · 나무 · 기간 · 난수마다 하나."""
    key, out = pd.read_parquet(OUT / "key.parquet"), {}
    near = key["시도"].ne("서울") & key["거래유형"].eq("중개거래")
    for path in OUT.glob("*기_*.parquet"):
        fold, rest = path.stem.split("_", 1)
        name, seed = rest.rsplit("_", 1)
        p = pd.read_parquet(path).set_index("row")
        p = p[near.loc[p.index]]
        for n in p:
            out[name, int(n), fold, int(seed)] = 100 * (p[n] / key.loc[p.index, "거래금액"] - 1).abs().mean()
    return pd.Series(out).rename_axis(["후보", "나무", "기간", "난수"]).sort_index()


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    key, x = table("2025-12-31")
    key.to_parquet(OUT / "key.parquet")
    y, day = np.log(key["거래금액"].to_numpy(float)), key["계약일자"]
    base = {k: v for k, v in CONFIG["params"].items() if k not in ("n_estimators", "random_state")}
    base |= {"objective": "regression", "n_jobs": 4, "feature_pre_filter": False}
    cat = [CONFIG["features"].index(c) for c in CONFIG["categorical"]]

    def run(names: list[str], seeds: list[int]) -> None:
        for fold, (start, end) in FOLDS.items():
            todo = [(n, s) for n in names for s in seeds if not (OUT / f"{fold}_{n}_{s}.parquet").exists()]
            if not todo:
                continue
            fit, ask = day.lt(start).to_numpy(), day.between(start, end).to_numpy()
            data = lgb.Dataset(x[fit], y[fit], categorical_feature=cat, params={"verbose": -1, "max_bin": base["max_bin"], "feature_pre_filter": False})
            for name, seed in todo:
                t0, path = time.time(), OUT / f"{fold}_{name}_{seed}.parquet"
                booster = lgb.train({**base, **CANDS[name], "seed": seed}, data, max(TREES))
                p = pd.DataFrame({"row": np.flatnonzero(ask)} | {str(n): np.exp(booster.predict(x[ask], num_iteration=n, num_threads=4)) for n in TREES})
                p.to_parquet(path.with_suffix(".part"))
                path.with_suffix(".part").replace(path)
                got = scores().xs((name, fold, seed), level=("후보", "기간", "난수")).round(3).to_dict()
                print(fold, name, seed, f"학습 {fit.sum():,}", got, f"{time.time() - t0:.0f}초", flush=True)

    run(list(CANDS), [42])
    mean = scores().xs(42, level="난수").groupby(["후보", "나무"]).mean()
    print(mean.unstack().round(3), flush=True)
    best, n = mean.idxmin()
    print("고른 것", best, n, flush=True)
    run(list(dict.fromkeys(["지금", best])), SEEDS)
    s = scores()
    print(pd.DataFrame({"지금": s["지금", 2080], "고른 것": s[best, n]}).assign(이득=lambda d: d["지금"] - d["고른 것"]).round(3), flush=True)


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    main()
