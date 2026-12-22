"""모듈 Feature를 이어 붙여 모델 입력 201열을 만든다 (06 병합 이식, 설계 1-4 T2 · T3).

- 학습 행(base.clean 출력)과 서빙 질의 행(query_rows)이 **같은 함수**를 지난다 (설계 1-3 '질의 경로 = 거래 경로')
- 출력 열 = 레지스트리 role == model (이름 · 순서), 빠지거나 겹치면 실패
- required(guards.check_required 목록)를 주면 서빙 행 결측 검사까지 한다 (R11)
"""

from __future__ import annotations

import pandas as pd

from apt_core import guards
from apt_core.features import academy, base, last_trade, market, policy, rent, school, supply
from apt_core.features import complex as cx
from apt_core.features import demographics as demo
from apt_core.features import location as loc
from apt_core.features import market_leading as ml

# 질의 행에 단지 이력에서 가져오는 고정 속성 (base.clean 형식 열)
STATIC = [
    "단지명",
    "시군구명",
    "법정동시군구코드",
    "법정동",
    "법정동읍면동코드",
    "법정동본번코드",
    "법정동부번코드",
    "지번",
    "건축년도",
    "토지임대부아파트여부",
]
SERVICE_TRADE_TYPE = "중개거래"


def complex_table(history: pd.DataFrame) -> pd.DataFrame:
    """단지마다 가장 많이 기록된 고정 속성 조합 (같으면 최근 계약). 국토부 원본은 같은 단지를 다른 구 코드로 적은 거래가
    섞여 있다 (V2 이력 5개 단지, 모두 다수 쪽이 실제 구 · 단지일련번호 앞자리와 같음). 원본 행 순서는 구별 수집 순서라 날짜순이 아니다."""
    g = (
        history.groupby(["단지일련번호"] + STATIC, dropna=False)
        .agg(n=("계약일자", "size"), last=("계약일자", "max"))
        .reset_index()
        .sort_values(["n", "last"], kind="stable")
    )
    return g.drop_duplicates("단지일련번호", keep="last")[["단지일련번호"] + STATIC].reset_index(drop=True)


def query_rows(queries: pd.DataFrame, complexes: pd.DataFrame) -> pd.DataFrame:
    """queries: 단지일련번호 · 전용면적 · 층 · 기준일 → base.clean 형식의 가상 거래 행 (중개거래, 계약일자 = 기준일)."""
    q = (
        queries[["단지일련번호", "전용면적", "층", "기준일"]]
        .astype({"단지일련번호": str})
        .merge(complexes, on="단지일련번호", how="left", validate="many_to_one")
    )
    if (miss := q["시군구명"].isna()).any():
        raise ValueError(f"이력에 없는 단지 {int(miss.sum())}건: {q.loc[miss, '단지일련번호'].unique()[:5].tolist()}")
    day = pd.to_datetime(q.pop("기준일")).dt.normalize().astype("datetime64[ns]")
    q["계약일자"], q["거래월일자"] = day, day.values.astype("datetime64[M]").astype("datetime64[ns]")
    q["거래유형"] = SERVICE_TRADE_TYPE
    q.index = queries.index
    return q


def serving_date(days: pd.Series) -> pd.Series:
    """그날 화면에 걸려 있는 판의 기준일 (설계 2-1): 그날 '이전' 마지막 금요일(주간 지수 목요일 공표 다음 날), 단 그달 1일보다 앞이면 1일.
    금요일 판은 전체 열을 기준일로 다시 계산한다 (2026-11-30, 달 중간 시행 정책 반영)."""
    d = pd.to_datetime(days).dt.normalize()
    fri = d - pd.to_timedelta(((d.dt.weekday - 4) % 7).astype("int64"), unit="D")
    fri = fri.where(fri < d, fri - pd.Timedelta(7, unit="D"))
    return fri.where(fri > d.dt.to_period("M").dt.start_time, d.dt.to_period("M").dt.start_time)


def _by_key(rows: pd.DataFrame, table: pd.DataFrame, keys: dict, cols: list[str]) -> pd.DataFrame:
    """rows의 키(rows 열 → table 열)로 구 × 월 표를 붙인다. 표에 그 키가 없으면 실패 (결측으로 조용히 넘어가지 않게)."""
    left = rows[list(keys)].rename(columns=keys).reset_index(drop=True)
    m = left.merge(table[list(keys.values()) + cols], on=list(keys.values()), how="left", validate="many_to_one", indicator=True)
    if (miss := m["_merge"].ne("both")).any():
        raise ValueError(f"표에 없는 키 {int(miss.sum())}건: {left[miss.to_numpy()].drop_duplicates().head(3).to_dict('records')}")
    return m[cols].set_axis(rows.index)


def features(rows: pd.DataFrame, src: dict, model_columns: list[str], required: list[str] | None = None) -> pd.DataFrame:
    """rows: base.clean 형식 (학습 거래 또는 query_rows). src: sources.load. 반환: rows 인덱스 × model_columns."""
    r = rows.copy()
    b = base.compute(r, src["geocode"])
    r["거래유형"], r["위도"], r["경도"] = b["거래유형"], b["위도"], b["경도"]
    r["법정동"] = r["법정동"].astype(str).str.strip()
    r["기준월"] = pd.to_datetime(r["계약일자"]).dt.strftime("%Y-%m")
    gu = {"기준월": "기준월", "시군구명": "자치구"}

    expected = policy.expected_price(src["history"], query=r)
    parts = [
        b,
        last_trade.compute(r, src["last_trade_ref"], src["weekly_index"]),
        _by_key(r, src["market"], {"시군구명": "시군구명", "거래월일자": "거래월일자"}, market.COLUMNS),
        _by_key(r, src["rate"], {"거래월일자": "거래월일자"}, [c for c in src["rate"].columns if c != "거래월일자"]),
        cx.compute(r.assign(lot=cx.lot_of(r)), src["price_lot"], src["price_band"], src["zone_of"], src["attrs"], src["mix"]),
        school.compute(r, src["schools"])[school.COLUMNS],
        academy.compute(r, src["store_edu"], src["academy_clusters"])[academy.COLUMNS],
        expected[["예상가격_단지만"]],
        policy.trade_features(r.assign(예상가격_만원=expected["예상가격_만원"]), src["events"], src["zone_gu"], src["apt_dong"])[policy.TRADE_FEATURES],
        _by_key(r, src["policy_region"], gu, policy.REGION_FEATURES),
        _by_key(r, src["supply"], gu, supply.COLUMNS + supply.RATIO_COLUMNS),
        _by_key(r, src["demographics"], gu, demo.COLUMNS),
        _by_key(r, src["market_leading"], gu, ml.COLUMNS),
        rent.compute(r, *src["rent"])[rent.MODEL_COLUMNS],
        loc.compute(r, *src["location"]),
    ]
    out = pd.concat(parts, axis=1)
    if dup := sorted(set(out.columns[out.columns.duplicated()])):
        raise ValueError(f"두 모듈이 같은 열을 냄: {dup[:5]}")
    if missing := [c for c in model_columns if c not in out.columns]:
        raise ValueError(f"모델 열을 만드는 모듈이 없음: {missing[:5]}")
    out = out[model_columns]
    if required is not None:
        guards.check_required(out, required)
    return out
