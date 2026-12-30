"""오피스텔: 틀릴 집을 다섯 묶음으로 미리 가르기

오피스텔: 틀릴 집을 미리 가를 수 있나. 규칙(결과 전): 예상 크기 = (지난 1년 그 건물의 틀린 크기 합 + 10 × 시도 평균) ÷ (건수 + 10) × 직전 경과 묶음의 배수(고르기 기간에서 잰 평균 비율).
다섯 묶음 경계는 고르기 2023-12 ~ 2025-06의 25·50·75·90%, 확인은 2025-07 ~ 2026-11. 계약 30일이 지난 거래만 본다."""

import numpy as np
import pandas as pd

OUT = "data/snapshots/capital/2026-12/model/weak_spots"
d = pd.read_parquet(OUT + "/o.parquet")
d["ape"] = (np.exp(-d["r"]) - 1).abs() * 100
for part in ("경기인천", "서울"):
    x = d[d["모델"].eq(part)].sort_values("계약일").reset_index(drop=True)
    day = (x["계약일"] - pd.Timestamp("2020-01-01")).dt.days.to_numpy()
    cap = x.ape.clip(upper=30).to_numpy()
    s = np.zeros(len(x))
    n = np.zeros(len(x))
    for ix in x.groupby("건물").indices.values():
        c = np.r_[0, np.cumsum(cap[ix])]
        hi = np.searchsorted(day[ix], day[ix] - 30, "left")
        lo = np.searchsorted(day[ix], day[ix] - 395, "left")
        s[ix] = c[hi] - c[lo]
        n[ix] = hi - lo
    x["경과"] = pd.cut(x["직전경과일"].fillna(9999), [-1, 90, 180, 365, 730, 1e5], labels=False)
    ok = x["화면"] & ~x["통째"]
    A, B = ok & x["기간"].eq("고르기"), ok & x["기간"].eq("확인")
    avg = x[A].groupby("시도").ape.mean()
    rel = x[A].groupby("경과").ape.mean() / x[A].ape.mean()
    x["예상"] = (s + 10 * x["시도"].map(avg)) / (n + 10) * x["경과"].map(rel)
    x["묶음"] = np.digitize(x["예상"], x.loc[A, "예상"].quantile([0.25, 0.5, 0.75, 0.9])) + 1
    t = x[B]
    r = t.groupby("묶음").ape.agg(건="size", 평균="mean", 가운데="median", 안10=lambda v: (v <= 10).mean() * 100)
    r["비율"] = r["건"] / len(t) * 100
    print(part, "경과 배수", rel.round(2).tolist())
    print(r.round(1).to_string())
    print(
        "시도별 맨 뒤 묶음 비율",
        t.groupby("시도")["묶음"].apply(lambda v: (v == 5).mean()).round(2).to_dict(),
        "| 지금 비교해 주는 집",
        round(t[t["비교"]].ape.mean(), 2),
        len(t[t["비교"]]),
        "→ 그중 맨 뒤 묶음 빼면",
        round(t[t["비교"] & t["묶음"].lt(5)].ape.mean(), 2),
        len(t[t["비교"] & t["묶음"].lt(5)]),
    )
    for g, z in t[t["비교"]].groupby("시도"):
        print(
            "  ",
            g,
            round(z.ape.mean(), 2),
            "→",
            round(z[z["묶음"].lt(5)].ape.mean(), 2),
            "→ 4 · 5 빼면",
            round(z[z["묶음"].lt(4)].ape.mean(), 2),
            "남는 비율",
            round((z["묶음"].lt(5)).mean(), 2),
            round((z["묶음"].lt(4)).mean(), 2),
        )
