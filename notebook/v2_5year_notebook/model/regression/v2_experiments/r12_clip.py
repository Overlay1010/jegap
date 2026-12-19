# 보정 B에서 이상한 거래 한 건의 영향 제한 (서비스 반영용)
# 왜: 12-04 판을 보정 B로 다시 만들어 보니, 6.0억에 5번 거래된 집(11305-24)이 3.4억 거래 1건 때문에 예상 거래가가 -15.5% 움직였다
# [판정 기준 — 결과를 보기 전에 고정, 2026-12-19]
#   후보: 보정에 쓰는 잔차를 ±c로 자르기 (c = 0.05 · 0.10 · 0.15 · 0.20 · 자르지 않음). 설정은 서비스 값(10일 · 120일 · 당김 10 · 2 · 1) 그대로
#   고르기(2024 ~ 2025 반기 4개, 중개, 공개일 = 서비스 방법): 평균 MAPE가 가장 낮은 것. 0.01%p 안이면 더 많이 자르는 쪽
#   확인(2026 상반기): 자르지 않은 것보다 0.02%p 넘게 나빠지지 않음
# 실행: uv run python notebook/v2_5year_notebook/model/regression/v2_experiments/r12_clip.py
from pathlib import Path

import numpy as np
import pandas as pd
from apt_core import merge
from apt_core.models import recent, regression

ROOT = Path(__file__).resolve().parents[5]
cfg = regression.load_config(ROOT / "models/regression/v2/model_config.json")["recent"]
t = pd.read_parquet(ROOT / "data/v2_5year_seoul/processed/v2_trade.parquet", columns=["transaction_id", "단지일련번호", "전용면적", "계약일자"])
o = pd.read_parquet(ROOT / "models/regression/v2/oof_predictions.parquet").merge(t, on="transaction_id", validate="one_to_one")
o["월"], o["계약일자"] = o["월"].astype(str), pd.to_datetime(o["계약일자"])
o = o[o["거래유형"].eq("중개거래") & (o["월"] >= "2023-08")].reset_index(drop=True)
o = o.assign(기준일=merge.serving_date(o["계약일자"]).to_numpy(), 공개일=recent.published_day(o, cfg["published_share"]))
HALF = {"24상": ("2024-01", "2024-06"), "24하": ("2024-07", "2024-12"), "25상": ("2025-01", "2025-06"), "25하": ("2025-07", "2025-12"), "26상": ("2026-01", "2026-06")}
rows = []
for c in (0.05, 0.10, 0.15, 0.20, np.inf):
    k = recent.correction(o, o.assign(r=o["r"].clip(-c, c)), {**cfg, "clip": np.inf})
    ape = np.abs(np.exp(-(o["r"] - k)) - 1) * 100
    r = {h: ape[o["월"].between(*w)].mean() for h, w in HALF.items()}
    w = o["월"].between("2024-01", "2026-06")
    rows.append({"자르기": c, **r, "평균(24 ~ 25)": np.mean([r[h] for h in list(HALF)[:4]]), "20% 넘음 %": (ape[w] > 20).mean() * 100, "10% 넘게 움직임(건)": int((k[w].__abs__() > 0.1).sum())})
R = pd.DataFrame(rows)
R.to_csv(Path(__file__).with_name("r12_clip.csv"), index=False, encoding="utf-8-sig")
print(R.round(4).to_string(index=False))
best = R["평균(24 ~ 25)"].min()
p = R[R["평균(24 ~ 25)"] <= best + 0.01].iloc[0]
print("고른 것: ±", p["자르기"], "| 확인 26상", round(p["26상"], 4), "vs 자르지 않음", round(R.iloc[-1]["26상"], 4), "→", "통과" if p["26상"] <= R.iloc[-1]["26상"] + 0.02 else "미달")
