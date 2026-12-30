"""구 × 주 흐름 표 (31 6장 '최근 4주 흐름 순위', 설계 1-4 T9 · 3-2 region_flow_weekly).

- 원본: 부동산원 주간 아파트 매매 · 전세 지수(구), 주간 수급동향(서울 5개 권역) — data/external/rone_weekly
- 4주 변화 = log(지수_t / 지수_t-4), t-4 = 공표 4회 전 (설 · 추석 주는 공표가 없어 달력 4주가 아니다). 공표일 = 주(월요일) + 3일
- 4주 순위 = 같은 주 25개 구 중 매매 4주 변화 내림차순(min), 상위 8개 = '최근 많이 오른 구' (display_config.json trend_rank)
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from apt_core.features.market_leading import SEOUL_REGION_MAP

TOP_N = 8
COLUMNS = [
    "자치구",
    "권역",
    "주",
    "공표일",
    "매매_4주",
    "매매_13주",
    "전세_4주",
    "매매_4주_%",
    "매매_13주_%",
    "전세_4주_%",
    "4주순위",
    "최근많이오른구",
    "매매수급",
    "전세수급",
]


def _log_index(d: pd.DataFrame) -> pd.DataFrame:
    w = d.assign(주=pd.to_datetime(d["주"])).pivot(index="주", columns="자치구", values="지수").sort_index()
    return np.log(w)


def compute(
    sale_weekly: pd.DataFrame,
    jeonse_weekly: pd.DataFrame,
    supply_demand_weekly: pd.DataFrame,
    regions: dict[str, str] = SEOUL_REGION_MAP,
    top_n: int = TOP_N,
) -> pd.DataFrame:
    """regions = 시군구 → 수급동향 권역, 순위는 이 시군구들 안에서 센다. 기본값은 서울 25개 구."""
    sale, jeonse = _log_index(sale_weekly), _log_index(jeonse_weekly)
    if sale.shape[1] != len(regions) or not (sale.index.dayofweek == 0).all():
        raise ValueError(f"주간 매매 지수: 구 {sale.shape[1]}개 · 월요일 아닌 주 {int((sale.index.dayofweek != 0).sum())}개")
    if not sale.index.equals(jeonse.index):
        raise ValueError("주간 매매 · 전세 지수의 주 목록이 다름 (shift가 서로 다른 주를 가리키게 된다)")
    if sale.isna().any().any():  # 구 하나가 빠진 주가 있으면 shift가 다른 간격이 된다
        raise ValueError(f"주간 매매 지수에 빈 칸 {int(sale.isna().sum().sum())}개")
    t = pd.concat({"매매_4주": sale - sale.shift(4), "매매_13주": sale - sale.shift(13), "전세_4주": jeonse - jeonse.shift(4)}, axis=1)
    t = t.stack(level=1, future_stack=True).reset_index().rename(columns={"level_1": "자치구"}).dropna(subset=["매매_4주"])
    t["공표일"] = t["주"] + pd.Timedelta(3, unit="D")
    t["4주순위"] = t.groupby("주")["매매_4주"].rank(ascending=False, method="min").astype(int)
    t["최근많이오른구"] = t["4주순위"] <= top_n
    for c in ["매매_4주", "매매_13주", "전세_4주"]:
        t[f"{c}_%"] = (np.exp(t[c]) - 1) * 100
    t["권역"] = t["자치구"].map(regions)
    if t["권역"].isna().any():
        raise ValueError(f"권역에 없는 구: {sorted(t.loc[t['권역'].isna(), '자치구'].unique())}")
    sd = supply_demand_weekly.assign(주=pd.to_datetime(supply_demand_weekly["주"]))[["권역", "주", "매매수급", "전세수급"]]
    t = t.merge(sd, on=["권역", "주"], how="left", validate="many_to_one")
    return t[COLUMNS].sort_values(["주", "4주순위"]).reset_index(drop=True)
