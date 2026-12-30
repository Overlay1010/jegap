"""노트북 03 · 04가 만들어 두고 시험하지 않은 칸 4개를 경기 · 인천 아파트 모델에 넣으면 나아지나.

    python notebook/capital_apartment/experiments/new_columns.py          # 끊기면 다시 돌린다. 끝난 학습은 건너뛴다

- 서울사람: 서울사람매입_비중_3m (시군구 × 달, 노트북 03). 서울 거래에는 빈칸
- 건물: 단지_세대수(여러 필지를 합친 값) · 선도지구_발표이후 (노트북 04) · 승강기_비상포함_100세대(비상용까지 더한 값, 서울도 같은 식)
- 모두: 위 넷

규칙 · 기간 · 난수 · '지금' 모델은 area_inputs.py와 같다 (2026-12-30, 결과를 보기 전에 정함):
평균 0.05%p 이상 낮고, 세 묶음 중 두 묶음 이상 낮고, 난수 2개가 같은 방향인 것 중 가장 낮은 하나만 확인 기간으로 간다
"""

import sys
import time

import lightgbm as lgb
import numpy as np
import pandas as pd
from apt_core.features import complex as cx
from area_inputs import OUT, PICK, load
from one_vs_region import CONFIG, FEAT, ROOT

SIDE, BUILD = ["서울사람매입_비중_3m"], ["단지_세대수", "선도지구_발표이후", "승강기_비상포함_100세대"]
SETS = {"서울사람": SIDE, "건물": BUILD, "새칸모두": SIDE + BUILD}


def lifts(title: pd.DataFrame) -> pd.Series:
    """지번 → 100세대당 승강기 (일반 + 비상용). apt_core의 승강기_100세대와 같은 식에 비상용만 더한다."""
    d = title[["sigunguCd", "bjdongCd", "bun", "ji", "hhldCnt", "rideUseElvtCnt", "emgenUseElvtCnt"]].dropna(subset=["bun"]).copy()
    d["lot"] = cx._lot_key(d)
    n = d[["hhldCnt", "rideUseElvtCnt", "emgenUseElvtCnt"]].apply(pd.to_numeric, errors="coerce").fillna(0)
    g = n[n["hhldCnt"].gt(0)].groupby(d["lot"]).sum()
    both = g["rideUseElvtCnt"] + g["emgenUseElvtCnt"]
    return (both / g["hhldCnt"] * 100).where(both > 0)


def columns(k: pd.DataFrame, x: pd.DataFrame) -> pd.DataFrame:
    """k(집 · 계약일 · 시도 · 시군구명)와 줄이 같은 새 칸 4개."""
    t = pd.read_parquet(FEAT / "apt_trade_features.parquet", columns=["단지일련번호", "계약일자", "해제여부", "lot"])
    b = pd.read_parquet(FEAT / "apt_trade_building.parquet", columns=["단지_세대수", "선도지구_발표이후"])
    keep = (t["계약일자"].le("2026-11-30") & t["해제여부"].ne("O")).to_numpy()
    t, b = t[keep].reset_index(drop=True), b[keep].reset_index(drop=True)
    seoul = k["시도"].eq("서울").to_numpy()
    n = seoul.sum()
    assert seoul[:n].all() and (k["집"].to_numpy()[n:] == t["단지일련번호"].astype(str).to_numpy()).all()
    r = pd.read_parquet(FEAT / "region_month.parquet", columns=["기준월", "자치구", "시도", *SIDE])
    out = k[["시도", "시군구명"]].assign(기준월=k["계약일"].dt.strftime("%Y-%m")).merge(
        r, left_on=["시도", "시군구명", "기준월"], right_on=["시도", "자치구", "기준월"], how="left", validate="many_to_one"
    )[SIDE]
    out["단지_세대수"] = np.r_[x["세대수"].to_numpy()[:n], b["단지_세대수"].to_numpy(float)]
    out["선도지구_발표이후"] = np.r_[np.zeros(n), b["선도지구_발표이후"].to_numpy(float)]
    lot = pd.read_parquet(ROOT / "data/v2_5year_seoul/processed/complex_attributes_v2.parquet").set_index("단지일련번호")["lot"]
    lot.index = lot.index.astype(str)
    snap = FEAT.parent
    title = pd.concat([pd.read_parquet(p) for p in sorted((snap / "title").glob("*.parquet"))], ignore_index=True)
    old = lifts(pd.read_parquet(ROOT / "data/external/building_register_title_seoul_20261022.parquet"))
    out["승강기_비상포함_100세대"] = np.r_[k["집"][:n].map(lot).map(old).to_numpy(float), t["lot"].map(lifts(title)).to_numpy(float)]
    return out.astype(np.float32)


def main() -> None:
    k, x = load("경기인천아파트")
    new = columns(k, x)
    print("채워진 비율(%)\n", (new.notna().groupby(k["시도"]).mean() * 100).round(1).to_string(), flush=True)
    print("지금 승강기 칸(%)", (x["승강기_100세대"].notna().groupby(k["시도"]).mean() * 100).round(1).to_dict(), flush=True)
    month, base = k["계약일"].dt.to_period("M"), CONFIG["features"]
    new.assign(집=k["집"], 월=month.astype(str)).loc[k["잴"].to_numpy() & month.ge(pd.Period("2024-01")).to_numpy()].to_parquet(OUT / "new_columns.parquet")
    x = pd.concat([x, new], axis=1)
    par = {**CONFIG["params"], "categorical_feature": [base.index(c) for c in CONFIG["categorical"]], "n_jobs": 4}
    for part, (lo, hi) in PICK.items():
        use = month.lt(pd.Period(lo) - 1).to_numpy()
        ask = (k["잴"] & month.between(pd.Period(lo), pd.Period(hi))).to_numpy()
        for seed in (42, 101):
            for s, extra in SETS.items():
                path = OUT / f"경기인천아파트_{part}_{s}_{seed}.parquet"
                if path.exists():
                    continue
                t0 = time.time()
                fit = lgb.LGBMRegressor(**{**par, "random_state": seed}).fit(x.loc[use, base + extra], k.loc[use, "y"])
                p = pd.DataFrame({"row": np.flatnonzero(ask), "p": fit.predict(x.loc[ask, base + extra])})
                p.to_parquet(path)
                print(part, seed, s, f"{100 * (np.exp(p['p'].to_numpy() - k.loc[ask, 'y']) - 1).abs().mean():.3f}", f"{time.time() - t0:.0f}초", flush=True)


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    main()
