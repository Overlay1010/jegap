"""모델 다시 만들기: 고르기 실행.  python o9_run.py <입력> <모델>  → work/officetel04/o9_<입력>_<모델>.npz (묶음마다 시드 × 중개거래의 log 예측)

[판정 기준 — 결과를 보기 전에 고정, 2026-12-21]
  잴 집: 거래 전에 이미 화면에 있던 집(같은 건물 · 전용면적이 그 전 5년 안에 거래됨)의 중개거래
  고르기(2024상 · 2024하 · 2025상, 시드 4개): 입력은 하나씩 쌓으며 바로 앞 단계보다 평균 0.05%p 이상 낮고 · 2묶음 이상에서 낮고 · 시드 표준오차 2배를 넘으면 남긴다. 나머지 집이 0.2%p 이상 낮아지고 비교해 줄 집이 0.03%p 넘게 나빠지지 않아도 남긴다
  모델 섞기도 같은 기준(LightGBM 하나보다)
  채택: 검증(2025-07 ~ 12)에서 지금 모델과의 차이가 건물 재추출 95% 구간에서 0 아래, 시험(2026-01 ~ 06)에서도 낮음, 비교해 줄 집과 나머지 둘 다 나빠지지 않음. 시험 기간은 이미 여러 번 봤다(처음 보는 자료가 아님)
"""

import sys

import catboost as cb
import xgboost as xgb
from o8_lib import *

LONG = [c for c in COLS if c in {*LAST, *SEEN, "건물180건수", "건물365건수", "같은면적1년건수"}]
PAST = [c + "_긴" if c in LONG else c for c in COLS]
SETS = {"지금": COLS, "과거": PAST}
SETS["이력"] = PAST + ["긴건물_기준시가", "긴건물_㎡당", "긴건물_무게", "긴면적_기준시가", "긴면적_㎡당", "긴면적_무게"]
SETS["이력만"] = COLS + SETS["이력"][len(PAST) :]  # 지금 28칸은 그대로 두고 이력 6칸만
SETS["여러폭"] = SETS["이력"] + [f"{k}_{c}" for k in ("짧은건물", "넓은건물", "좁은건물") for c in ("기준시가", "㎡당")]
SETS["임대이력"] = SETS["이력"] + ["긴임대_㎡당", "긴임대_무게", "긴면적임대_㎡당"]
SETS["닮은"] = SETS["이력"] + ["닮은_기준시가", "닮은_㎡당", "닮은_무게"]
SETS["직거래"] = SETS["닮은"] + ["직거래㎡당", "직거래경과일"]

WAYS = {  # LightGBM을 다르게 (학습 2021-01부터)
    "직선잎": dict(linear_tree=True, linear_lambda=1.0, num_leaves=31),
    "무작위": dict(extra_trees=True, n_estimators=1500),
    "천천히": dict(learning_rate=0.015, n_estimators=2000, num_leaves=63),
}


def data9():
    d = load().join(pd.read_parquet("o9_feat.parquet"))
    return d.assign(**{"전세㎡당": d["전세㎡당_고침"]})


def train9(model, tr, cols, seed):
    """학습 → 예측 함수 (log ㎡당)"""
    y = np.log(tr["㎡당"])
    if model == "lgb최근":  # 2년 전 거래는 절반만 반영
        w = 0.5 ** ((tr["계약일"].max() - tr["계약일"]).dt.days / 730)
        g = lgb.LGBMRegressor(**PAR8, deterministic=True, force_row_wise=True, random_state=seed).fit(tr[cols], y, sample_weight=w / w.mean())
        return lambda x: g.predict(x[cols])
    if model.startswith("lgb20"):  # 학습 시작 해만 다르다
        model = "lgb"
    if model in WAYS:
        g = lgb.LGBMRegressor(**{**PAR8, **WAYS[model]}, deterministic=True, force_row_wise=True, random_state=seed).fit(tr[cols], y)
        return lambda x: g.predict(x[cols])
    if model == "lgb":
        g = lgb.LGBMRegressor(**PAR8, deterministic=True, force_row_wise=True, random_state=seed).fit(tr[cols], y)
        return lambda x: g.predict(x[cols])
    if model == "xgb":
        g = xgb.XGBRegressor(
            objective="reg:pseudohubererror", huber_slope=0.15, n_estimators=900, learning_rate=0.03, max_depth=9, min_child_weight=5, subsample=0.8,
            colsample_bytree=0.6, reg_lambda=5, enable_categorical=True, tree_method="hist", base_score=float(y.median()), n_jobs=4, random_state=seed,
        ).fit(tr[cols], y)  # fmt: skip
        return lambda x: g.predict(x[cols])
    mid = y.median()
    s = lambda x: x[cols].assign(구c=x["구c"].astype(str))  # noqa: E731
    g = cb.CatBoostRegressor(
        loss_function="Huber:delta=0.15", iterations=1000, learning_rate=0.08, depth=8, l2_leaf_reg=5, boosting_type="Plain", cat_features=["구c"], thread_count=4,
        random_seed=seed, verbose=0, allow_writing_files=False,
    ).fit(s(tr), y - mid)  # fmt: skip — Huber는 0에서 출발해 가운데로 맞춰 주지 않으면 덜 배운다
    return lambda x: g.predict(s(x)) + mid


def use9(d, end, start="2021-07-01"):
    if start < "2021":
        o = pd.read_parquet("o9_old.parquet")
        d = pd.concat([o.assign(구c=pd.Categorical(o["구c"], categories=d["구c"].cat.categories)), d], ignore_index=True)
    return d[d["거래유형"].ne("직거래") & (d["계약일"] >= start) & (d["계약일"] < end)]


if __name__ == "__main__":
    name, model = sys.argv[1:3]
    seeds = range(int(sys.argv[3]) if len(sys.argv) > 3 else 4)
    d, out = data9(), []
    for a, b in FOLDS:
        tr, te = use9(d, a, f"{model[3:]}-01-01" if model.startswith("lgb20") else "2021-01-01" if model in ("cat", "xgb", *WAYS) else "2021-07-01"), d[d["중개"] & d["계약일"].between(a, b)]
        out.append(np.stack([train9(model, tr, SETS[name], s)(te) for s in seeds]))
    np.savez(f"o9_{name}_{model}.npz", *out)
    print(name, model, "끝")
