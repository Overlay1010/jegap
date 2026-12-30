"""수도권 오피스텔: 모델 하나로 배울까, 지역마다 따로 배울까 (노트북 02이 결과를 읽는다).

    python notebook/capital_officetel/experiments/offi_one_vs_region.py          # 끊기면 다시 돌린다. 끝난 학습은 건너뛴다

결과를 보기 전에 정한 규칙 (2026-12-28)
- 서비스처럼 달마다 두 달 앞까지의 거래로 다시 배워 그달 중개거래를 맞힌다. 입력 34개와 설정은 서울 오피스텔 모델 그대로, 난수 3개(0 · 1 · 2, 0이 서비스)
- 배우는 묶음 다섯: 하나(서울 + 경기 + 인천) · 서울 · 경기인천 · 경기 · 인천
- 잴 집: 화면에 있는 집 = 같은 건물 · 전용면적이 그 전 5년 안에 거래된 집. 재는 값은 평균 오차율(|예측 / 실제 - 1|)
- 기간: 앞 = 2025-07 ~ 12, 뒤 = 2026-01 ~ 11
- 나음 = 전체 기간에서 0.1%p 이상 낮고, 건물을 다시 뽑은 95% 구간이 0 아래이고, 난수 3개와 앞 · 뒤 기간이 모두 같은 방향
- 서울: 지금 서비스 방식(서울)이 기본이다. 하나가 '나음'일 때만 바꾼다
- 경기 · 인천: 가벼운 경기인천이 기본이다. 하나 또는 시도별(경기 · 인천)이 두 시도 가운데 한 곳에서 '나음'이고 다른 곳에서 0.05%p 넘게 나쁘지 않으면 바꾼다.
  둘 다 그러면 두 시도를 합친 오차가 낮은 쪽
- 쓸 만한가: 고른 모델이 1년 안에 같은 면적 거래가 있는 집에서 직전 거래가 그대로보다 0.5%p 이상 낮아야 한다 (서울 때와 같은 기준). 경기 · 인천을 따로 본다
"""

import sys
import time

import lightgbm as lgb
import numpy as np
import pandas as pd
from apt_core import officetel as of
from jegap_pipeline.collect import ROOT

FEAT, OUT = ROOT / "data/snapshots/capital/2026-12/features", ROOT / "data/snapshots/capital/2026-12/model/offi_one_vs_region"
SEEDS, MONTHS = [0, 1, 2], pd.period_range("2025-07", "2026-11", freq="M")
GROUPS = {"하나": ["서울", "경기", "인천"], "서울": ["서울"], "경기인천": ["경기", "인천"], "경기": ["경기"], "인천": ["인천"]}
SHOWN_DAYS = 1826  # 5년


def shown(trades: pd.DataFrame, past: pd.DataFrame) -> np.ndarray:
    """그 거래 전에 이미 화면에 있던 집인가: 같은 건물 · 전용면적의 앞선 거래가 5년 안에 있다."""
    unit = ["건물", "면적"]
    every = pd.concat([past, trades])[[*unit, "계약일"]].drop_duplicates().sort_values([*unit, "계약일"])
    every["앞"] = every.groupby(unit)["계약일"].shift()
    before = trades[[*unit, "계약일"]].merge(every, on=[*unit, "계약일"], how="left", validate="many_to_one")["앞"]
    return (trades["계약일"].reset_index(drop=True) - before).dt.days.le(SHOWN_DAYS).to_numpy()


def table() -> tuple[pd.DataFrame, pd.DataFrame]:
    """세 시도의 매매(2021-01 ~ 2026-11)와 입력 34개. 줄 번호가 같다."""
    seoul = of.read(ROOT / "data/officetel_seoul", ROOT / "data/external/boundary/seoul_dong.geojson")
    s, c = seoul["trades"].assign(시도="서울"), pd.read_parquet(FEAT / "offi_rows.parquet")
    fs, fc = of.features(s.assign(기준일=s["계약일"]), seoul), pd.read_parquet(FEAT / "offi_inputs.parquet")
    s["화면"], c["화면"] = shown(s, seoul["past"]), shown(c, pd.read_parquet(FEAT / "offi_past.parquet"))
    keep = ["시도", "구", "건물", "계약일", "거래유형", "거래금액", "면적", "면적키", "층", "㎡당", "화면"]
    t, f = pd.concat([s[keep], c[keep]], ignore_index=True), pd.concat([fs, fc], ignore_index=True)
    f["구c"] = pd.Categorical(t["구"])
    assert len(t) == len(f) and t["계약일"].max() == pd.Timestamp("2026-11-30") and len(f[of.COLS].select_dtypes("number").columns) == len(of.COLS) - 1
    return t, f


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    t, f = table()
    t.join(f[["직전경과일", "직전㎡당"]]).to_parquet(OUT / "key.parquet")
    month, ask = t["계약일"].dt.to_period("M"), t["거래유형"].eq("중개거래")
    print(t.groupby("시도").agg(거래=("층", "size"), 끝=("계약일", "max")), flush=True)
    for seed in SEEDS:
        for m in MONTHS:
            use = of.training_rows(t, m)
            for name, sido in GROUPS.items():
                path = OUT / f"{m}_{name}_{seed}.parquet"
                if path.exists():
                    continue
                t0, inside = time.time(), t["시도"].isin(sido)
                fit, q = use & inside, ask & inside & month.eq(m)
                model = lgb.LGBMRegressor(**{**of.PARAMS, "random_state": seed}).fit(f.loc[fit, of.COLS], np.log(t.loc[fit, "㎡당"]))
                p = pd.DataFrame({"row": np.flatnonzero(q), "p": model.predict(f.loc[q, of.COLS])})
                p.to_parquet(path.with_suffix(".part"))
                path.with_suffix(".part").replace(path)
                e = 100 * (np.exp(p["p"].to_numpy()) / t.loc[q, "㎡당"] - 1).abs()
                e = e[t.loc[q, "화면"]].groupby(t.loc[q, "시도"]).mean().round(2).to_dict()
                print(seed, m, name, f"학습 {fit.sum():,}", e, f"{time.time() - t0:.0f}초", flush=True)


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    main()
