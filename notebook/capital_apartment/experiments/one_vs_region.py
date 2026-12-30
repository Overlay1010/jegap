"""수도권 아파트: 모델 하나로 배울까, 지역마다 따로 배울까 (노트북 06이 결과를 읽는다).

    python notebook/capital_apartment/experiments/one_vs_region.py          # 끊기면 다시 돌린다. 끝난 학습은 건너뛴다

결과를 보기 전에 정한 규칙 (2026-12-26)
- 묶는 법 셋: 하나(서울 + 경기 + 인천) · 둘(서울 / 경기 + 인천) · 셋(서울 / 경기 / 인천). 입력 201개와 설정(나무 2,080개 등)은 서울 모델 그대로
- 검증 = 2021-07 ~ 2025-06로 배워 2025-07 ~ 12 예측, 시험 = 2021-07 ~ 2025-12로 배워 2026-01 ~ 06 예측. 매달 다시 배우지 않는다
- 난수 3개(42 · 101 · 202). 해제되지 않은 거래로 배우고, 중개거래의 평균 오차율(|예측 / 실제 - 1|)을 지역마다 따로 잰다
- 운영이 쉬운 '하나'가 기본이다. 어떤 지역에서 나누는 쪽이 검증에서 0.1%p 이상 낫고, 난수 3개가 모두 같은 방향이고, 시험에서도 같은 방향이면 그 지역은 나눈다
"""

import json
import sys
import time
from pathlib import Path

import lightgbm as lgb
import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[3]
FEAT = ROOT / "data/snapshots/capital/2026-12/features"
OUT = ROOT / "data/snapshots/capital/2026-12/model/one_vs_region"
CONFIG = json.loads((ROOT / "models/regression/v2/model_config.json").read_text(encoding="utf-8"))
SEEDS = [42, 101, 202]
PARTS = {"검증": ("2025-07-01", "2025-12-31"), "시험": ("2026-01-01", "2026-06-30")}
GROUPS = {"수도권": ["서울", "경기", "인천"], "서울": ["서울"], "경기인천": ["경기", "인천"], "경기": ["경기"], "인천": ["인천"]}
KEY = ["시도", "시군구명", "단지일련번호", "계약일자", "전용면적", "거래유형", "거래금액"]
CODES = {"거래유형": {"중개거래": 0, "직거래": 1}, "토지임대부아파트여부": {"N": 0, "Y": 1}}


def table(end: str = "2026-06-30", seoul: pd.DataFrame | None = None) -> tuple[pd.DataFrame, np.ndarray]:
    """서울 + 경기 + 인천의 거래(열쇠 칸)와 입력 201개(float32). '서울 전체' 입력 칸에는 그 집 시도의 값이 들어 있다."""
    cols = CONFIG["features"]
    t = pd.read_parquet(FEAT / "apt_trade_features.parquet").rename(
        columns={"서울일자리거리_m": "주요일자리거리_m", "최근접큰학원가_거리_m": "최근접3대학원가_거리_m"}
    )
    keep = (t["계약일자"].le(end) & t["해제여부"].ne("O")).to_numpy()
    parts = [t]
    for f in ("policy", "building", "school"):
        d = pd.read_parquet(FEAT / f"apt_trade_{f}.parquet")
        assert len(d) == len(t)
        if "단지일련번호" in d:
            assert (d["단지일련번호"].astype(str) == t["단지일련번호"].astype(str)).all()
        parts = [p.drop(columns=[c for c in p.columns if c in d.columns and c not in KEY]) for p in parts] + [d.drop(columns=[c for c in KEY if c in d])]
    t = pd.concat(parts, axis=1)[keep]
    day = pd.to_datetime(t["계약일자"])
    month = day.dt.month
    t = t.assign(
        경과월=(day.dt.year - 2021) * 12 + month - 7,
        월_sin=np.sin(2 * np.pi * month / 12),
        월_cos=np.cos(2 * np.pi * month / 12),
        기준월=day.dt.strftime("%Y-%m"),
    )
    region = pd.read_parquet(FEAT / "region_month.parquet").drop(columns="시도")
    t = t.merge(region, left_on=["기준월", "시군구명"], right_on=["기준월", "자치구"], how="left", validate="many_to_one")
    assert t["자치구"].notna().all()
    s = (pd.read_parquet(ROOT / "data/v2_5year_seoul/processed/v2_trade.parquet") if seoul is None else seoul).assign(시도="서울")
    for c in ("경과월", "월_sin", "월_cos"):  # 서울 표와 같은 식인지
        m = pd.to_datetime(s["계약일자"]).dt.month
        want = {
            "경과월": (pd.to_datetime(s["계약일자"]).dt.year - 2021) * 12 + m - 7,
            "월_sin": np.sin(2 * np.pi * m / 12),
            "월_cos": np.cos(2 * np.pi * m / 12),
        }[c]
        assert np.allclose(s[c].astype(float), want), c
    x = []
    for d in (s, t):
        m = np.empty((len(d), len(cols)), np.float32)
        for j, c in enumerate(cols):
            m[:, j] = d[c].map(CODES[c]).astype(float) if c in CODES else pd.to_numeric(d[c], errors="coerce").astype(float)
        x.append(m)
    key = pd.concat([d[KEY].assign(단지일련번호=d["단지일련번호"].astype(str), 계약일자=pd.to_datetime(d["계약일자"])) for d in (s, t)], ignore_index=True)
    x = np.vstack(x)
    # 어느 시도의 어느 달만 통째로 빈 입력이 없는지 (2026-12-26: 경기 · 인천 2026-09 ~ 11의 19개가 비어 있었다)
    # 2022-07부터 본다: 그 앞은 비교할 지난 값이 없어 서울도 비는 입력이 있다
    late = key["계약일자"].ge("2022-07-01").to_numpy()
    blank = pd.DataFrame(np.isnan(x[late]), columns=cols).groupby([key["시도"][late].to_numpy(), key["계약일자"][late].dt.to_period("M").to_numpy()]).mean()
    hole = blank.columns[blank.eq(1).any() & blank.lt(1).any()].tolist()
    assert not hole, f"어느 달에 통째로 빈 입력: {hole}"
    return key, x


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    key, x = table()
    key.to_parquet(OUT / "key.parquet")
    y = np.log(key["거래금액"].to_numpy(float))
    print(
        key.groupby("시도").size().to_dict(),
        x.shape,
        "빈칸 %",
        {k: round(100 * float(np.isnan(x[key["시도"].eq(k).to_numpy()]).mean()), 2) for k in GROUPS["수도권"]},
        flush=True,
    )
    params = {k: v for k, v in CONFIG["params"].items() if k not in ("n_estimators", "random_state")}
    cat = [CONFIG["features"].index(c) for c in CONFIG["categorical"]]
    for seed in SEEDS:
        for part, (start, end) in PARTS.items():
            for name, sido in GROUPS.items():
                path = OUT / f"{part}_{name}_{seed}.parquet"
                if path.exists():
                    continue
                inside, day, t0 = key["시도"].isin(sido).to_numpy(), key["계약일자"], time.time()
                fit, ask = inside & day.lt(start).to_numpy(), inside & day.between(start, end).to_numpy()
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
                print(seed, part, name, f"학습 {fit.sum():,}", (100 * e.groupby(k["시도"]).mean()).round(3).to_dict(), f"{time.time() - t0:.0f}초", flush=True)


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    main()
