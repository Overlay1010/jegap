"""노트북 05 공통: 80% 범위 후보와 점검. 노트북 04가 만든 달별 예측(시드 하나, p0)의 잔차만 쓴다.

[판정 기준 — 결과를 보기 전에 고정, 2026-12-20]
  고르기(학습 기간 안 2024-10 ~ 2025-06): 포함률 ≥ 82%, 점검 구간(300건 이상) 최저 ≥ 75% → 그중 폭이 가장 좁은 것. 통과가 없으면 최저 포함률이 가장 높은 것
  오차 크기를 따로 배우는 모델은 표 방식보다 폭이 5% 이상(비율) 좁을 때만
  채택: 1년 안 같은 면적 거래가 있는 집의 포함률이 검증(2025-07 ~ 12)과 시험(2026-01 ~ 06, 한 번) 모두 80% 이상
"""

import sys
from pathlib import Path

import lightgbm as lgb
import numpy as np
import pandas as pd

HERE5 = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE5), str(HERE5.parents[2] / "packages/apt-core/src")]
from o4_lib import COLS, load  # noqa: E402 — 작업 폴더도 work/officetel04로 옮긴다

from apt_core.models import interval as iv  # noqa: E402

PICK, VALID, TEST = ("2024-10", "2025-06"), ("2025-07", "2025-12"), ("2026-01", "2026-06")
SEGS = {"전체 하나": ["하나"], "직전": ["직전"], "직전 × 가격대": ["직전", "가격대"], "직전 × 흐름": ["직전", "흐름"]}
WINDOWS, ALPHAS = (3, 6, 12), (0.10, 0.08, 0.06)
CHECK = ["직전", "가격대", "연식대", "권역"]
EAST_SOUTH = {"강남구", "서초구", "송파구", "강동구"}
WEST_SOUTH = {"강서구", "양천구", "구로구", "금천구", "영등포구", "동작구", "관악구"}
CORE = {"종로구", "중구", "용산구"}
WEST_NORTH = {"은평구", "서대문구", "마포구"}


def rows(files):
    """달별 예측 + 입력 + 잔차 r = log(실거래 ÷ 예측) + 구간"""
    d = load()
    w = pd.concat([pd.read_parquet(f) for f in files], ignore_index=True)
    x = d.loc[w["i"]].copy()
    x["p"], x["월"] = w["p0"].to_numpy(), pd.PeriodIndex(w["월"], freq="M")
    x["r"] = np.log(x["㎡당"]) - x["p"]
    gap = x["직전경과일"]
    x["직전"] = np.select([gap <= 180, gap <= 365, x["건물365건수"] > 0], ["180일 안", "181~365일", "같은 건물만"], "건물 거래 없음")
    x["판정대상"] = gap <= 365
    x["하나"] = "전체"
    x["가격대"] = pd.cut(np.exp(x["p"]) * x["면적"] / 1e4, [0, 1.5, 2.5, 5, np.inf], right=False, labels=["1.5억 미만", "1.5~2.5억", "2.5~5억", "5억 이상"]).astype(str)
    x["연식대"] = pd.cut(x["연식"], [-99, 5, 15, 99], labels=["5년 이하", "6~15년", "16년 이상"]).astype(object).fillna("모름")
    g = x["구"].astype(str)
    x["권역"] = np.select([g.isin(EAST_SOUTH), g.isin(WEST_SOUTH), g.isin(CORE), g.isin(WEST_NORTH)], ["동남", "서남", "도심", "서북"], "동북")
    ref = pd.DataFrame({"단지일련번호": x["건물"], "계약일자": x["계약일"], "기준일": x["계약일"], "r": x["r"]})
    x["흐름"] = iv.flow_band(iv.recent_residual(ref, ref)["단지_최근잔차"])
    x.loc[x["직전"].eq("건물 거래 없음"), "흐름"] = iv.NO_FLOW  # 흐름은 395일, 건물 거래는 365일이라 몇 건만 걸치는 칸이 생긴다 → 한 칸으로
    x["거래유형"] = "중개거래"
    return x


def by_table(x, months, seg, window, alpha):
    out = []
    for m in pd.period_range(*months, freq="M"):
        t = x[x["월"].eq(m)]
        out.append(t.join(iv.attach(t, *iv.table(x, m, seg, alpha, window), seg)))
    return pd.concat(out)


def by_model(x, months, alpha):
    """오차 크기(|r|)를 m-5월까지로 배우고, m-4 ~ m-2월의 r ÷ 크기 분위수로 맞춘다"""
    out = []
    for m in pd.period_range(*months, freq="M"):
        a, c, t = x[x["월"] <= m - 5], x[x["월"].between(m - 4, m - 2)], x[x["월"].eq(m)]
        g = lgb.LGBMRegressor(
            objective="l1",
            n_estimators=200,
            learning_rate=0.05,
            num_leaves=15,
            min_child_samples=50,
            subsample=0.8,
            subsample_freq=1,
            colsample_bytree=0.6,
            n_jobs=4,
            random_state=0,
            verbose=-1,
        )
        g.fit(a[[*COLS, "p"]], a["r"].abs())
        s = lambda d: np.clip(g.predict(d[[*COLS, "p"]]), 0.005, None)  # noqa: B023, E731
        lo, hi = (c["r"] / s(c)).quantile([alpha, 1 - alpha])
        out.append(t.assign(lo=lo * s(t), hi=hi * s(t)))
    return pd.concat(out)


def score(y):
    y = y.assign(포함=y["r"].between(y["lo"], y["hi"]) * 100, 폭=(np.exp(y["hi"]) - np.exp(y["lo"])) * 100, 위=(y["r"] > y["hi"]) * 100, 아래=(y["r"] < y["lo"]) * 100)
    seg = pd.concat([y.groupby(c)[["포함", "폭", "위", "아래"]].mean().assign(건수=y.groupby(c).size(), 점검=c) for c in CHECK])
    big = seg[seg["건수"] >= 300]
    return (
        y,
        seg,
        {
            "포함": y["포함"].mean(),
            "폭": y["폭"].mean(),
            "최저": big["포함"].min(),
            "최저구간": big["포함"].idxmin(),
            "판정대상 포함": y.loc[y["판정대상"], "포함"].mean(),
            "판정대상 폭": y.loc[y["판정대상"], "폭"].mean(),
        },
    )
