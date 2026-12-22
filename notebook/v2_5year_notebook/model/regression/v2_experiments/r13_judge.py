# 13 판정: 설정 고르기(2023) → 반기 4개 × 시드 3개 → 평균 효과 가르기. 모두 보정 B(노트북 12)를 적용한 뒤 지금 LightGBM + B와 비교
import json, os, sys, time
import numpy as np, pandas as pd
from apt_core import merge
from apt_core.features import last_trade as lt
from apt_core.features.base import SEOUL_GU
from jegap_pipeline.collect import ROOT

P = ROOT / "data/v2_5year_seoul/processed"
OUT = ROOT / "work/exp12"
EPOCH = pd.Timestamp("2020-01-03")
days = lambda s: (pd.to_datetime(s) - EPOCH).dt.days.to_numpy()
APE = lambda r: np.abs(np.exp(-np.asarray(r)) - 1) * 100  # r = log(실제/예측)


# 실제 신고 속도
def lag_curve():
    def rd(d):
        fs = [pd.read_csv(f"{d}/{g}_{m}.csv", dtype=str) for g in SEOUL_GU for m in ("202610", "202611", "202612")]
        x = pd.concat([f for f in fs if len(f)])
        x = x[x.거래유형 == "중개거래"].copy()
        x["t"] = pd.to_datetime(x.계약년도 + "-" + x.계약월 + "-" + x.계약일)
        c = ["단지일련번호", "전용면적", "층", "거래금액", "t"]
        x["k"] = x[c].astype(str).agg("|".join, axis=1) + "|" + x.groupby(c).cumcount().astype(str)
        return x

    a, b = rd(ROOT / "work/collect/2026-12-04/raw/trade"), rd(OUT / "trade_1219")
    b["seen"] = b.k.isin(set(a.k))
    b["age"] = (pd.Timestamp("2026-12-03") - b.t).dt.days
    b = b[b.age >= 0]
    R = lambda lo, hi: b.loc[b.age.between(lo, hi), "seen"].mean()
    F = {x: R(max(15, x - 1), x + 1) if x <= 31 else 1.0 for x in range(15, 61)}
    for x in range(14, -1, -1):
        F[x] = R(max(0, x - 1), x + 1) * F[x + 16]
    return np.maximum.accumulate([F[i] for i in range(61)]), b


def keyed(df):
    return (
        df.단지일련번호.astype(str)
        + "|"
        + df.전용면적.astype(float).round(2).astype(str)
        + "|"
        + df.층.astype(float).astype(str)
        + "|"
        + pd.to_datetime(df.계약일자).dt.strftime("%Y%m%d")
        + "|"
        + pd.to_numeric(df.거래금액.astype(str).str.replace(",", "")).astype(int).astype(str)
    ).to_numpy()


def draw(keys, F, seed):  # 같은 거래는 어디서나 같은 공개일
    u = pd.util.hash_array(np.array([f"{seed}|{k}" for k in keys], dtype=object)).astype("uint64") / 2.0**64
    return np.searchsorted(F / F[-1], u)


unit = lambda df: (df.단지일련번호.astype(str) + "|" + df.전용면적.astype(float).round(0).astype(str)).to_numpy()


def sums(key, T, V, r, e, taus, window):
    """각 거래에 대해, 판 기준일 e 전에 공개된 같은 key 거래의 잔차 가중합 S와 무게합 N (tau별)."""
    n = len(T)
    S = np.zeros((len(taus), n))
    N = np.zeros((len(taus), n))
    code = pd.factorize(key)[0]
    order = np.lexsort((T, code))
    b = np.flatnonzero(np.diff(code[order], prepend=-1))
    b = np.r_[b, n]
    for s, f in zip(b[:-1], b[1:]):
        ix = order[s:f]
        t, v, q = T[ix], V[ix], r[ix]
        ee = e[ix]
        for x in np.unique(ee):
            lo, hi = np.searchsorted(t, [x - window, x])
            if lo == hi:
                continue
            m = v[lo:hi] <= x - 1
            if not m.any():
                continue
            age = x - t[lo:hi][m]
            w = np.exp(-age[None] / np.array(taus)[:, None])
            j = ix[ee == x]
            N[:, j] = w.sum(1)[:, None]
            S[:, j] = (w * q[lo:hi][m]).sum(1)[:, None]
    return S, N


from joblib import Parallel, delayed

V = ROOT / "notebook/v2_5year_notebook/model/regression/v2_experiments"
F, _ = lag_curve()
D = dict(np.load(OUT.parent / "exp13/data.npz"))
t = pd.read_parquet(P / "v2_trade.parquet", columns=["단지일련번호", "전용면적", "층", "계약일자", "거래금액", "시군구명"])
M = lambda s: int(s[:4]) * 12 + int(s[5:]) - 1
Tt = days(t.계약일자)
Ee = days(merge.serving_date(t.계약일자))
Vv = Tt + draw(keyed(t), F, 1)
K3 = [pd.factorize(x)[0] for x in (t.시군구명, t.단지일련번호, unit(t))]


def bfix(ix, p, k=(10, 2, 1)):
    """중개거래 행 ix의 예측 p(log)에 보정 B. 잔차는 같은 모델이 같은 구간에서 낸 것만 쓴다"""
    r = D["y"][ix] - p
    out = 0
    for q, c in zip(K3, k):
        s_, n_ = sums(q[ix], Tt[ix], Vv[ix], r, Ee[ix], [10], 120)
        out = out + (s_[0] - n_[0] * out) / (n_[0] + c)
    return p + out


FO = [
    ("24상", "2023-11", "2023-12", "2024-01", "2024-06", (10, 1, 0.5)),
    ("24하", "2024-05", "2024-06", "2024-07", "2024-12", (10, 2, 0.5)),
    ("25상", "2024-11", "2024-12", "2025-01", "2025-06", (10, 2, 1)),
    ("25하", "2025-05", "2025-06", "2025-07", "2025-12", (10, 2, 1)),
]
W = np.round(np.arange(0, 1.01, 0.1), 1)
u = pd.read_parquet(P / "v2_trade.parquet", columns=["단지일련번호", "직전거래_경과일"])
cid = u.단지일련번호.to_numpy()
gap = u.직전거래_경과일.to_numpy(float)


def load(nm, s):
    ev = np.flatnonzero((D["mi"] >= M(F_[nm][2])) & (D["mi"] <= M(F_[nm][4])))
    b = D["broker"][ev]
    assert (np.load(f"work/exp13/ix_{nm}.npy") == ev).all()
    T = np.load(f"work/exp13/tabm_{nm}_{s}.npy")
    L = np.load(f"work/exp13/lgbw_{nm}_{s + 42}.npy")
    G = np.load(f"work/exp13/lgbdw_{nm}_{s + 42}.npy")
    assert len(T) == len(L) == len(G) == len(ev) and np.isfinite(T + L + G).all()
    return ev[b], T[b], L[b], G[b]


F_ = {f[0]: f for f in FO}


def grid(nm, s):
    ix, T, L, G = load(nm, s)
    h = D["mi"][ix] >= M(F_[nm][3])
    k = F_[nm][5]
    y = D["y"][ix]
    f = lambda p: APE(y - bfix(ix, p, k))
    return (
        nm,
        s,
        ix[h],
        {"raw": APE(y - L)[h], **{("L", w): f(w * T + (1 - w) * L)[h] for w in W}, **{("G", w): f(w * T + (1 - w) * G)[h] for w in W}, "avg": f((T + L + G) / 3)[h]},
    )


def one(nm):
    Z = [load(nm, s) for s in range(3)]
    ix = Z[0][0]
    y = D["y"][ix]
    h = D["mi"][ix] >= M(F_[nm][3])
    k = F_[nm][5]
    T, L, G = [np.mean([z[i] for z in Z], 0) for i in (1, 2, 3)]
    f = lambda p: APE(y - bfix(ix, p, k))[h]
    return nm, ix[h], {"지금 1개": f(Z[0][2]), "지금 3개 평균": f(L), "딥러닝 3개 평균": f(T), "둘 반반(각 3개)": f((T + L) / 2)}


def tune(nm, a, z):
    ev = np.flatnonzero((D["mi"] >= M(a)) & (D["mi"] <= M(z)))
    b = D["broker"][ev]
    ix = ev[b]
    y = D["y"][ix]
    late = D["mi"][ix] > M(a)
    L, G = [np.load(f"work/exp13/{k}_{nm}_42.npy")[b] for k in ("lgb", "lgbd")]
    f = lambda p: dict(구간=nm, 보정전=APE(y - p)[late].mean(), 보정뒤=APE(y - bfix(ix, p))[late].mean())
    o = [dict(설정="지금 LightGBM", **f(L)), dict(설정="차이 LightGBM", **f(G))]
    for i, n in enumerate(("기본 (제곱, 묶음 1024)", "정답 = 가격 그대로", "절댓값 손실", "빠름 (묶음 4096)", "빠름 + 강한 규제", "빠름 + 천천히", "빠름 + 작은 구조")):
        p = np.load(f"work/exp13/tune_{nm}_{i}.npy")[-1][b]
        o.append(dict(설정="딥러닝 " + n, **f(p)))
        if i == 0:
            o.append(dict(설정="세 개 평균 (기본)", **f((p + L + G) / 3)))
    return o


if __name__ == "__main__":
    T3 = pd.DataFrame(sum(Parallel(2)(delayed(tune)(*a) for a in (("23상", "2023-01", "2023-06"), ("23하", "2023-07", "2023-12"))), []))
    T3.to_csv(V / "r13_tune.csv", index=False, encoding="utf-8-sig")
    print(T3.pivot_table(index="설정", columns="구간", values=["보정전", "보정뒤"], sort=False).round(2).to_string())
    R = {(a, s): (ix, e) for a, s, ix, e in Parallel(4)(delayed(grid)(f[0], s) for f in FO for s in range(3))}
    out = []
    for i, f in enumerate(FO):
        pr = [x[0] for x in FO[:i]]
        tr = set(cid[D["mi"] <= M(f[1])])
        for s in range(3):
            ix, e = R[f[0], s]
            w = {q: (min(W, key=lambda v: np.mean([R[a, z][1][q, v].mean() for a in pr for z in range(3)])) if pr else 0.5) for q in "LG"}
            C = {
                "지금+B": e["L", 0.0],
                "① 딥러닝": e["L", 1.0],
                "② 딥러닝+지금": e["L", w["L"]],
                "③ 차이 LGB": e["G", 0.0],
                "④ 딥러닝+차이 LGB": e["G", w["G"]],
                "⑤ 세 개 평균": e["avg"],
            }
            new = ~np.isin(cid[ix], list(tr))
            nor = np.isnan(gap[ix]) | (gap[ix] > 365)
            for n, x in {"지금(보정 전)": e["raw"], **C}.items():
                out.append(
                    dict(
                        후보=n,
                        반기=f[0],
                        시드=s,
                        비중=w["L"] if n[0] == "②" else w["G"] if n[0] == "④" else np.nan,
                        오차=x.mean(),
                        중앙=np.median(x),
                        신규=x[new].mean(),
                        무거래=x[nor].mean(),
                        큰오차=(x > 20).mean() * 100,
                        안5=(x <= 5).mean() * 100,
                        안10=(x <= 10).mean() * 100,
                        n=len(x),
                        n신규=new.sum(),
                        n무거래=nor.sum(),
                    )
                )
    o = pd.DataFrame(out)
    o.to_csv(V / "r13_judge.csv", index=False, encoding="utf-8-sig")
    print(o.pivot_table(index="후보", columns="반기", values="오차", sort=False).round(3).to_string())
    A = o.groupby("후보", sort=False).mean(numeric_only=True).round(3)
    print(A.drop(columns=["시드", "비중"]).to_string())
    B0 = o[o.후보 == "지금+B"].set_index(["반기", "시드"])
    for n in C:
        if n == "지금+B":
            continue
        x = o[o.후보 == n].set_index(["반기", "시드"])
        d = B0[["오차", "신규", "무거래", "큰오차"]] - x[["오차", "신규", "무거래", "큰오차"]]
        q = d.groupby("반기").오차.mean()
        z = d.groupby("시드").오차.mean()
        m = d.mean()
        c = [m.오차 >= 0.1, (q > 0).all(), (z > 0).all(), m.신규 >= -0.1 and m.무거래 >= -0.1, m.큰오차 >= 0]
        print(
            n,
            "개선",
            round(m.오차, 3),
            "반기",
            q.round(3).to_dict(),
            "시드",
            z.round(3).tolist(),
            "신규",
            round(m.신규, 3),
            "무거래",
            round(m.무거래, 3),
            "20%넘음",
            round(m.큰오차, 3),
            "→",
            "통과" if all(c) else "탈락",
            c,
        )
    Q = Parallel(4)(delayed(one)(f[0]) for f in FO)
    a3 = pd.DataFrame({n: {k: v.mean() for k, v in e.items()} for n, _, e in Q}).assign(평균=lambda x: x.mean(axis=1)).round(3)
    a3.to_csv(V / "r13_avg.csv", encoding="utf-8-sig")
    print(a3.to_string())
    rg = np.random.default_rng(0)
    for a, b in (("지금 3개 평균", "둘 반반(각 3개)"), ("지금 1개", "둘 반반(각 3개)")):
        bs = []
        for n, ix, e in Q:
            c, j = np.unique(cid[ix], return_inverse=True)
            d = np.bincount(j, e[a] - e[b])
            m = np.bincount(j)
            w = rg.multinomial(len(c), np.full(len(c), 1 / len(c)), 1000)
            bs.append((w @ d) / (w @ m))
        print(a, "→", b, round(np.mean([(e[a] - e[b]).mean() for _, _, e in Q]), 3), "95%", np.percentile(np.mean(bs, 0), [2.5, 97.5]).round(3))
