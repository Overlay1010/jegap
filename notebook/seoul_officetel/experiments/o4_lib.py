"""노트북 04 공통: 입력 묶음 · 통과 기준 · 설정. 중간 결과는 work/officetel04 (커밋 안 함), 요약은 이 폴더의 csv."""

import os
from pathlib import Path

import lightgbm as lgb
import numpy as np
import pandas as pd

HERE = Path(__file__).parent
WORK = HERE.parents[2] / "work" / "officetel04"
os.chdir(WORK)

S0 = ["구c", "위도", "경도", "면적", "층", "연식", "월번호", "기준시가㎡당", "직전㎡당", "직전경과일", "전세㎡당"]
BLOCKS = {
    "직전 거래 자세히": ["층차", "직전_기준시가보정㎡당", "직전3건중위㎡당", "같은면적1년건수"],
    "같은 건물 시세": ["건물180비율", "건물180㎡당", "건물180건수", "건물365비율", "건물365㎡당", "건물365건수", "건물추정㎡당"],
    "주변 · 구 시세": ["주변비율", "주변㎡당", "주변건수", "주변추정㎡당", "구비율", "구㎡당"],
    "임대": ["전세5건㎡당", "전세1년건수", "월세환산㎡당", "월세1년건수", "건물전세㎡당", "건물월세환산㎡당"],
    "건물 정보": ["호수", "최고층", "평균전용", "면적종류", "전용률", "같은면적호수", "층비율"],
    "시장 · 금리": ["기준금리", "주담대금리", "주담대3개월변화", "서울비율", "서울120일건수"],
    "위치": ["승하차_1km", "아침하차비율_1km", "매출_500m", "청년매출비율_500m", "심야매출비율_500m", "1인세대비율"],
}
FOLDS = [("2024-01-01", "2024-06-30"), ("2024-07-01", "2024-12-31"), ("2025-01-01", "2025-06-30")]
PAR = dict(
    objective="regression",
    n_estimators=600,
    learning_rate=0.05,
    num_leaves=63,
    min_child_samples=20,
    subsample=0.8,
    subsample_freq=1,
    colsample_bytree=0.8,
    n_jobs=6,
    verbose=-1,
)


def load():
    d = pd.read_parquet("o4_feat.parquet")
    d["구c"] = d["구"].astype("category")
    return d


def ape(a, p):
    return 100 * np.abs(np.asarray(p) - np.asarray(a)) / np.asarray(a)


def y_log(d):
    return np.log(d["㎡당"]), lambda p, x: np.exp(p)


def run(d, cols, seeds=8, par=PAR, target=y_log, folds=FOLDS):
    """묶음 × 시드별 중개거래 오차 행렬들"""
    out = []
    use = (d["거래유형"] != "직거래") & (d["계약일"] >= "2021-07-01")
    for a, b in folds:
        tr = d[use & (d["계약일"] < a)]
        te = d[d["중개"] & d["계약일"].between(a, b)]
        y, back = target(tr)
        y2 = target(te)[1]
        out.append(np.stack([ape(te["㎡당"], y2(lgb.LGBMRegressor(**par, random_state=s).fit(tr[cols], y).predict(te[cols]), te)) for s in range(seeds)]))
    return out


def compare(old, new):
    """줄어든 폭(%p, +가 좋아짐): 묶음별 평균, 전체 평균, 시드 표준오차, 판정"""
    df = np.stack([o.mean(1) - n.mean(1) for o, n in zip(old, new)])  # 묶음 × 시드
    m, se = df.mean(), df.mean(0).std(ddof=1) / df.shape[1] ** 0.5
    up = int((df.mean(1) > 0).sum())
    return {
        "묶음별": np.round(df.mean(1), 3).tolist(),
        "평균": round(m, 3),
        "표준오차": round(se, 3),
        "줄어든 묶음": up,
        "통과": bool(m >= 0.05 and up >= 2 and m > 2 * se),
    }


COLS = S0 + BLOCKS["직전 거래 자세히"] + BLOCKS["같은 건물 시세"] + BLOCKS["임대"]


def y_price(d):
    return np.log(d["거래금액"]), lambda p, x: np.exp(p) / x["면적"]


def refp(d):
    """기준값: 직전 3건 중위 → 직전가 → 건물 1년 중위 → 기준시가 × 구 비율 → 구 중위"""
    return d["직전3건중위㎡당"].fillna(d["직전㎡당"]).fillna(d["건물365㎡당"]).fillna(d["기준시가㎡당"] * d["구비율"]).fillna(d["구㎡당"])


def y_diff(d):
    return np.log(d["㎡당"] / refp(d)), lambda p, x: np.exp(p) * refp(x)


HUB = {**PAR, "objective": "huber", "alpha": 0.1}
TUNED = {
    **HUB,
    "alpha": 0.244,
    "learning_rate": 0.03,
    "n_estimators": 900,
    "num_leaves": 95,
    "min_child_samples": 10,
    "colsample_bytree": 0.6,
    "subsample": 0.8,
    "reg_lambda": 40.0,
    "cat_smooth": 30.0,
}


def monthly(d, months, seeds=5, par=TUNED, cols=COLS):
    """달마다 두 달 앞까지의 거래로 다시 배워 그 달 중개거래를 맞힘 (시드 평균, log ㎡당)"""
    use = (d["거래유형"] != "직거래") & (d["계약일"] >= "2021-07-01")
    out = []
    for m in months:
        tr, te = d[use & (d["계약일"] < (m - 1).start_time)], d[d["중개"] & (d["계약일"].dt.to_period("M") == m)]
        p = np.stack([lgb.LGBMRegressor(**par, random_state=s).fit(tr[cols], np.log(tr["㎡당"])).predict(te[cols]) for s in range(seeds)])
        out.append(pd.DataFrame({"i": te.index, "월": str(m), "p": p.mean(0), "p0": p[0]}))
    return pd.concat(out, ignore_index=True)
