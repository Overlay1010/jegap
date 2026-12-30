"""경기 · 인천 오피스텔 모델의 설정값 고르기 (노트북 03가 결과를 읽는다). 앞서 범위 확인에 쓸 지난 예측(2022-07 ~ 2025-06)도 만든다.

    python notebook/capital_officetel/experiments/offi_tune.py          # 끊기면 다시 돌린다. 끝난 것은 건너뛴다

결과를 보기 전에 정한 규칙 (2026-12-28)
- 후보 = 지금 설정(서울에 맞춘 것) + 서울 때와 같은 범위에서 무작위 40개. 잴 집은 화면에 있는 집의 중개거래
- 고르기: 2024 상 · 2024 하 · 2025 상반기를 각각 그 앞 거래로 배워 맞힘. 난수 2개로 위 3개를 뽑고, 새 난수 8개로 지금 설정과 다시 견준다.
  평균 0.05%p 이상 낮고 · 세 묶음 중 둘 이상에서 낮고 · 난수 표준오차의 2배를 넘으면 통과 (서울 때와 같음). 통과한 것 가운데 가장 낮은 하나만 판정으로
- 판정: 서비스처럼 달마다 다시 배워 2025-07 ~ 2026-11, 난수 3개. 경기 + 인천이 지금 설정보다 낮고 건물을 다시 뽑은 95% 구간이 0 아래이며,
  경기 · 인천 어느 쪽도 0.05%p 넘게 나빠지지 않으면 바꾼다
"""

import json
import sys
import time

import lightgbm as lgb
import numpy as np
import pandas as pd
from apt_core import officetel as of
from offi_one_vs_region import GROUPS, MONTHS, OUT, SEEDS, table

TUNE = OUT.parent / "offi_tune"
FOLDS = {"2024상": ("2024-01", "2024-06"), "2024하": ("2024-07", "2024-12"), "2025상": ("2025-01", "2025-06")}
LONG = pd.period_range("2022-07", "2025-06", freq="M")
AGAIN = range(20, 28)


def candidates() -> dict[str, dict]:
    g, out = np.random.default_rng(1228), {"지금": {}}
    for i in range(40):
        pick = lambda v: g.choice(v).item()  # noqa: E731
        out[f"{i:02d}"] = dict(
            alpha=float(np.exp(g.uniform(np.log(0.04), np.log(0.3)))),
            learning_rate=pick([0.02, 0.03, 0.05]),
            n_estimators=pick([400, 600, 900, 1300]),
            num_leaves=pick([15, 31, 63, 95, 127]),
            min_child_samples=pick([10, 20, 40, 80]),
            colsample_bytree=pick([0.3, 0.45, 0.6, 0.8]),
            subsample=pick([0.6, 0.8, 1.0]),
            reg_lambda=pick([0.0, 1.0, 10.0, 40.0]),
            cat_smooth=pick([10.0, 30.0]),
        )
    return out


def predict(t, f, fit, ask, extra: dict, seed: int) -> np.ndarray:
    model = lgb.LGBMRegressor(**{**of.PARAMS, **extra, "random_state": seed}).fit(f.loc[fit, of.COLS], np.log(t.loc[fit, "㎡당"]))
    return model.predict(f.loc[ask, of.COLS])


def save(path, rows, p) -> None:
    pd.DataFrame({"row": rows, "p": p}).to_parquet(path.with_suffix(".part"))
    path.with_suffix(".part").replace(path)


def main() -> None:
    TUNE.mkdir(parents=True, exist_ok=True)
    t, f = table()
    month, deal = t["계약일"].dt.to_period("M"), t["거래유형"].eq("중개거래")
    for m in LONG:
        for name in ("서울", "경기인천"):
            path, inside = OUT / f"{m}_{name}_0.parquet", t["시도"].isin(GROUPS[name])
            if not path.exists():
                ask = deal & inside & month.eq(m)
                save(path, np.flatnonzero(ask), predict(t, f, of.training_rows(t, m) & inside, ask, {}, 0))
    print("지난 예측 끝", flush=True)

    here, sets, log = t["시도"].ne("서울"), candidates(), TUNE / "scores.csv"
    done = pd.read_csv(log, dtype={"설정": str}) if log.exists() else pd.DataFrame(columns=["설정", "묶음", "난수", "경기", "인천", "전체"])

    def score(names, seeds) -> pd.DataFrame:
        nonlocal done
        for name in names:
            t0 = time.time()
            for fold, (a, b) in FOLDS.items():
                fit, ask = of.training_rows(t, pd.Period(a)) & here, deal & here & t["화면"] & month.between(a, b)
                for seed in seeds:
                    if ((done["설정"] == name) & (done["묶음"] == fold) & (done["난수"] == seed)).any():
                        continue
                    e = 100 * (np.exp(predict(t, f, fit, ask, sets[name], seed)) / t.loc[ask, "㎡당"] - 1).abs()
                    by = e.groupby(t.loc[ask, "시도"]).mean()
                    done.loc[len(done)] = [name, fold, seed, by["경기"], by["인천"], e.mean()]
                    done.to_csv(log, index=False)
            print(name, round(done[done["설정"].eq(name)]["전체"].mean(), 3), sets[name], f"{time.time() - t0:.0f}초", flush=True)
        return done[done["설정"].isin(names) & done["난수"].isin(list(seeds))]

    first = score(list(sets), [10, 11]).groupby("설정")["전체"].mean().drop("지금").sort_values()
    top = list(first.index[:3])
    w = score(["지금", *top], AGAIN).pivot_table(index=["묶음", "난수"], columns="설정", values="전체")
    best = None
    for name in top:
        gap = w[name] - w["지금"]
        fold, seed = gap.groupby(level=0).mean(), gap.groupby(level=1).mean()
        ok = gap.mean() <= -0.05 and (fold < 0).sum() >= 2 and -gap.mean() > 2 * seed.std(ddof=1) / len(seed) ** 0.5
        print(name, "차이", round(gap.mean(), 4), fold.round(3).to_dict(), "통과" if ok else "탈락", flush=True)
        if ok and (best is None or w[name].mean() < w[best].mean()):
            best = name
    (TUNE / "pick.json").write_text(json.dumps({"위 3개": top, "고른 것": best, "설정": sets.get(best)}, ensure_ascii=False), encoding="utf-8")
    if best is None:
        print("통과한 설정이 없음 → 지금 설정 그대로", flush=True)
        return
    for seed in SEEDS:
        for m in MONTHS:
            path, ask = TUNE / f"{m}_{best}_{seed}.parquet", deal & here & month.eq(m)
            if not path.exists():
                save(path, np.flatnonzero(ask), predict(t, f, of.training_rows(t, m) & here, ask, sets[best], seed))
    print("판정용 예측 끝", best, flush=True)


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    main()
