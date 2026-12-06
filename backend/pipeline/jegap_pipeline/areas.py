"""평형 표 · 학교 표 (웹 설계 docs/web-design.md 5-1, 2026-12-06).

평형 = 전용면적 반올림 ㎡ (모델의 '같은 면적'과 같은 규칙, 짝수 반올림). 판을 쓸 때 한 번 계산해 판마다 남긴다 —
API가 요청마다 판마다 통째로 바뀌는 거래 표로 계산하면 판을 되돌렸을 때 지도 값과 패널 값이 어긋난다.
규칙은 옮기기 전 API(_groups · complex_profile)와 같다: 12-04 판 8,018곳 전부 첫 평형 · 대표 면적 일치 (2026-12-06).
"""

from __future__ import annotations

from datetime import date, timedelta

import numpy as np
import pandas as pd


def area_rows(fair: pd.DataFrame, trades: pd.DataFrame, base_date: date) -> pd.DataFrame:
    """fair: complex_id · area_m2 · floor · fair_price · judgeable (한 판). trades: complex_id · area_m2 · cancelled · contract_date.
    반환: 평형마다 한 행 — complex_id · pyeong · area_exact · members · n1 · total · judgeable · is_default."""
    t = trades[~trades["cancelled"].astype(bool)].copy()
    t["contract_date"] = pd.to_datetime(t["contract_date"]).dt.date
    t = t[t["contract_date"] <= base_date]
    t["area_m2"] = t["area_m2"].astype(float)
    since = base_date - timedelta(days=365)
    stat = t.groupby(["complex_id", "area_m2"]).agg(
        n1=("contract_date", lambda s: int((s > since).sum())), n=("contract_date", "size"), last=("contract_date", "max")
    )
    f = fair.assign(area_m2=fair["area_m2"].astype(float))
    by_area = f.groupby(["complex_id", "area_m2"]).agg(total=("fair_price", "median"), judgeable=("judgeable", "any")).reset_index()
    a = by_area.merge(stat.reset_index(), on=["complex_id", "area_m2"], how="left")
    a[["n1", "n"]] = a[["n1", "n"]].astype(float).fillna(0).astype(int)
    a["last"] = pd.to_datetime(a["last"]).fillna(pd.Timestamp.min)
    a["pyeong"] = a["area_m2"].round().astype(int)
    a = a.sort_values(["complex_id", "area_m2"], kind="stable")
    # 대표 면적: (n1, n, last) 최대, 동률이면 작은 면적 — 안정 정렬이라 면적 오름차순이 남는다
    rep = a.sort_values(["n1", "n", "last"], ascending=False, kind="stable").groupby(["complex_id", "pyeong"]).head(1)
    g = a.groupby(["complex_id", "pyeong"]).agg(members=("area_m2", list), n1=("n1", "sum"), n=("n", "sum"), last=("last", "max")).reset_index()
    g = g.merge(rep[["complex_id", "pyeong", "area_m2", "total", "judgeable"]].rename(columns={"area_m2": "area_exact"}), on=["complex_id", "pyeong"])
    # 첫 평형: (n1, n, last, -평형) 최대 → 거래가 없으면 가장 작은 평형
    first = g.assign(neg=-g["pyeong"]).sort_values(["n1", "n", "last", "neg"], ascending=False, kind="stable").groupby("complex_id").head(1)
    g["is_default"] = g.index.isin(first.index)
    g["total"] = np.round(g["total"].to_numpy()).astype(int)
    return g[["complex_id", "pyeong", "area_exact", "members", "n1", "total", "judgeable", "is_default"]].reset_index(drop=True)


def school_rows(schools: pd.DataFrame) -> pd.DataFrame:
    """학교 표(EDSS) → serving.school. schools.compute와 같은 거르기: 가장 최근 기준연도의 초등학교, 학교명 중복 제거."""
    s = schools[schools["학교급구분"].eq("초등학교")]
    s = s[s["기준연도"].eq(s["기준연도"].max())].drop_duplicates("학교명")
    return pd.DataFrame({"name": s["학교명"], "kind": "초등학교", "lat": s["위도"].astype(float), "lon": s["경도"].astype(float),
                         "year": s["기준연도"].astype(int)}).reset_index(drop=True)  # fmt: skip
