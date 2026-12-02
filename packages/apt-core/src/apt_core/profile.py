"""단지 표 (06 9장 `v2_complex` 이식, 위험 장부 R19): 태그 · 유사 단지 · S2 단지 카드 · 3-2 `complex` 표의 입력.

- 고정 속성: 이력(이름 · 구 · 동 · 건축년도 · 좌표 최빈값 · 첫/마지막 거래월), 건축물대장, 면적 구성, 학교(학교기준연도), 학원가 거리
- 기준일 값: 역 · 출입구 · 주요 일자리 · 대규모점포 거리, 학원 수, 공시가격, 재건축 단계 — 모델 Feature와 같은 모듈 · 같은 시점 규칙
- 06과 다른 점 (테스트가 확인): ① 대규모점포 `_최신`은 06이 날짜 규칙 대신 '현재 영업/정상' 목록을 썼다 → 여기는 날짜 규칙
  (모델 Feature와 같음, 2026-07-01 기준 영업 점포 9곳 차이) ② 공시 연도는 모델 규칙(Y년 7월부터) — 06 `_학습기준`은 2024를 직접 넣었다
- 빼는 열: 유치원 · 응급의료기관 거리 (모델 · 태그 · 유사 단지 · 화면 어디에도 안 쓰고, 응급의료기관은 원본 없이 V1 값뿐 — 유치원은 원본 재현 확인만 함)
"""

from __future__ import annotations

import pandas as pd

from apt_core.features import academy, school
from apt_core.features import complex as cx
from apt_core.features import location as loc

TIMED = [
    "역세권거리_m",
    "역출입구거리_m",
    "주요일자리거리_m",
    "대규모점포거리_m",
    "반경500m_입시교과학원수",
    "반경1km_입시교과학원수",
    "반경1km_예체능학원수",
    "반경1km_외국어학원수",
    "공시_m2당",
    "공시_전년대비",
    "재건축_단계",
]
STATIC_ACADEMY = ["최근접학원가_거리_m", "최근접3대학원가_거리_m", "최근접학원가명", "최근접3대학원가명"]


def base_table(history: pd.DataFrame, train_end: pd.Timestamp) -> pd.DataFrame:
    g = history.groupby("단지일련번호")
    return g.agg(
        단지명=("단지명", "first"),
        시군구명=("시군구명", "first"),
        법정동=("법정동", "first"),
        건축년도=("건축년도", "min"),
        위도=("위도", lambda s: s.mode().iloc[0]),
        경도=("경도", lambda s: s.mode().iloc[0]),
        거래건수_학습기간=("거래월일자", lambda s: int((s < train_end).sum())),
        첫거래월=("거래월일자", "min"),
        마지막거래월=("거래월일자", "max"),
    ).reset_index()


def timed(src: dict, base: pd.DataFrame, day: pd.Timestamp, official_year: int | None = None) -> pd.DataFrame:
    """기준일 day의 시점 값 (base 순서, 열 이름 = TIMED + 학원가 고정 열 + 학교 23개)."""
    q = base[["단지일련번호", "위도", "경도"]].assign(계약일자=day)
    out = loc.compute(q, *src["location"])
    a = academy.compute(q, src["store_edu"], src["academy_clusters"])
    for c in [c for c in TIMED if "학원수" in c] + STATIC_ACADEMY:
        out[c] = a[c].to_numpy()
    year = int(cx.available_year(pd.Series([day]))[0]) if official_year is None else official_year
    lot = cx.complexes_of(src["history"]).set_index("단지일련번호")["lot"]
    pl = src["price_lot"].set_index(["lot", "기준연도"])["공시_m2당_단지"]
    lots = base["단지일련번호"].map(lot)
    cur = pd.Series([pl.get((x, year)) for x in lots], index=base.index, dtype=float)
    prev = pd.Series([pl.get((x, year - 1)) for x in lots], index=base.index, dtype=float)
    out["공시_m2당"], out["공시_전년대비"] = cur.to_numpy(), ((cur / prev - 1) * 100).to_numpy()
    out["재건축_단계"] = cx.stage_features(q, src["zone_of"])["재건축_단계"].to_numpy()
    sch = school.compute(q, src["schools"]).drop(columns=["학교기준연도"], errors="ignore")
    return pd.concat([out.reset_index(drop=True), sch.reset_index(drop=True)], axis=1)


def snapshots(src: dict, days: dict[str, pd.Timestamp], train_end: pd.Timestamp, official_year: dict | None = None) -> pd.DataFrame:
    """v2_complex 형식: 고정 열 + 시점마다 `{열}_{시점}`. 학교 · 학원가 고정 열은 마지막 시점 값."""
    base = base_table(src["history"], train_end)
    base = base.merge(src["attrs"], on="단지일련번호", how="left", validate="one_to_one").merge(
        src["mix"], on="단지일련번호", how="left", validate="one_to_one"
    )
    last = None
    for tag, day in days.items():
        t = timed(src, base, pd.Timestamp(day), (official_year or {}).get(tag))
        for c in TIMED:
            base[f"{c}_{tag}"] = t[c].to_numpy()
        last = t
    for c in [c for c in last.columns if c not in TIMED]:
        base[c] = last[c].to_numpy()
    base["단지명"] = base["단지명"].astype("string")  # 06 저장 dtype
    return base.drop(columns=["lot"], errors="ignore").sort_values("단지일련번호").reset_index(drop=True)
