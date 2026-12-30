"""수도권 아파트 모델 하나로 바꿔도 서울이 지금 서비스보다 나빠지지 않나 (노트북 07이 결과를 읽는다).

    python notebook/capital_apartment/experiments/one_vs_seoul_monthly.py          # 끊기면 다시 돌린다. 끝난 학습은 건너뛴다

결과를 보기 전에 정한 규칙 (2026-12-26)
- 서비스처럼 매달 다시 배운다: m월은 m-2월까지의 거래로 배운 모델로 예측. 설정은 서비스 그대로, 난수 3개(42 · 101 · 202)
- 후보 셋: 하나(서울 + 경기 + 인천) · 서울만(지금 서비스 방식) · 반씩(두 답의 로그 평균)
- 재는 기간은 앞의 비교에 쓰지 않은 2026-07 ~ 11. 5 · 6월 예측은 최근 거래 보정에 넣을 잔차로만 쓴다
- 재는 값: 서비스의 최근 거래 보정(apt_core.models.recent)까지 한 뒤, 서울 중개거래의 평균 오차율(|예측 / 실제 - 1|)
- 나음 = 0.1%p 이상 낫고, 난수 3개가 모두 같은 방향이고, 다섯 달 중 네 달 이상 같은 방향
- 기본은 '하나'. 서울 전체에서 '서울만'이 하나보다 나으면 서울은 따로 간다. '서울만'이 낫지 않아도 '반씩'이 하나보다 나으면 반씩을 쓴다.
  둘 다 나으면 '반씩'이 '서울만'보다 또 나을 때만 반씩
- 강남 · 서초 · 용산을 한 묶음으로 같은 규칙을 한 번 더 본다. 여기서만 나은 후보는 서울 전체에서 하나보다 0.05%p 넘게 나쁘지 않을 때만 그 세 구에 쓴다
- 경기 · 인천은 하나 모델의 오차만 잰다

더한 규칙 (2026-12-26, 위 결과를 본 뒤 · '경기인천' 모델을 배우기 전)
- 위 결과: 강남 · 서초 · 용산은 서울만이 0.42%p 나아 서울 모델을 따로 두게 된다. 그러면 경기 · 인천 모델을 배울 때 서울 거래를 넣을지만 남는다
- 기본은 넣지 않는 것(경기인천). 자료가 적어 메모리와 시간이 덜 든다
- 경기, 인천, 분당 · 과천 묶음 가운데 하나라도 서울을 넣은 쪽(하나)이 '나음'이면 넣는다

흔들림 확인 (2026-12-26, 위 결과를 본 뒤 · 2026-01 ~ 04 모델을 배우기 전)
- 하나 모델은 난수만 바꿔도 2026-09 ~ 11에 경기 가격 수준이 크게 달라졌다. 매달 다시 배우면 다른 달에도 그런지 본다
- 2026-01 ~ 06에서 보정 뒤 경기 차이율 중앙값의 난수 사이 차이가 한 달이라도 1%p를 넘으면 경기 · 인천 모델에 서울 거래를 넣지 않고, 아니면 넣는다
- 2025-11 · 12는 보정에 넣을 잔차로만 쓴다. 5 · 6월은 이미 배운 것을 쓴다
"""

import sys
import time

import lightgbm as lgb
import numpy as np
import pandas as pd
from apt_core import registry as reg
from apt_core import sources
from jegap_pipeline.collect import PROC, WORK
from jegap_pipeline.monthly import training_rows
from one_vs_region import CONFIG, ROOT, SEEDS, table

OUT = ROOT / "data/snapshots/capital/2026-12/model/one_vs_seoul_monthly"
SNAP, END = WORK / "2026-12-04", "2026-11-30"
MONTHS = pd.period_range("2026-05", "2026-11", freq="M")
CHECK = pd.period_range("2025-11", "2026-04", freq="M")  # 흔들림 확인. 서울만은 배우지 않는다


def seoul() -> pd.DataFrame:
    """서비스가 배우는 표 그대로 (12-03에 받은 자료 = 지금 판의 자료). 11월은 그때까지 신고된 거래만 있다."""
    path = OUT / "seoul_rows.parquet"
    if not path.exists():
        src = sources.build(sources.read(SNAP, official_raw=False), pd.period_range("2021-07", "2026-12", freq="M"))
        h, x = src["history"], training_rows(src, reg.model_columns(reg.load(ROOT / PROC / "v2_feature_registry.csv")))
        extra = [c for c in ("시군구명", "단지일련번호", "계약일자", "층") if c not in x]
        x = pd.concat([x.drop(columns="월"), h[extra]], axis=1)
        x[pd.to_datetime(x["계약일자"]).le(END)].reset_index(drop=True).to_parquet(path)
    return pd.read_parquet(path)


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    key, x = table(END, seoul())
    key.to_parquet(OUT / "key.parquet")
    y, month = np.log(key["거래금액"].to_numpy(float)), key["계약일자"].dt.to_period("M")
    print(key.groupby("시도")["계약일자"].agg(["size", "max"]), x.shape, flush=True)
    in_seoul, all_rows = key["시도"].eq("서울").to_numpy(), np.ones(len(key), bool)
    params = {k: v for k, v in CONFIG["params"].items() if k not in ("n_estimators", "random_state")}
    cat = [CONFIG["features"].index(c) for c in CONFIG["categorical"]]
    params["n_jobs"] = 4  # 8개를 다 쓰면 PC가 버벅인다. 5 ~ 11월은 8개로 배웠다
    for seed in SEEDS:
        for m in [*CHECK, *MONTHS]:
            for name, inside in {"하나": all_rows, "서울만": in_seoul, "경기인천": ~in_seoul}.items():
                path = OUT / f"{m}_{name}_{seed}.parquet"
                if path.exists() or (name == "서울만" and m in CHECK):
                    continue
                t0, fit, ask = time.time(), inside & month.le(m - 2).to_numpy(), inside & month.eq(m).to_numpy()
                booster = lgb.train(
                    {**params, "objective": "regression", "seed": seed},
                    lgb.Dataset(x[fit], y[fit], categorical_feature=cat, params={"verbose": -1}),
                    CONFIG["params"]["n_estimators"],
                )
                p = pd.DataFrame({"row": np.flatnonzero(ask), "예측": np.exp(booster.predict(x[ask]))})
                p.to_parquet(path.with_suffix(".part"))
                path.with_suffix(".part").replace(path)
                k = key.loc[p["row"]].reset_index(drop=True)
                e = (p["예측"] / k["거래금액"] - 1).abs()[k["거래유형"].eq("중개거래")]
                mape = (100 * e.groupby(k["시도"]).mean()).round(3).to_dict()
                print(seed, m, name, f"학습 {fit.sum():,}", mape, f"{time.time() - t0:.0f}초", flush=True)


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    main()
