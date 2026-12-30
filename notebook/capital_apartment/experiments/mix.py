"""경기 · 인천 아파트: 입력 201칸을 묶음별로 점검하고, 잘게 나눈 모델 · 난수 평균 · 딥러닝을 합쳐 본다 (노트북 14가 읽는다).

    python notebook/capital_apartment/experiments/mix.py data       # 딥러닝이 읽을 자료 (work/exp14/data.npz)
    python notebook/capital_apartment/experiments/mix.py base       # 지금 모델 × 난수 3개
    python notebook/capital_apartment/experiments/mix.py groups     # 입력 묶음을 하나씩 뺀 모델 × 난수 42 (끊기면 다시 돌린다)
    python notebook/capital_apartment/experiments/mix.py groups2    # 통과 후보와 모두 뺀 것을 난수 101까지
    python notebook/capital_apartment/experiments/mix.py leaves     # 잎 288 · 최소 100건 × 난수 3개
    work/dl_venv/Scripts/python notebook/capital_apartment/experiments/mix_tabm.py   # 딥러닝 (그래픽 카드, 한 번에 하나)
    python notebook/capital_apartment/experiments/mix.py judge
    python notebook/capital_apartment/experiments/mix.py detail     # 노트북이 읽을 표: 입력이 찬 정도 · 묶음 · 난수 · 시도 · 단지 구간
    python notebook/capital_apartment/experiments/mix.py final      # 4번 규칙: 지금 · 잎288을 2026년으로 배우고 판정

결과를 보기 전에 정한 규칙 (2026-12-30)
- 배우는 거래는 서울 + 경기 + 인천, 재는 거래는 경기 + 인천 중개거래의 평균 오차율
- **최근 거래 보정까지 한 뒤**(서비스와 같음)로 판정하고 보정 전도 함께 적는다
- 고르기 = 2024상 · 2024하 · 2025상. 시작 두 달 전까지의 거래로 한 번 배우고, 한 달 앞부터 예측해 그 달은 보정에 쓸 잔차로만 쓴다
- 확인 = 2025하 · 2026상 · 2026-07 ~ 11. 고르기를 통과한 것 하나만 난수 3개로 간다

1. 입력 묶음 16개를 하나씩 뺀다
   - 난수 42에서 평균 0.02%p 이상 낮아지고 세 묶음 중 두 묶음 이상 낮으면 '방해 후보'(많아야 4개, 큰 것부터)
   - 후보마다, 그리고 후보를 모두 뺀 것을 난수 101로 더 배운다
   - 통과: 난수 둘의 평균이 0.05%p 이상 낮고, 세 묶음 중 두 묶음 이상 낮고, 난수 둘이 같은 방향. 가장 낮은 하나만 확인으로
2. 합치기 후보 (섞는 비중은 반반으로 고정, log 값의 평균)
   ① 지금 × 난수 3개 평균 ② 잎288 × 난수 3개 평균 ③ ①과 ② 반반 ④ 딥러닝 × 난수 2개 평균 ⑤ ①과 ④ 반반 ⑥ ②와 ④ 반반
   - 견줄 것은 지금 서비스 = 지금 모델 난수 하나(셋의 오차 평균)
   - 통과: 평균 0.1%p 이상 낮고, 세 묶음 모두 낮고, 1년 안 거래가 없는 집이 0.1%p 넘게 나빠지지 않음. 가장 낮은 하나만 확인으로
   - 딥러닝이 든 후보는 딥러닝 없는 가장 나은 후보보다 0.05%p 이상 더 낮아야 고른다 (매달 그래픽 카드 학습과 서버 PyTorch가 필요하다)
3. 확인 통과: 난수 3개로 0.05%p(1) · 0.1%p(2) 이상 낮고, 단지를 다시 뽑은 95% 구간이 0 아래이고, 세 묶음 모두 나빠지지 않는다
4. 마지막 확인 (2026-12-30, 1 ~ 3의 결과를 본 뒤 · 2026년 결과를 보기 전에 사용자와 정함)
   - 1 ~ 3에서 통과한 것은 없었다. 다만 잎288은 두 번의 시험에서 꾸준히 나았고(0.057 · 0.063%p) 설정값만 바꾸면 된다
   - 그래서 이 설정으로 본 적 없는 2026상 · 2026하(7 ~ 11월)로 한 번만 더 본다
   - 하나만 배우는 것끼리 견준다: 잎288 난수 하나 대 지금 난수 하나 (난수 42 · 101 · 202, 최근 거래 보정 뒤)
   - 통과: ① 두 기간 모두 낮고 ② 평균 0.05%p 이상 낮으며 난수 셋 모두 낮고 ③ 경기 · 인천 어느 쪽도 나빠지지 않는다. 떨어지면 이 설정은 접는다
   - 통과해도 서버에서 배우는 시간과 메모리를 재고 나서 넣는다
딥러닝 설정은 서울에서 고른 것 그대로(notebook/seoul_apartment/.../r13_tabm.py의 기본, 12회)
"""

import json
import sys
import time

import lightgbm as lgb
import numpy as np
import pandas as pd
from apt_core import merge
from apt_core.models import recent
from area_inputs import load
from one_vs_region import CONFIG, FEAT, ROOT

OUT, WORK = ROOT / "data/snapshots/capital/2026-12/model/mix", ROOT / "work/exp14"
PICK = {"2024상": ("2024-01", "2024-06"), "2024하": ("2024-07", "2024-12"), "2025상": ("2025-01", "2025-06")}
CHECK = {"2025하": ("2025-07", "2025-12"), "2026상": ("2026-01", "2026-06"), "2026하": ("2026-07", "2026-11")}
FOLDS, SEEDS = PICK | CHECK, (42, 101, 202)
ALL = CONFIG["features"]


def between(a: str, b: str) -> list[str]:
    return ALL[ALL.index(a) : ALL.index(b) + 1]


GROUPS = {
    "시점": ["경과월", "월_sin", "월_cos"],
    "좌표": ["위도", "경도"],
    "구시세": between("구_확정월_중위가격", "서울_확정월_가격변화율"),
    "전월세": between("전세평당가_확정월", "월세비중_확정6개월"),
    "금리": between("기준금리_전월", "전세대출금리_6개월변화_최근공표"),
    "역점포일자리": between("역세권거리_m", "주요일자리거리_m"),
    "학교": between("최근접초_거리_m", "반경1km_초등순전입률"),
    "학원": between("반경500m_입시교과학원수", "최근접3대학원가_거리_m"),
    "단지공시": between("예상가격_단지만", "공시_전년대비"),
    "재건축": between("재건축_단계", "재건축_조합설립이후"),
    "건물": between("동수", "공시_호수_최근"),
    "수급심리지수": between("매매수급지수_lag2", "CCSI_diff3m"),
    "정책": between("투기과열지구_계약일", "고가주택_주담대금지_해당") + between("투기과열지구", "고가15억초과_비중"),
    "공급": between("인허가아파트_서울_6m", "공공분양세대_12m_서울") + between("분양공고세대_3m_재고천호당", "준공후미분양_구_재고천호당"),
    "인구이동": between("인구_3m증감률", "서울_외지인매입_비중_3m"),
    "직전거래": between("직전거래가_동일면적", "직전거래가_시세보정"),
}
KEPT = ["전용면적", "층", "연식", "거래유형", "토지임대부아파트여부"]  # 집 자체의 칸은 빼 보지 않는다
assert sorted(sum(GROUPS.values(), KEPT)) == sorted(ALL)


def rows(k: pd.DataFrame, part: str) -> tuple[np.ndarray, np.ndarray]:
    """배울 거래 · 예측할 거래(한 달 앞부터)."""
    month, (lo, hi) = k["계약일"].dt.to_period("M"), FOLDS[part]
    return month.lt(pd.Period(lo) - 1).to_numpy(), (k["잴"] & month.between(pd.Period(lo) - 1, pd.Period(hi))).to_numpy()


def fit(k, x, name: str, parts, seeds, drop=(), **params) -> None:
    cols = [c for c in ALL if c not in set(drop)]
    par = {**CONFIG["params"], **params, "categorical_feature": [cols.index(c) for c in CONFIG["categorical"]], "n_jobs": 4}
    for part in parts:
        use, ask = rows(k, part)
        for seed in seeds:
            path = OUT / f"{part}_{name}_{seed}.parquet"
            if path.exists():
                continue
            t0 = time.time()
            m = lgb.LGBMRegressor(**{**par, "random_state": seed}).fit(x.loc[use, cols], k.loc[use, "y"])
            pd.DataFrame({"row": np.flatnonzero(ask), "p": m.predict(x.loc[ask, cols])}).to_parquet(path)
            print(part, name, seed, f"학습 {use.sum():,}", f"{time.time() - t0:.0f}초", flush=True)


def key() -> pd.DataFrame:
    """잴 거래의 열쇠. 배울 때와 같은 줄 번호(index)."""
    path = OUT / "key.parquet"
    if not path.exists():
        k, _ = load("경기인천아파트")
        k.assign(거래유형=k["거래유형"].astype(str)).to_parquet(path)
    return pd.read_parquet(path)


def ape(k: pd.DataFrame, part: str, p: np.ndarray, fix: bool = True) -> pd.Series:
    """part의 예측 p(log, 한 달 앞부터) → 본 기간 거래의 오차율(%). fix = 최근 거래 보정."""
    _, ask = rows(k, part)
    d = k[ask].rename(columns={"집": "단지일련번호", "계약일": "계약일자"})
    d = d.assign(r=d["y"] - p, 기준일=merge.serving_date(d["계약일자"]).to_numpy())
    if fix:
        d["공개일"] = recent.published_day(d, CONFIG["recent"]["published_share"])
        d["r"] -= recent.correction(d, d, CONFIG["recent"])
    e = 100 * (np.exp(-d["r"]) - 1).abs()
    return e[d["계약일자"].dt.to_period("M").ge(pd.Period(FOLDS[part][0]))]


def pred(part: str, name: str, seed: int) -> np.ndarray:
    return pd.read_parquet(OUT / f"{part}_{name}_{seed}.parquet")["p"].to_numpy()


def group_table(k: pd.DataFrame, names, seeds, fix=True) -> pd.DataFrame:
    """묶음을 뺐을 때 오차가 달라진 만큼(%p, −가 나아짐). 줄 = 묶음, 칸 = 기간 × 난수."""
    out = {}
    for part in PICK:
        for s in seeds:
            now = ape(k, part, pred(part, "지금", s), fix).mean()
            for n in names:
                out[part, s, n] = ape(k, part, pred(part, f"뺌_{n}", s), fix).mean() - now
    return pd.Series(out).unstack([0, 1])


def suspects(k: pd.DataFrame) -> list[str]:
    t = group_table(k, GROUPS, (42,))
    ok = t[t.mean(axis=1).le(-0.02) & t.lt(0).sum(axis=1).ge(2)]
    return ok.mean(axis=1).sort_values().index[:4].tolist()


def mixes(part: str) -> dict:
    now = [pred(part, "지금", s) for s in SEEDS]
    leaf = np.mean([pred(part, "잎288", s) for s in SEEDS], axis=0)
    out = {"① 지금 3개": np.mean(now, axis=0), "② 잎288 3개": leaf}
    out["③ 지금 + 잎288"] = (out["① 지금 3개"] + leaf) / 2
    if all((OUT / f"{part}_딥러닝_{s}.parquet").exists() for s in (0, 1)):
        deep = np.mean([pred(part, "딥러닝", s) for s in (0, 1)], axis=0)
        out |= {"④ 딥러닝 2개": deep, "⑤ 지금 + 딥러닝": (out["① 지금 3개"] + deep) / 2, "⑥ 잎288 + 딥러닝": (leaf + deep) / 2}
    return out


def judge(k: pd.DataFrame, parts=PICK) -> pd.DataFrame:
    gap = pd.read_parquet(FEAT / "apt_trade_features.parquet", columns=["계약일자", "해제여부", "직전거래_경과일"])
    gap = gap.loc[gap["계약일자"].le("2026-11-30") & gap["해제여부"].ne("O"), "직전거래_경과일"].to_numpy()
    far = pd.Series(~(gap <= 365), index=k.index[len(k) - len(gap) :])  # 경기 · 인천 거래는 표의 뒤쪽
    out = []
    for part in parts:
        for fix in (False, True):
            one = [ape(k, part, pred(part, "지금", s), fix) for s in SEEDS]
            every = {"지금 1개": pd.concat(one, axis=1).mean(axis=1)} | {n: ape(k, part, p, fix) for n, p in mixes(part).items()}
            for n, e in every.items():
                out.append(
                    {
                        "후보": n,
                        "기간": part,
                        "보정": "뒤" if fix else "전",
                        "오차": e.mean(),
                        "무거래": e[far.loc[e.index]].mean(),
                        "10%안": 100 * e.le(10).mean(),
                    }
                )
    return pd.DataFrame(out)


def detail(k: pd.DataFrame, x: pd.DataFrame) -> None:
    """판정에는 쓰지 않는, 읽기 위한 표."""
    use = k["계약일"].dt.year.ge(2024)
    full = x[use].notna().groupby(k.loc[use, "시도"].to_numpy()).mean().T * 100
    same = pd.DataFrame({s: x[use & k["시도"].eq(s)].nunique() for s in full.columns}).add_suffix(" 값 종류")
    of = {c: g for g, cols in ({"집 자체": KEPT} | GROUPS).items() for c in cols}
    full.join(same).assign(묶음=pd.Series(of)).rename_axis("입력").to_csv(OUT / "filled.csv", encoding="utf-8-sig")
    group_table(k, GROUPS, (42,)).droplevel(1, axis=1).rename_axis("묶음").to_csv(OUT / "groups.csv", encoding="utf-8-sig")
    seeds, by = [], []
    for part in PICK:
        one = {(n, s): ape(k, part, pred(part, n, s)) for n, ss in (("지금", SEEDS), ("잎288", SEEDS), ("딥러닝", (0, 1))) for s in ss}
        seeds += [{"모델": n, "난수": s, "기간": part, "오차": e.mean()} for (n, s), e in one.items()]
        t = pd.DataFrame({"지금 1개": sum(one["지금", s] for s in SEEDS) / 3} | {n: ape(k, part, p) for n, p in mixes(part).items()})
        by.append(t.assign(기간=part, 시도=k.loc[t.index, "시도"], 집=k.loc[t.index, "집"]))
    pd.DataFrame(seeds).to_csv(OUT / "seeds.csv", index=False, encoding="utf-8-sig")
    d = pd.concat(by)
    names = [c for c in d if c not in ("기간", "시도", "집")]
    d.groupby(["시도", "기간"], observed=True)[names].mean().to_csv(OUT / "sido.csv", encoding="utf-8-sig")
    rng, out = np.random.default_rng(0), {}
    for n in names[1:]:
        g = (d[n] - d[names[0]]).groupby([d["집"], d["기간"]], observed=True).agg(["sum", "size"]).unstack(fill_value=0)
        a, b = g["sum"].to_numpy(), g["size"].to_numpy()
        pick = [rng.integers(0, len(a), len(a)) for _ in range(1000)]
        boot = [(a[i].sum(0) / b[i].sum(0)).mean() for i in pick]
        out[n] = {"차이": (a.sum(0) / b.sum(0)).mean(), "아래": np.quantile(boot, 0.025), "위": np.quantile(boot, 0.975)}
    pd.DataFrame(out).T.rename_axis("후보").to_csv(OUT / "boot.csv", encoding="utf-8-sig")


def final(k: pd.DataFrame) -> pd.DataFrame:
    """4번 규칙의 표: 난수 · 기간 · 시도마다 두 모델의 오차와 차이(−가 나아짐)."""
    out = []
    for part in ("2026상", "2026하"):
        for s in SEEDS:
            t = pd.DataFrame({n: ape(k, part, pred(part, n, s)) for n in ("지금", "잎288")}).assign(시도=k["시도"])
            for w, e in [("전체", t), *t.groupby("시도", observed=True)]:
                out.append({"기간": part, "난수": s, "시도": w, "거래": len(e), "지금": e["지금"].mean(), "잎288": e["잎288"].mean()})
    t = pd.DataFrame(out).assign(차이=lambda d: d["잎288"] - d["지금"])
    d = t[t["시도"].eq("전체")]
    one, two = d.groupby("기간")["차이"].mean(), d.groupby("난수")["차이"].mean()
    by = t[t["시도"].ne("전체")].groupby("시도")["차이"].mean()
    ok = {"① 두 기간 모두": one.lt(0).all(), "② 평균 0.05": d["차이"].mean() <= -0.05, "② 난수 셋": two.lt(0).all(), "③ 경기 · 인천": by.le(0).all()}
    print(t.round(3).to_string(), one.round(3), two.round(3), by.round(3), f"평균 {d['차이'].mean():+.3f}", ok, sep="\n")
    return t


def data() -> None:
    """r13_data와 같은 모양. 줄 번호(tid)는 load()의 순서."""
    k, x = load("경기인천아파트")
    cat = CONFIG["categorical"]
    a, kind = np.full(len(x), np.nan), np.zeros(len(x), "int64")
    for i, f in enumerate(("직전거래가_시세보정", "직전거래가_동일면적", "예상가격_단지만", "공시기반_추정가"), 1):
        with np.errstate(divide="ignore", invalid="ignore"):
            v = np.log(x[f].to_numpy(float))
        m = np.isnan(a) & np.isfinite(v)
        a[m], kind[m] = v[m], i
    day = k["계약일"]
    code = np.stack([pd.factorize(x[c], sort=True)[0] + 1 for c in cat], 1).astype("int64")
    print("범주 칸 최대", code.max(0), "기준가 종류", np.bincount(kind))
    WORK.mkdir(parents=True, exist_ok=True)
    np.savez(
        WORK / "data.npz", X=x[[c for c in ALL if c not in cat]].to_numpy(np.float32), C=code, A=a, kind=kind, y=k["y"].to_numpy(),
        mi=(day.dt.year * 12 + day.dt.month - 1).to_numpy(), tid=np.arange(len(k)), broker=k["잴"].to_numpy(), area=np.log(x["전용면적"].to_numpy(float)),
    )  # fmt: skip


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    OUT.mkdir(parents=True, exist_ok=True)
    what = sys.argv[1]
    if what == "data":
        data()
    elif what == "judge":
        t = judge(key())
        t.to_csv(OUT / "judge.csv", index=False, encoding="utf-8-sig")
        print(t.pivot_table(index="후보", columns=["보정", "기간"], values="오차", sort=False).assign(평균=lambda d: d["뒤"].mean(axis=1)).round(3).to_string())
    else:
        k, x = load("경기인천아파트")
        if what == "base":
            fit(k, x, "지금", PICK, SEEDS)
        elif what == "leaves":
            fit(k, x, "잎288", PICK, SEEDS, num_leaves=288, min_child_samples=100)
        elif what == "groups":
            for n, cols in GROUPS.items():
                fit(k, x, f"뺌_{n}", PICK, (42,), drop=cols)
        elif what == "detail":
            detail(k, x)
        elif what == "final":
            for part in ("2026상", "2026하"):
                fit(k, x, "지금", (part,), SEEDS)
                fit(k, x, "잎288", (part,), SEEDS, num_leaves=288, min_child_samples=100)
            final(key()).to_csv(OUT / "final.csv", index=False, encoding="utf-8-sig")
        elif what == "groups2":
            names = suspects(key())
            (OUT / "suspects.json").write_text(json.dumps(names, ensure_ascii=False), encoding="utf-8")
            print("방해 후보", names, flush=True)
            for n in names:
                fit(k, x, f"뺌_{n}", PICK, (101,), drop=GROUPS[n])
            if len(names) > 1:
                fit(k, x, "뺌_후보모두", PICK, (42, 101), drop=sum((GROUPS[n] for n in names), []))
