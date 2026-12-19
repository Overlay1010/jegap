# 보정 B를 넣은 뒤의 80% 범위 (서비스 반영용). 지금 규칙: m-4 ~ m-2월 중개거래 잔차의 8% · 92% 분위수, 구간 = 단지 × 가격대 × 흐름
# [판정 기준 — 결과를 보기 전에 고정, 2026-12-19]
#   후보: 보정한 잔차의 분위수로 만든 범위. 구간 2가지(단지 × 가격대 × 흐름 / 단지 × 가격대) × α 3가지(0.08 · 0.07 · 0.06). 흐름은 지금처럼 보정 전 잔차로 계산
#   고르기(2025-07 ~ 12): 전체 포함률 ≥ 80%, 그리고 점검 구간(기존 단지 · 1,000건 이상: 흐름 · 직전 거래 경과 · 가격대) 최저 포함률이 지금 규칙보다 0.5%p 넘게 낮지 않음 → 남은 것 중 폭이 가장 좁은 것
#   확인(2026-01 ~ 06): 포함률 ≥ 80%. 못 미치면 서비스에 넣기 전에 다시 정한다
#   공개일은 recent.published_day(서비스가 지난 판을 다시 만들 때 쓰는 방법) 그대로
# 실행: uv run python notebook/v2_5year_notebook/model/regression/v2_experiments/r12_interval.py
from itertools import product
from pathlib import Path

import numpy as np
import pandas as pd
from apt_core import merge
from apt_core.models import interval as iv
from apt_core.models import recent, regression

ROOT = Path(__file__).resolve().parents[5]
cfg = regression.load_config(ROOT / "models/regression/v2/model_config.json")
t = pd.read_parquet(ROOT / "data/v2_5year_seoul/processed/v2_trade.parquet", columns=["transaction_id", "단지일련번호", "전용면적", "계약일자", "직전거래_경과일"])
o = pd.read_parquet(ROOT / "models/regression/v2/oof_predictions.parquet").merge(t, on="transaction_id", validate="one_to_one")
o["월"], o["계약일자"] = pd.PeriodIndex(o["월"].astype(str), freq="M"), pd.to_datetime(o["계약일자"])
o["흐름"] = iv.flow_band(iv.recent_residual(o.assign(기준일=o["계약일자"]), o[o["거래유형"].ne("직거래")])["단지_최근잔차"])
o = o[o["거래유형"].eq("중개거래") & (o["월"] >= "2024-11")].reset_index(drop=True)
o["기준일"] = merge.serving_date(o["계약일자"]).to_numpy()
o["공개일"] = recent.published_day(o, cfg["recent"]["published_share"])
c = recent.correction(o, o, cfg["recent"])
b = o.assign(r=o["r"] - c, 가격대=iv.price_band(o["p"] + c, cfg["interval"]["price_band_억"]))
for d in (o, b):
    d["직전"] = np.select([d["직전거래_경과일"] <= 180, d["직전거래_경과일"] <= 365], ["180일 이하", "181~365일"], "1년 넘음 · 없음")
SEG = cfg["interval"]["segments"]


def run(d, months, seg, alpha):
    parts = []
    for m in pd.period_range(*months, freq="M"):
        x = d[d["월"].eq(m)]
        parts.append(x.join(iv.attach(x, *iv.table(d, m, seg, alpha, cfg["interval"]["window_months"]), seg)))
    x = pd.concat(parts)
    x = x.assign(포함=x["r"].between(x["lo"], x["hi"]) * 100, 폭=(np.exp(x["hi"]) - np.exp(x["lo"])) * 100, 위=(x["r"] > x["hi"]) * 100, 아래=(x["r"] < x["lo"]) * 100)
    e = x[x["단지"].eq("기존")]
    seg_ = pd.concat({k: e.groupby(k)["포함"].agg(["size", "mean"]) for k in ("흐름", "직전", "가격대")})
    seg_ = seg_[seg_["size"] >= 1000]["mean"]
    return x, {"포함률": x["포함"].mean(), "폭": x["폭"].mean(), "최저 구간": seg_.min(), "최저 이름": " ".join(seg_.idxmin()), "위로": x["위"].mean(), "아래로": x["아래"].mean()}


V, T = ("2025-07", "2025-12"), ("2026-01", "2026-06")
rows = [{"규칙": "지금 (보정 없음)", "기간": n, **run(o, w, SEG, 0.08)[1]} for n, w in (("고르기", V), ("확인", T))]
cand = {}
for seg, a in product((SEG, SEG[:2]), (0.08, 0.07, 0.06)):
    name = f"B · {' × '.join(seg)} · α {a}"
    res = run(b, V, seg, a)[1]
    cand[name] = (seg, a, res)
    rows.append({"규칙": name, "기간": "고르기", **res})
base = rows[0]["최저 구간"]
ok = {k: v for k, v in cand.items() if v[2]["포함률"] >= 80 and v[2]["최저 구간"] >= base - 0.5}
print(pd.DataFrame(rows).round(2).to_string(index=False))
if not ok:
    raise SystemExit("통과한 후보 없음")
pick = min(ok, key=lambda k: ok[k][2]["폭"])
x, res = run(b, T, *cand[pick][:2])
rows.append({"규칙": pick, "기간": "확인", **res})
print("\n고른 것:", pick, "| 확인:", {k: round(v, 2) if not isinstance(v, str) else v for k, v in res.items()}, "→", "통과" if res["포함률"] >= 80 else "미달")
for k in ("흐름", "직전", "가격대", "단지"):
    print(x.groupby(k)[["포함", "폭", "위", "아래"]].mean().join(x.groupby(k).size().rename("n")).round(1).to_string())
pd.DataFrame(rows).to_csv(Path(__file__).with_name("r12_interval.csv"), index=False, encoding="utf-8-sig")
