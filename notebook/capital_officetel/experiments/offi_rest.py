"""1년 안에 같은 면적 거래가 없는 오피스텔(나머지 집)의 오차를 줄일 수 있나 (노트북 03 5장이 결과를 읽는다).

    python notebook/capital_officetel/experiments/offi_rest.py near      # 주변 건물에서 최근 틀린 만큼 고치기
    python notebook/capital_officetel/experiments/offi_rest.py market    # 옛 거래를 지금 시세로 옮기는 계산 고치기 (끊기면 다시 돌린다)
    python notebook/capital_officetel/experiments/offi_rest.py band      # 오래 거래가 없던 집의 80% 범위
    python notebook/capital_officetel/experiments/offi_rest.py direct    # 직거래(또는 최근 30일 거래)뿐인 집의 80% 범위
    python notebook/capital_officetel/experiments/offi_rest.py seed 0   # 노트북 03의 범위 규칙 ㉮ · ㉰를 그 난수로 (0 · 1 · 2)
    python notebook/capital_officetel/experiments/offi_rest.py seeds     # 범위를 난수 1 · 2로도 재기 위한 지난 예측 (끊기면 다시 돌린다)

결과를 보기 전에 정한 규칙 (2026-12-29)
- 서울에서 이미 탈락한 것(나머지만 배우기 · 가려서 배우기 · 주변 시세 입력 · 비슷한 건물 거래 · 섞기, o8 · o9)은 다시 하지 않는다
- near = 주변 건물에서 최근 틀린 만큼 고치기. 30 ~ 210일 전 중개거래의 r = log(실제 ÷ 예측, 그때의 예측)을 거리로 무게를 줘 평균 내고 0 쪽으로 당긴다
  후보 6개 = 거리 폭 0.3 · 1 · 3km × 당기는 힘 3 · 10건
- 잴 집: 화면에 있는 나머지 집. 통째로 넘긴 건물(명지럭스타워)은 뺀다. 고르기 2023-12 ~ 2025-06에서 가장 낮은 하나만 확인 2025-07 ~ 2026-11로 간다
- market = 구 시세(30 ~ 120일 전 거래의 가운데값)를, 거래가 적을수록 '시도 시세 + 그 구가 지난 1년 동안 시도와 벌어진 만큼'으로 당긴다(20건만큼).
  긴건물 · 긴면적 입력 6개만 바뀐다. 고르기 기간에서 0.2%p 이상 낮을 때만 확인 기간을 돌린다. 경기 · 인천만
- 통과(near · market): 두 기간 모두 0.2%p 이상 낮고, 합친 기간의 건물을 다시 뽑은 95% 구간이 0 아래이고,
  비교해 줄 집이 0.05%p 넘게 나빠지지 않는다. 경기 · 인천과 서울을 따로 본다
- band = 나머지 집의 범위에 경과 크기를 더 곱한다. 경과 = 1 ~ 2년 · 2 ~ 3년 · 3년 넘음 · 직거래나 최근 30일 거래뿐.
  크기 = 지난 12달 나머지 집의 틀린 크기 평균 ÷ 나머지 집 전체 평균, 100건만큼 1로 당김(시군구 크기와 같은 식)
- 통과(band): 두 기간 모두 네 묶음 가운데 80%에서 모자란 몫의 합이 줄고, 나머지 집 전체가 80% 이상이고,
  평균 폭이 1%p 넘게 넓어지지 않는다. 경기 · 인천과 서울을 따로 본다
- direct = 직거래나 최근 30일 거래뿐인 집만 범위에 직거래 크기를 곱한다. 두 기간의 포함률이 낮은 것(서울 69.5 · 경기 · 인천 76.4%)을 본 뒤 만든 안이다
  크기 = 지난 12달 세 시도를 합쳐 (틀린 크기 ÷ 같은 모델 · 같은 '직전' 칸 나머지 집의 평균)의 평균, 30건 또는 100건만큼 1로 당김.
  한 건물이 하루에 5건 넘게 팔린 거래(통째로 넘긴 거래)는 크기를 셀 때도 잴 때도 뺀다. 경기 · 인천은 band의 다른 세 묶음 크기를 그대로 두고 이 묶음만 바꾼다
- 통과(direct): 고르기 기간에서 80%에 가까운 당김을 고르고, 두 기간 모두 이 집들이 75% 이상이며 나머지 집 전체 평균 폭이 지금보다 1%p 넘게 넓어지지 않는다.
  난수 0 · 1 · 2의 평균으로 본다
"""

import sys

import numpy as np
import pandas as pd
from offi_one_vs_region import FEAT, GROUPS, OUT, ROOT, of, table
from offi_range import EVERY, attach, measure, residuals, scaled
from offi_tune import LONG, predict, save
from sklearn.neighbors import BallTree

PERIODS = {"고르기": ("2023-12", "2025-06"), "확인": ("2025-07", "2026-11")}
BULK, ONLY = "명지럭스타워", "직거래 · 최근뿐"


def rows() -> pd.DataFrame:
    """2022-07 ~ 2026-11 중개거래의 달별 예측(난수 0)과 자리."""
    t, f = table()
    names = pd.read_parquet(FEAT / "offi_rows.parquet", columns=["건물", "offiNm"])
    out = []
    for model in ("서울", "경기인천"):
        p = pd.concat([pd.read_parquet(OUT / f"{m}_{model}_0.parquet") for m in EVERY]).set_index("row")["p"]
        out.append(t.loc[p.index].assign(p=p, 모델=model).join(f.loc[p.index, ["위도", "경도", "직전경과일"]]))
    d = pd.concat(out).rename_axis("줄").reset_index()
    d["r"], d["월"] = np.log(d["㎡당"]) - d["p"], d["계약일"].dt.to_period("M")
    d["비교"] = d["화면"] & d["직전경과일"].le(365)
    d["통째"] = d["건물"].isin(names.loc[names["offiNm"].str.contains(BULK), "건물"])
    d["기간"] = np.select([d["월"].between(*map(pd.Period, v)) for v in PERIODS.values()], list(PERIODS), "")
    return d


def near(d: pd.DataFrame, width: float, pull: float) -> np.ndarray:
    """줄마다 더할 log 값."""
    ok = d[["위도", "경도"]].notna().all(axis=1).to_numpy()
    at, day, r, fix = np.radians(d[["위도", "경도"]].to_numpy(float)), of._days(d["계약일"]), d["r"].clip(-0.3, 0.3).to_numpy(), np.zeros(len(d))
    ref, ask = np.flatnonzero(ok), np.flatnonzero(ok & d["기간"].ne("").to_numpy() & d["화면"].to_numpy())
    for part in np.array_split(ask, max(1, len(ask) // 4000)):
        idx, km = BallTree(at[ref], metric="haversine").query_radius(at[part], 3 * width / 6371, return_distance=True)
        for i, j, a in zip(part, idx, km, strict=True):
            j = ref[j]
            w = np.exp(-a * 6371 / width) * ((day[i] - day[j] >= of.LAG) & (day[i] - day[j] <= 210))
            fix[i] = w @ r[j] / (w.sum() + pull)
    return fix


def judge(d: pd.DataFrame, new: np.ndarray, title: str) -> list[dict]:
    """new = 새 log 예측. 나머지 집과 비교해 줄 집의 평균 오차 변화(%p)와 95% 구간."""
    y, rng, out = np.log(d["㎡당"]), np.random.default_rng(0), []
    d = d.assign(전=100 * (np.exp(d["p"] - y) - 1).abs(), 뒤=100 * (np.exp(new - y) - 1).abs())
    for model, x in d[d["기간"].ne("") & d["화면"] & ~d["통째"]].groupby("모델"):
        rest = x[~x["비교"]]
        row = {"모델": model, "후보": title}
        for k in PERIODS:
            v = rest[rest["기간"].eq(k)]
            row |= {f"{k} 전": v["전"].mean(), f"{k} 차이": (v["뒤"] - v["전"]).mean()}
        g = (rest["뒤"] - rest["전"]).groupby(rest["건물"]).agg(["sum", "size"]).to_numpy(float)
        boot = [(lambda s: s[0] / s[1])(g[rng.integers(0, len(g), len(g))].sum(0)) for _ in range(1000)]
        same = x[x["비교"]]
        out.append(row | {"아래": np.quantile(boot, 0.025), "위": np.quantile(boot, 0.975), "비교해 줄 집 차이": (same["뒤"] - same["전"]).mean()})
    return out


def market(ref: pd.DataFrame, value: np.ndarray, rows: pd.DataFrame, day: np.ndarray) -> np.ndarray:
    """of._market 자리에 넣는 새 구 시세."""
    ref_day, out, ok = of._days(ref["계약일"]), np.full(len(rows), np.nan), ~np.isnan(value)
    ref_gu, gu = ref["구"].to_numpy(), rows["구"].to_numpy()
    sido = lambda v: np.array([x.split()[0] for x in v])  # noqa: E731
    ref_sido, row_sido = sido(ref_gu), sido(gu)

    def middle(k, u, back):
        k = k[np.argsort(ref_day[k], kind="stable")]
        at, v = ref_day[k], value[k]
        lo, hi = np.searchsorted(at, u - back), np.searchsorted(at, u - of.LAG, side="right")
        return np.array([np.median(v[a:b]) if b - a >= 5 else np.nan for a, b in zip(lo, hi, strict=True)]), hi - lo

    for s in np.unique(row_sido):
        days = np.unique(day[row_sido == s])
        wide, wide_year = (middle(np.flatnonzero(ok & (ref_sido == s)), days, w)[0] for w in (of.MARKET, 395))
        for g in np.unique(gu[row_sido == s]):
            q, k = np.flatnonzero(gu == g), np.flatnonzero(ok & (ref_gu == g))
            i = np.searchsorted(days, day[q])
            u, back = np.unique(i, return_inverse=True)
            (now, n), (year, _) = middle(k, days[u], of.MARKET), middle(k, days[u], 395)
            guess = wide[u] + year - wide_year[u]
            mix = np.where(np.isnan(now), guess, np.where(np.isnan(guess), now, (n * np.nan_to_num(now) + 20 * np.nan_to_num(guess)) / (n + 20)))
            out[q] = mix[back]
    return out


def retrain(period: str) -> pd.DataFrame:
    """새 구 시세로 만든 입력으로 경기인천 모델을 달마다 다시 배운다(난수 0)."""
    folder = OUT.parent / "offi_rest_market"
    folder.mkdir(exist_ok=True)
    t, f = table()
    c, past = pd.read_parquet(FEAT / "offi_rows.parquet"), pd.read_parquet(FEAT / "offi_past.parquet")
    ref = pd.concat([past, c], ignore_index=True)
    ref, at = ref[ref["거래유형"].ne("직거래")], np.flatnonzero(t["시도"].ne("서울"))
    price = f.loc[at, "기준시가㎡당"].reset_index(drop=True)
    old = of.history(c.assign(기준일=c["계약일"]), ref, price)
    assert np.allclose(old, f.loc[at, old.columns], equal_nan=True), "지금 입력과 같지 않음"
    of._market = market
    new = of.history(c.assign(기준일=c["계약일"]), ref, price)
    size = pd.DataFrame(
        {"바뀐 크기(가운데값 %)": 100 * (new / old - 1).abs().median(), "빈칸 전 %": 100 * old.isna().mean(), "빈칸 뒤 %": 100 * new.isna().mean()}
    )
    print(size.round(2), flush=True)
    f.loc[at, new.columns] = new.to_numpy()
    month, here = t["계약일"].dt.to_period("M"), t["시도"].ne("서울")
    for m in pd.period_range(*PERIODS[period], freq="M"):
        if not (path := folder / f"{m}.parquet").exists():
            ask = here & t["거래유형"].eq("중개거래") & month.eq(m)
            save(path, np.flatnonzero(ask), predict(t, f, of.training_rows(t, m) & here, ask, {}, 0))
            print(m, flush=True)
    return pd.concat([pd.read_parquet(p) for p in sorted(folder.glob("*.parquet"))])


def direct(seed: int) -> pd.DataFrame:
    d, sold = residuals(seed), pd.read_parquet(OUT / "key.parquet", columns=["건물", "계약일"])
    d = d.merge(sold.groupby(["건물", "계약일"]).size().rename("같은날").reset_index(), on=["건물", "계약일"], how="left", validate="many_to_one")
    d["경과"] = pd.cut(d["직전경과일"], [365, 730, 1095, 1e9], labels=["1 ~ 2년", "2 ~ 3년", "3년 넘음"]).astype(object).fillna(ONLY)
    d["하루에"], rest = d["같은날"].ge(5), d["화면"] & ~d["비교"]
    out = []
    for pull in (0, 30, 100):  # 0 = 지금(시군구 크기까지, 경기 · 인천은 경과 크기까지)
        age = np.ones(len(d))
        for m in d["월"].unique():
            w = d[rest & ~d["하루에"] & d["월"].between(m - 13, m - 2)].assign(크기=lambda v: v["r"].abs())
            for model in ("경기인천", "서울"):
                now, v = (rest & d["월"].eq(m) & d["모델"].eq(model)).to_numpy(), w[w["모델"].eq(model)]
                if model == "경기인천":
                    g = (v["크기"] / v["크기"].mean()).groupby(v["경과"]).agg(["sum", "size"])
                    age[now] = d.loc[now, "경과"].map((g["sum"] + 100) / (g["size"] + 100)).fillna(1.0)
                if pull:
                    one = (w["크기"] / w.groupby(["모델", "직전"])["크기"].transform("mean"))[w["경과"].eq(ONLY)]
                    age[now & d["경과"].eq(ONLY).to_numpy()] = (one.sum() + pull) / (len(one) + pull)
        for model in ("경기인천", "서울"):
            q = d["모델"].eq(model)
            for period, (a, b) in PERIODS.items():
                y = scaled(d.assign(r=d["r"] / age, 나이=age)[q], a, b)
                y = measure(y.assign(**{c: y[c] * y["나이"] for c in ("r", "lo", "hi")}))
                y = y[y["화면"] & ~y["비교"] & ~y["하루에"]]
                g = y.groupby("경과")["포함"].mean()
                out.append(
                    {"모델": model, "기간": period, "당김": pull, **g, "나머지 전체": y["포함"].mean(), "폭": y["폭"].mean(), "건수": y["경과"].eq(ONLY).sum()}
                )
    return pd.DataFrame(out).assign(난수=seed)


def seed_table(seed: int) -> pd.DataFrame:
    d, out = residuals(seed), []
    for model in ("경기인천", "서울"):
        for period, (a, b) in PERIODS.items():
            for way, run in {"㉮ 지금": lambda d, a, b: attach(d, a, b, of.SEGMENTS), "㉰ 새 범위": scaled}.items():
                y = run(d[d["모델"].eq(model)], a, b)
                y = y[y["비교"]]
                g = y.groupby("구")["포함"].agg(["mean", "size"]).query("size >= 100")["mean"]
                row = {"난수": seed, "모델": model, "기간": period, "방법": way, **y.groupby("시도")["포함"].mean(), "폭": y["폭"].mean()}
                out.append(row | {"80% 미만": (g < 80).sum(), "75% 미만": (g < 75).sum(), "가장 낮은 곳": g.min()})
    return pd.DataFrame(out)


def seeds() -> None:
    """범위 확인에 쓸 2022-07 ~ 2025-06 예측을 난수 1 · 2로도 만든다 (2025-07부터는 노트북 02이 이미 만들었다)."""
    t, f = table()
    month, deal = t["계약일"].dt.to_period("M"), t["거래유형"].eq("중개거래")
    for m in LONG:
        for name in ("서울", "경기인천"):
            here = t["시도"].isin(GROUPS[name])
            for seed in (1, 2):
                if not (path := OUT / f"{m}_{name}_{seed}.parquet").exists():
                    ask = deal & here & month.eq(m)
                    save(path, np.flatnonzero(ask), predict(t, f, of.training_rows(t, m) & here, ask, {}, seed))
        print(m, flush=True)


def band() -> pd.DataFrame:
    d, out = residuals(), []
    names = pd.read_parquet(FEAT / "offi_rows.parquet", columns=["건물", "offiNm"])
    d = d[~d["건물"].isin(names.loc[names["offiNm"].str.contains(BULK), "건물"])]
    d["경과"] = pd.cut(d["직전경과일"], [365, 730, 1095, 1e9], labels=["1 ~ 2년", "2 ~ 3년", "3년 넘음"]).astype(object).fillna(ONLY)
    for model, x in d.groupby("모델"):
        x, age = x.reset_index(drop=True), np.ones(len(x))
        rest = x["화면"] & ~x["비교"]
        for m in x["월"].unique():
            w = x[rest & x["월"].between(m - 13, m - 2)]
            g = (w["r"].abs() / w["r"].abs().mean()).groupby(w["경과"]).agg(["sum", "size"])
            now = (rest & x["월"].eq(m)).to_numpy()
            age[now] = x.loc[now, "경과"].map((g["sum"] + 100) / (g["size"] + 100)).fillna(1.0)
        for period, (a, b) in PERIODS.items():
            new = scaled(x.assign(r=x["r"] / age, 나이=age), a, b)
            new = measure(new.assign(**{c: new[c] * new["나이"] for c in ("r", "lo", "hi")}))
            for way, y in (("새 범위(시군구 크기까지)", scaled(x, a, b)), ("+ 경과 크기", new)):
                y = y[y["화면"] & ~y["비교"]]
                g = y.groupby("경과")["포함"].mean()
                total = {"모자란 몫": (80 - g).clip(lower=0).sum(), "나머지 전체": y["포함"].mean(), "폭": y["폭"].mean(), "건수": len(y)}
                out.append({"모델": model, "기간": period, "방법": way, **g, **total})
    return pd.DataFrame(out)


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    kind, where = sys.argv[1], ROOT / "data/snapshots/capital/2026-12/model"
    if kind == "seeds":
        sys.exit(seeds())
    if kind == "seed":
        kind = f"seed{sys.argv[2]}"
        res = seed_table(int(sys.argv[2]))
    elif kind == "band":
        res = band()
    elif kind == "direct":
        res = pd.concat([direct(s) for s in map(int, sys.argv[2:] or "012")])
        print(res.groupby(["모델", "기간", "당김"]).mean().round(1).to_string())
    else:
        d = rows()
        if kind == "near":
            res = pd.DataFrame([e for w in (0.3, 1.0, 3.0) for k in (3, 10) for e in judge(d, d["p"] + near(d, w, k), f"{w}km · {k}건")])
            res = res.sort_values(["모델", "고르기 차이"])
        else:
            new = retrain(sys.argv[2] if len(sys.argv) > 2 else "고르기").set_index("row")["p"]
            d = d[d["줄"].isin(new.index) & d["모델"].eq("경기인천")]
            res = pd.DataFrame(judge(d, d["줄"].map(new), "구 시세 당기기"))
    res.to_csv(where / f"offi_rest_{kind}.csv", index=False)
    print(res.round(2).to_string())
