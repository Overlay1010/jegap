"""오피스텔: 최근 틀린 만큼 고치기

약한 집의 오차를 '최근 틀린 만큼 고치기'로 줄일 수 있나.
결과를 보기 전에 정한 규칙 (2026-12-30)
- 오피스텔(경기 · 인천 / 서울 따로): 지난 중개거래의 r = log(실제 ÷ 그때의 예측)을 구 → 건물 → 건물 · 면적 순으로 평균(무게 exp(-일수/tau), 당김 k)해 더한다. r은 ±15%로 자른다
  후보 = 언제부터 쓰나(계약 30일 뒤 / 아파트 공개 비율표) × tau 30 · 90 · 180 · 365 × 당김 배수 1 · 2 · 4 · 8  (당김 기본 구 10 · 건물 2 · 면적 1)
- 고르기 2023-12 ~ 2025-06에서 화면에 있는 집 전체 오차가 가장 낮은 하나만 확인 2025-07 ~ 2026-11로
- 통과: 두 기간 모두 0.1%p 이상 낮고, 확인 기간 건물 재추출 95% 구간이 0 아래, 비교 · 나머지 · 경기 · 인천 어느 쪽도 0.05%p 넘게 나빠지지 않음

실행: python notebook/capital_officetel/experiments/weak_spots/offi_3_recent_fix.py 경기인천  (또는 서울)"""

import json
import sys

import numpy as np
import pandas as pd
from apt_core import merge
from apt_core.models import recent

OUT = "data/snapshots/capital/2026-12/model/weak_spots"
D, part = OUT, sys.argv[1]
CFG = json.load(open("models/regression/v2/model_config.json", encoding="utf-8"))["recent"]
d = pd.read_parquet(D + "/o.parquet")
d = d[d["모델"].eq(part)].reset_index(drop=True)
d["y"] = np.log(d["㎡당"])
d["기준일"] = merge.serving_date(d["계약일"]).to_numpy()
pub = recent.published_day(d.assign(단지일련번호=d["건물"].astype(str), 전용면적=d["면적"], 계약일자=d["계약일"]), CFG["published_share"])
K = [d["구"].astype(str), d["건물"].astype(str), d["건물"].astype(str) + "|" + d["면적키"].astype(str)]
K = [pd.factorize(k)[0] for k in K]
r = d["r"].clip(-0.15, 0.15).to_numpy()
made = d["계약일"].to_numpy()
ask = np.flatnonzero(d["화면"].to_numpy() & ~d["통째"].to_numpy() & d["기간"].ne("").to_numpy())
days = d["기준일"].to_numpy()
good = ~d["통째"].to_numpy()


def fix(seen, taus, muls):
    out = {(t, m): np.zeros(len(d)) for t in taus for m in muls}
    for day in np.unique(days[ask]):
        ix = ask[days[ask] == day]
        use = np.flatnonzero((made < day) & (seen < day) & good)
        age = (day - made[use]).astype("timedelta64[D]").astype(float)
        for t in taus:
            w = np.exp(-age / t)
            a = [(np.bincount(k[use], w, k.max() + 1)[k[ix]], np.bincount(k[use], w * r[use], k.max() + 1)[k[ix]]) for k in K]
            for m in muls:
                c = 0.0
                for (n, s), b in zip(a, (10, 2, 1)):
                    c = c + (s - n * c) / (n + b * m)
                out[(t, m)][ix] = c
    return out


e = lambda p: np.abs(np.exp(p - d["y"].to_numpy()) - 1) * 100
base = e(d["p"].to_numpy())
A, B = (np.isin(np.arange(len(d)), ask) & d["기간"].eq(k).to_numpy() for k in ("고르기", "확인"))
R = []
for name, seen in (("30일 뒤", made + np.timedelta64(30, "D")), ("공개 비율표", pub.to_numpy())):
    for k, c in fix(seen, (30, 90, 180, 365), (1, 2, 4, 8)).items():
        R.append(((e(d["p"].to_numpy() + c) - base)[A].mean(), name, *k, c))
R.sort(key=lambda x: x[0])
print(part, "지금 고르기", round(base[A].mean(), 3), "확인", round(base[B].mean(), 3))
print([(round(x[0], 3), *x[1:4]) for x in R[:5]], "30일 뒤 가운데 최고", [(round(x[0], 3), *x[2:4]) for x in R if x[1] == "30일 뒤"][0])
v = e(d["p"].to_numpy() + R[0][4]) - base
x = d[B].assign(v=v[B], b=base[B])
print("확인", round(x.v.mean(), 3))
for g in (["시도"], ["비교"], ["시도", "비교"]):
    print(x.groupby(g).agg(n=("v", "size"), 전=("b", "mean"), 차이=("v", "mean")).round(3).to_string())
g = x.groupby("건물").v.agg(["sum", "size"]).to_numpy()
rng = np.random.default_rng(0)
bt = [(lambda s: s[0] / s[1])(g[rng.integers(0, len(g), len(g))].sum(0)) for _ in range(1000)]
print("95%", np.quantile(bt, [0.025, 0.975]).round(3))
