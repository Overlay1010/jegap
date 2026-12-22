"""유사 단지 KNN (21 6장, 설계 1-4 T9): 같은 구 5개(S2 '비교해 볼 만한 단지') · 서울 전체 5개. 좌표 · 가격은 쓰지 않는다.

거리 공간: 입지 · 주택 · 교육 Feature를 축마다 학습 단지 기준으로 표준화(결측 = 학습 단지 중앙값, 거리 · 규모는 log1p)하고
√(축 Feature 수)로 나눠 세 축이 같은 비중을 갖게 한다.
"""

from __future__ import annotations

import numpy as np
import pandas as pd
from sklearn.neighbors import NearestNeighbors
from sklearn.preprocessing import StandardScaler

K = 5
AXES = {
    "입지": ["역세권거리_m", "주요일자리거리_m"],
    "주택": ["전용_중위", "소형60이하_비중", "대형85초과_비중", "기준연식", "평균층", "세대수"],
    "교육": ["최근접초_거리_m", "반경1km_입시교과학원수", "최근접학원가_거리_m"],
}
LOG_COLS = {
    "전용면적",
    "전용면적_IQR",
    "전용_중위",
    "세대수",
    "역세권거리_m_v1",
    "주요일자리거리_m_v1",
    "역세권거리_m",
    "주요일자리거리_m",
    "최근접초_거리_m",
    "최근접학원가_거리_m",
    "반경1km_입시교과학원수",
}


def _raw(df: pd.DataFrame, cols: list[str], fill: pd.Series) -> np.ndarray:
    m = df[cols].astype(float).fillna(fill)
    for c in cols:
        if c in LOG_COLS:
            m[c] = np.log1p(m[c].clip(lower=0))
    return m.to_numpy()


def fit_space(train: pd.DataFrame) -> dict:
    """학습 단지 view → 축별 (결측 채움값, 표준화)."""
    out = {}
    for name, cols in AXES.items():
        fill = train[cols].median()
        out[name] = (cols, fill, StandardScaler().fit(_raw(train, cols, fill)))
    return out


def space(fitted: dict, df: pd.DataFrame) -> np.ndarray:
    return np.hstack([sc.transform(_raw(df, cols, fill)) / np.sqrt(len(cols)) for cols, fill, sc in fitted.values()])


def _knn(Z: np.ndarray, groups=None) -> np.ndarray:
    # Feature가 완전히 같은 단지가 있으면 자기 자신이 첫 번째가 아닐 수 있어, 위치와 관계없이 자기 자신을 뺀다
    out = np.zeros((len(Z), K), int)
    for ix in [np.arange(len(Z))] if groups is None else [np.where(groups == g)[0] for g in np.unique(groups)]:
        if len(ix) <= K:
            raise ValueError(f"이웃 후보가 {len(ix) - 1}개뿐 (필요 {K})")
        _, idx = NearestNeighbors(n_neighbors=K + 1).fit(Z[ix]).kneighbors(Z[ix])
        for a, row in enumerate(idx):
            out[ix[a]] = ix[[j for j in row if j != a][:K]]
    return out


def neighbors(fitted: dict, target: pd.DataFrame) -> pd.DataFrame:
    """target view(index = 단지일련번호, 시군구명 포함) → similar_complexes.parquet 형식 (단지 · 범위 · 순위 · 유사 단지 · 거리)."""
    Z, ids = space(fitted, target), target.index.to_numpy()
    rec = []
    for scope, groups in [("서울 전체", None), ("같은 구", target["시군구명"].to_numpy())]:
        idx = _knn(Z, groups)
        dist = np.linalg.norm(Z[idx] - Z[:, None, :], axis=2)
        for r in range(K):
            rec.append(pd.DataFrame({"단지일련번호": ids, "범위": scope, "순위": r + 1, "유사단지일련번호": ids[idx[:, r]], "거리": dist[:, r]}))
    return pd.concat(rec, ignore_index=True)
