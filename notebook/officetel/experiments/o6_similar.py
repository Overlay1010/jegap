"""노트북 06: 비슷한 건물 5곳을 뽑는 방법 비교 (군집 · 가장 가까운 5곳 · 좌표).

[판정 기준 — 결과를 보기 전에 고정, 2026-12-20]
  같은 구에서 5곳을 뽑아 최근 1년(2025-07 ~ 2026-06) ㎡당 중개 거래가 차이의 가운데값이 가장 작은 방법.
  1%p 안이면 조건 일치율(규모 · 연식 · 평형 · 역 거리)이 높은 쪽. 가격은 뽑는 데 쓰지 않는다
"""

import sys
from pathlib import Path

import numpy as np
import pandas as pd
from sklearn.cluster import KMeans
from sklearn.metrics import silhouette_samples, silhouette_score
from sklearn.neighbors import BallTree
from sklearn.preprocessing import StandardScaler

sys.path.insert(0, str(Path(__file__).resolve().parent))
from o4_lib import load  # noqa: E402

HERE6 = Path(__file__).resolve().parent
ROOT = HERE6.parents[2]
K = 5
AXES = {"위치": ["역거리", "중심거리"], "건물": ["평균전용", "연식", "호수", "최고층", "전용률"]}
LOG = ["역거리", "중심거리", "평균전용", "호수", "최고층"]
CENTERS = {"광화문": (37.5717, 126.9764), "강남역": (37.4979, 127.0276), "여의도": (37.5216, 126.9243)}  # 세 업무지구까지 중 가장 가까운 거리


def km(lat, lon, lat2, lon2):
    return np.hypot((lat - lat2) * 111.0, (lon - lon2) * 88.2)


def buildings():
    d = load()
    b = (
        d.sort_values("계약일")
        .groupby("건물")
        .agg(
            구=("구", "first"),
            위도=("위도", "first"),
            경도=("경도", "first"),
            연식=("연식", "last"),
            호수=("호수", "last"),
            최고층=("최고층", "last"),
            평균전용=("평균전용", "last"),
            전용률=("전용률", "last"),
            거래면적=("면적", "median"),
            거래최고층=("층", "max"),
        )
    )
    t = d[d["중개"] & (d["계약일"] >= "2025-07-01")]
    b["㎡당"], b["거래"] = t.groupby("건물")["㎡당"].median(), t.groupby("건물").size()
    b["평균전용"], b["최고층"] = b["평균전용"].fillna(b["거래면적"]), b["최고층"].fillna(b["거래최고층"])
    e = pd.read_csv(ROOT / "data/external/subway_entrances.csv")
    col = lambda word, names: next(c for c in e.columns if word in c or c.lower() in names)  # noqa: E731
    lat, lon = col("위도", ("lat", "y")), col("경도", ("lon", "lng", "x"))
    e = e.dropna(subset=[lat, lon])
    q = BallTree(np.radians(e[[lat, lon]].to_numpy(float)), metric="haversine").query(np.radians(b[["위도", "경도"]].to_numpy(float)))[0][:, 0]
    b["역거리"] = q * 6371000
    b["중심거리"] = np.min([km(b["위도"], b["경도"], *c) for c in CENTERS.values()], axis=0)
    return b


def bands(b):
    return pd.DataFrame(
        {
            "규모": pd.cut(b["호수"], [0, 50, 150, 300, 1e9]).cat.codes,
            "연식": pd.cut(b["연식"], [-9, 5, 10, 20, 99]).cat.codes,
            "평형": pd.cut(b["평균전용"], [0, 25, 40, 60, 1e9]).cat.codes,
            "역": pd.cut(b["역거리"], [0, 250, 500, 1e9]).cat.codes,
        },
        index=b.index,
    )


def space(b, axes=AXES):
    parts = []
    for cols in axes.values():
        m = b[cols].astype(float)
        m = m.fillna(m.median())
        for c in [c for c in cols if c in LOG]:
            m[c] = np.log1p(m[c])
        parts.append(StandardScaler().fit_transform(m) / len(cols) ** 0.5)
    return np.hstack(parts)


def near(Z, groups, rng=None):
    """같은 묶음 안에서 Z로 가장 가까운 K곳 (rng를 주면 무작위). 모자라면 -1"""
    out = np.full((len(groups), K), -1)
    for g in pd.unique(groups):
        ix = np.where(groups == g)[0]
        for a in ix:
            o = ix[ix != a]
            pick = rng.permutation(o)[:K] if rng is not None else o[np.argsort(np.linalg.norm(Z[o] - Z[a], axis=1), kind="stable")[:K]]
            out[a, : len(pick)] = pick
    return out


def judge(b, idx, main):
    p, t, ok = b["㎡당"].to_numpy(), bands(b).to_numpy(), idx >= 0
    gap = np.where(ok, np.abs(p[idx] / p[:, None] - 1) * 100, np.nan)
    same = np.where(ok, (t[idx] == t[:, None, :]).mean(2) * 100, np.nan)
    return {
        "가격 차이 % (전체)": np.nanmedian(gap),
        "가격 차이 % (50호 이상)": np.nanmedian(gap[main]),
        "조건 일치 % (전체)": np.nanmean(same),
        "조건 일치 % (50호 이상)": np.nanmean(same[main]),
        "5곳을 못 채운 건물": int((~ok.all(1)).sum()),
    }


def compare():
    b = buildings()
    b = b[b["거래"] > 0].copy()
    gu, main, Z, rng = b["구"].astype(str).to_numpy(), (b["호수"] >= 50).to_numpy(), space(b), np.random.default_rng(0)
    C = np.column_stack([b["위도"] * 111.0, b["경도"] * 88.2])
    sil = []
    for k in range(3, 11):
        lab = KMeans(k, n_init=10, random_state=0).fit_predict(Z)
        s = silhouette_samples(Z, lab)
        sil.append({"묶음 수": k, "나뉨 점수": silhouette_score(Z, lab), "50호 이상": s[main].mean(), "가장 작은 묶음": np.bincount(lab).min()})
    sil = pd.DataFrame(sil)
    k = int(sil.loc[sil["나뉨 점수"].idxmax(), "묶음 수"])
    lab = KMeans(k, n_init=10, random_state=0).fit_predict(Z)
    both = np.array([f"{g}|{c}" for g, c in zip(gu, lab, strict=True)])
    M = {
        "무작위 (같은 구)": near(Z, gu, rng),
        "좌표로 가장 가까운 5곳": near(C, gu),
        f"군집 {k}개 · 같은 묶음에서 무작위": near(Z, both, rng),
        f"군집 {k}개 · 같은 묶음에서 좌표 순": near(C, both),
        "조건으로 가장 가까운 5곳": near(Z, gu),
        "조건 + 좌표": near(np.hstack([Z, StandardScaler().fit_transform(C) / 2**0.5]), gu),
    }
    return b, sil, lab, M, pd.DataFrame({n: judge(b, i, main) for n, i in M.items()}).T


if __name__ == "__main__":
    b, sil, lab, M, r = compare()
    r.round(1).to_csv(HERE6 / "o6_similar.csv")
    print(len(b), "곳")
    print(sil.round(3).to_string(index=False))
    print(r.round(1).to_string())
