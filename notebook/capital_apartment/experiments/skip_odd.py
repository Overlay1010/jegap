"""직전 거래가 이상하게 싸면 건너뛰고 그 전 거래를 쓰기 (노트북 11이 결과를 읽는다).

    python notebook/capital_apartment/experiments/skip_odd.py          # 끊기면 다시 돌린다. 끝난 학습은 건너뛴다

까닭: 시세 11억인 한솔마을 6단지에 5억 9,600만 원 거래가 있은 뒤, 이 값이 '직전 거래가' 입력이 되어 다음 거래들을 15 ~ 30% 낮게 예측했다 (노트북 10).

결과를 보기 전에 정한 규칙 (2026-12-28)
- 이상한 거래 = 그 거래 때 이미 알 수 있던 직전 3건 중위가(구 지수로 그날에 맞춤)의 70% 미만. 견줄 기준으로 80% 미만도 본다
- 직전 거래가 이상하면 이상하지 않은 마지막 거래로 직전거래 입력 6개를 다시 만든다(누적거래수는 그대로). 배울 때와 예측할 때, 서울 · 경기 · 인천 모두 같게
- '걸린 거래' = 이렇게 입력이 바뀐 거래. 재는 거래는 경기 + 인천 중개거래의 평균 오차율
1. 고르기 (2025년 상 · 하반기, tune_capital과 같은 방식, 난수 42): 두 기준 가운데 전체 오차가 낮은 쪽.
   걸린 거래의 오차가 두 기간 모두 줄고 전체가 0.03%p 넘게 나빠지지 않아야 2로 간다
2. 판정 (2026-07 ~ 11, 매달 다시 배우기 + 최근 거래 보정, 난수 3개): 걸린 거래의 오차가 평균 1%p 이상 줄고 난수 3개 모두 줄며,
   전체가 0.03%p, 분당 · 과천이 0.05%p 넘게 나빠지지 않으면 쓴다
"""

import sys
import time

import lightgbm as lgb
import numpy as np
import pandas as pd
from apt_core.features import last_trade
from jegap_pipeline.collect import WORK
from one_vs_region import CONFIG, ROOT, SEEDS, table
from one_vs_seoul_monthly import END, MONTHS, seoul
from tune_capital import FOLDS

SNAP = ROOT / "data/snapshots/capital/2026-12"
OUT = SNAP / "model/skip_odd"
CUTS = [0.7, 0.8]
COLS = [c for c in last_trade.COLUMNS if c != "동일면적_누적거래수"]


def weekly(gus: pd.DataFrame) -> pd.DataFrame:
    """경기 · 인천 구 주간 지수. 노트북 02의 chained_index와 같다: 구 지수가 시작되기 전은 위 지역 지수를 겹치는 첫 주에 맞춰 잇는다."""
    d = pd.read_parquet(SNAP / "rone/T244183132827305.parquet")
    wide, out = d.pivot(index="주", columns="경로", values="값").sort_index(), []
    for sido, gu in gus.itertuples(index=False):
        path = next((p for p in wide.columns if p.startswith(sido) and p.endswith(">" + gu.replace(" ", ">"))), None)
        s, parts = (wide[path].copy(), path.split(">")[:-1]) if path else (pd.Series(np.nan, index=wide.index), [sido])
        while s.isna().any() and parts:
            up = wide[">".join(parts)]
            both = s.notna() & up.notna()
            s, parts = s.fillna(up * (s[both].iloc[0] / up[both].iloc[0] if both.any() else 1.0)), parts[:-1]
        out.append(pd.DataFrame({"자치구": gu, "주": s.index, "지수": s.to_numpy()}))
    return pd.concat(out, ignore_index=True)


def skip(key: pd.DataFrame, x: np.ndarray, cut: float) -> tuple[np.ndarray, np.ndarray]:
    """(직전거래 입력을 다시 만든 x, 바뀐 줄)."""
    at = {c: CONFIG["features"].index(c) for c in [*COLS, "층"]}
    x, changed = x.copy(), np.zeros(len(key), bool)
    index_seoul = pd.read_csv(WORK / "2026-12-04/data/external/rone_weekly/apt_sale_index_weekly_gu.csv", dtype={"주": str})
    for in_seoul in (True, False):
        rows = np.flatnonzero(key["시도"].eq("서울").to_numpy() == in_seoul)
        d = key.iloc[rows].assign(층=x[rows, at["층"]], 해제여부="").reset_index(drop=True)
        d = d.assign(계약년도=d["계약일자"].dt.year, 계약월=d["계약일자"].dt.month, 계약일=d["계약일자"].dt.day)
        wk = index_seoul if in_seoul else weekly(d[["시도", "시군구명"]].drop_duplicates())
        usual = x[rows, at["직전3건중위_동일면적"]] * np.exp(np.nan_to_num(x[rows, at["직전거래후_구지수변화"]]))
        odd = d["거래금액"].to_numpy(float) < cut * usual
        # 이상한 거래가 없는 단지 · 면적은 바뀔 것이 없다
        near = pd.Series(odd).groupby([d["단지일련번호"], d["전용면적"].astype(float).round(0)]).transform("any").to_numpy()
        rows, d, odd = rows[near], d[near].reset_index(drop=True), odd[near]
        before, after = (last_trade.compute(d, last_trade.build_reference(t), wk) for t in (d, d[~odd]))
        now = before["직전거래가_동일면적"].notna().to_numpy()
        exact = [c for c in COLS if c != "직전3건중위_동일면적"]  # 중위는 이 표에 없는 2021-07 앞 거래까지 쓴 값이라 3%쯤 다르다
        same = np.isclose(before.loc[now, exact].to_numpy(float), x[np.ix_(rows[now], [at[c] for c in exact])], rtol=1e-4, equal_nan=True).all(axis=1).mean()
        moved = (before["직전거래_경과일"].ne(after["직전거래_경과일"]) | before["직전거래가_동일면적"].ne(after["직전거래가_동일면적"])).to_numpy()
        hit = moved & now & after["직전거래가_동일면적"].notna().to_numpy()
        name = "서울" if in_seoul else "경기 · 인천"
        print(name, cut, f"이상한 거래 {odd.sum():,} · 걸린 거래 {hit.sum():,} · 지금 입력을 다시 만들어 같은 비율 {100 * same:.2f}%", flush=True)
        assert same > 0.999
        x[np.ix_(rows[hit], [at[c] for c in COLS])] = after.loc[hit, COLS].to_numpy(np.float32)
        changed[rows[hit]] = True
    return x, changed


def fit_predict(path, x, y, fit, ask, seed: int, extra: dict) -> None:
    if path.exists():
        return
    t0 = time.time()
    params = {k: v for k, v in CONFIG["params"].items() if k not in ("n_estimators", "random_state")}
    params |= {"objective": "regression", "n_jobs": 4, "seed": seed} | extra
    cat = [CONFIG["features"].index(c) for c in CONFIG["categorical"]]
    data = lgb.Dataset(x[fit], y[fit], categorical_feature=cat, params={"verbose": -1} | extra)
    booster = lgb.train(params, data, CONFIG["params"]["n_estimators"])
    pd.DataFrame({"row": np.flatnonzero(ask), "예측": np.exp(booster.predict(x[ask], num_threads=4))}).to_parquet(path.with_suffix(".part"))
    path.with_suffix(".part").replace(path)
    print(path.stem, f"{time.time() - t0:.0f}초", flush=True)


def choose() -> float | None:
    """1. 고르기."""
    key, x = table("2025-12-31")
    y, day, near = np.log(key["거래금액"].to_numpy(float)), key["계약일자"], key["시도"].ne("서울") & key["거래유형"].eq("중개거래")
    rows = []
    for cut in CUTS:
        new, changed = skip(key, x, cut)
        for fold, (start, end) in FOLDS.items():
            path = OUT / f"{fold}_{cut}_42.parquet"
            fit_predict(path, new, y, day.lt(start).to_numpy(), day.between(start, end).to_numpy(), 42, {"feature_pre_filter": False})
            p = pd.read_parquet(path).set_index("row")["예측"]
            p0 = pd.read_parquet(SNAP / f"model/tune/{fold}_지금_42.parquet").set_index("row")["2080"]
            keep = p.index[near.loc[p.index]]
            e, e0 = (100 * (v.loc[keep] / key.loc[keep, "거래금액"] - 1).abs() for v in (p, p0))
            h = changed[keep]
            rows.append([cut, fold, h.sum(), e0.mean(), e.mean(), e0[h].mean(), e[h].mean()])
    r = pd.DataFrame(rows, columns=["기준", "기간", "걸린 건수", "전체 지금", "전체 건너뜀", "걸린 지금", "걸린 건너뜀"])
    r.to_csv(OUT / "choose.csv", index=False, encoding="utf-8-sig")
    print(r.round(3).to_string(index=False), flush=True)
    g = r.groupby("기준")
    cut = g["전체 건너뜀"].mean().idxmin()
    best = r[r["기준"].eq(cut)]
    ok = (best["걸린 건너뜀"] < best["걸린 지금"]).all() and best["전체 건너뜀"].mean() - best["전체 지금"].mean() <= 0.03
    print("고른 기준", cut, "→ 판정으로" if ok else "→ 멈춤", flush=True)
    return cut if ok else None


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    if (cut := choose()) is None:
        return
    key, x = table(END, seoul())
    x, changed = skip(key, x, cut)
    key.assign(걸림=changed).to_parquet(OUT / "key.parquet")
    y, month = np.log(key["거래금액"].to_numpy(float)), key["계약일자"].dt.to_period("M")
    for seed in SEEDS:
        for m in MONTHS:
            fit_predict(OUT / f"{m}_{seed}.parquet", x, y, month.le(m - 2).to_numpy(), month.eq(m).to_numpy(), seed, {})


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    main()
