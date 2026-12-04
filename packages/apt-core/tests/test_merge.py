"""T2 최종 거래 표 · T3 질의 경로: 원본 → sources → merge 201열 ↔ v2_trade.parquet.

표는 2026-08(V2 자료 끝 2026-06 + 시차 2)까지 만든다 — 서빙 질의 달까지 이어 붙여도 과거 행 값이 그대로인지도 T2가 함께 본다.
공시가격 호 단위 원본(gitignore)이 없으면 커밋된 공시 중간 표로 돈다 (sources.read, CI)."""

import json
import os

import numpy as np
import pandas as pd
import pytest
from apt_core import merge, sources
from apt_core.features import demographics as demo
from conftest import MODEL_DIR, ROOT, float_eq

SERVING_MONTH = pd.Period("2026-08", freq="M")


def _diff_rows(got, ref, cols):
    bad = np.zeros(len(got), dtype=bool)
    for c in cols:
        a, b = got[c], ref[c]
        if a.dtype == object or b.dtype == object:
            bad |= a.fillna("<NA>").astype(str).to_numpy() != b.fillna("<NA>").astype(str).to_numpy()
        else:
            a, b = a.to_numpy(float), b.to_numpy(float)
            bad |= ~float_eq(a, b, c)
    return bad


@pytest.fixture(scope="module")
def raw():
    return sources.read(ROOT)


@pytest.fixture(scope="module")
def src(raw):
    return sources.build(raw, pd.period_range("2021-07", SERVING_MONTH, freq="M"))


@pytest.fixture(scope="module")
def cols(registry):
    from apt_core import registry as reg

    return reg.model_columns(registry)


@pytest.fixture(scope="module")
def same(cols):
    """노트북(v2_trade)과 같아야 하는 열 = 매입자 4열 뺀 197열. 매입자 열은 V4에서 한 달 늦춰 test_demographics가 '노트북 값 + 1개월'로 따로 본다."""
    return [c for c in cols if c not in demo.BUYER_COLUMNS]


def test_t2_matches_v2_trade(src, cols, same, registry, v2_trade):
    got = merge.features(src["history"], src, cols)
    assert len(got) == len(v2_trade) == 234_302
    assert (src["history"]["transaction_id"].to_numpy() == v2_trade["transaction_id"].to_numpy()).all()
    assert list(got.columns) == cols and len(cols) == 201
    dtype = registry[registry["dataset"].eq("v2_trade")].set_index("column")["dtype"]
    assert {c: str(got[c].dtype) for c in cols if str(got[c].dtype) != dtype[c]} == {}
    bad = {c: int(_diff_rows(got, v2_trade, [c]).sum()) for c in same}
    assert {c: n for c, n in bad.items() if n} == {}
    # 정답(거래금액)도 같다 → 원본 → merge 출력으로 학습한 모델 = v2_trade로 학습한 모델 (T5가 v2_trade로 저장 모델 재현을 확인)
    assert np.array_equal(src["history"]["거래금액"].to_numpy(float), v2_trade["거래금액"].to_numpy(float))


def test_complex_table_takes_majority_gu(src):
    # 국토부 원본은 같은 단지를 다른 구 코드로 적은 거래가 있다 (V2 10행 · 5개 단지). 다수 쪽 = 단지일련번호 앞자리 = 실제 구
    h = src["history"]
    assert int((h["단지일련번호"].str[:5] != h["법정동시군구코드"]).sum()) == 10
    ct = merge.complex_table(h)
    assert len(ct) == h["단지일련번호"].nunique()
    assert (ct["단지일련번호"].str[:5] == ct["법정동시군구코드"]).all()


def test_t3_query_rows_match_training_rows(src, cols, same, v2_trade):
    # Test 기간 중개거래를 (단지 · 면적 · 층 · 계약일)만으로 다시 만든 질의 행 = 학습 행. 다른 행은 그 거래의 원본 구 코드가
    # 단지 다수 표기와 다른 경우뿐이어야 한다 (V2: 샹그레빌 2026-06-17 성북구 표기 1건 → 질의는 실제 구 동대문구로 계산)
    sel = v2_trade[(pd.to_datetime(v2_trade["계약일자"]) >= "2026-01-01") & v2_trade["거래유형"].eq("중개거래")]
    rows = merge.query_rows(sel[["단지일련번호", "전용면적", "층"]].assign(기준일=pd.to_datetime(sel["계약일자"])), merge.complex_table(src["history"]))
    got = merge.features(rows, src, cols)
    own = src["history"].set_index("transaction_id").loc[sel["transaction_id"], merge.STATIC]
    other_record = ~(own.fillna("<NA>").astype(str).to_numpy() == rows[merge.STATIC].fillna("<NA>").astype(str).to_numpy()).all(axis=1)
    bad = _diff_rows(got, sel, same)
    assert len(sel) == 37_923
    assert int(other_record.sum()) == 1 and not (bad & ~other_record).any()


def test_unknown_complex_fails(src):
    with pytest.raises(ValueError, match="이력에 없는 단지"):
        merge.query_rows(
            pd.DataFrame({"단지일련번호": ["99999-1"], "전용면적": [84.0], "층": [5], "기준일": ["2026-08-07"]}), merge.complex_table(src["history"])
        )


def test_service_trade_type_matches_model_config(model_config):
    assert merge.SERVICE_TRADE_TYPE == model_config["service_input"]["거래유형"]


# ---------------- 시점 검사: 그날 공표돼 있던 원본만으로 서빙 ----------------
def as_of(raw, d, step=0):
    """기준일 d(그 달 m)에 공표돼 있던 원본만 남긴다 (각 모듈의 시점 규칙 그대로). step=1이면 실거래 밖의 원천을 한 단계 더 일찍 자른다(시험의 시험).
    학교 · 학원 · 공시 · 정책 · 위치는 행마다 날짜 규칙이 있고 각자 T1 누수 테스트가 있어 그대로 둔다."""
    d = pd.Timestamp(d)
    r = dict(raw)
    # 실거래: 직전 거래 · 예상가격은 계약일 30일 전까지, 시장 · 전월세는 m-2월까지 (둘 중 늦은 쪽)
    cut = max(d - pd.Timedelta(30, unit="D"), (pd.Period(d, "M") - 2).to_timestamp(how="end").normalize())
    t = raw["trades"]
    r["trades"] = t[pd.to_datetime(dict(year=t["계약년도"], month=t["계약월"], day=t["계약일"])) <= cut].reset_index(drop=True)
    x = raw["rent"]
    xd = pd.to_datetime(dict(year=x["dealYear"].astype(int), month=x["dealMonth"].astype(int), day=x["dealDay"].astype(int)))
    r["rent"] = x[xd <= cut].reset_index(drop=True)
    m = pd.Period(d, "M") - step
    w = raw["weekly_index"]
    r["weekly_index"] = w[pd.to_datetime(w["주"]) + pd.Timedelta(3 + 7 * step, unit="D") < d]  # 목요일 공표 → 주 + 3일

    def upto(df, last):
        return df[[c for c in df.columns if not str(c)[:4].isdigit() or pd.Period(str(c)[:7].replace("/", "-"), "M") <= last]]

    r["base_rate"], r["loan_rate"] = upto(raw["base_rate"], m - 1), upto(raw["loan_rate"], m - 2)
    r["market_leading"] = {k: v[v["기준월"] <= (m - 1 if k in ("housing_csi", "ccsi") else m - 2)] for k, v in raw["market_leading"].items()}
    last = f"{(m - 2).year}{(m - 2).month:02d}"
    r["kosis"] = {k: v if v["PRD_DE"].astype(str).str.len().eq(4).all() else v[v["PRD_DE"].astype(str) <= last] for k, v in raw["kosis"].items()}
    so = raw["supply_official"]
    ym = so["year"] * 100 + so["month"]
    r["supply_official"] = so[ym.isna() | (ym <= int(last))]
    u = raw["unsold"]
    r["unsold"] = u[pd.PeriodIndex(u["ref_month"].astype(str), freq="M") <= m - 2]
    a = raw["announcements"]
    r["announcements"] = a[pd.to_datetime(a["RCRIT_PBLANC_DE"], errors="coerce") < (m.to_timestamp() if step else d)]
    return r


def _as_of_vs_training(raw, d, cols, v2_trade, step=0):
    d = pd.Timestamp(d)
    src = sources.build(as_of(raw, d, step), pd.PeriodIndex([pd.Period(d, "M")]))
    ct = merge.complex_table(src["history"])
    sel = v2_trade[pd.to_datetime(v2_trade["계약일자"]).eq(d) & v2_trade["거래유형"].eq("중개거래")]
    sel = sel[sel["단지일련번호"].isin(ct["단지일련번호"])]  # 그때까지 거래가 없던 새 단지는 질의할 수 없다
    got = merge.features(merge.query_rows(sel[["단지일련번호", "전용면적", "층"]].assign(기준일=d), ct), src, cols)
    return got, sel


AS_OF_DAYS = ["2026-06-05"] + (["2026-04-01", "2026-03-06", "2025-12-05", "2025-03-07"] if os.environ.get("APT_CORE_SLOW") else [])


@pytest.mark.parametrize("day", AS_OF_DAYS)
def test_as_of_serving_equals_training_rows(raw, cols, same, v2_trade, day):
    # 그날 공표돼 있던 원본만으로 만든 질의 행 = 그날 계약된 중개거래의 학습 행 (201열). 서빙이 공표 전 자료를 쓰지 않고,
    # 질의 달까지 이어 붙인 표가 학습 정의와 같은 값을 낸다는 증거 (2026-11-29: 다섯 날짜 1,041건 모두 일치)
    got, sel = _as_of_vs_training(raw, day, cols, v2_trade)
    assert len(sel) > 100
    assert {c: n for c in same if (n := int(_diff_rows(got, sel, [c]).sum()))} == {}


@pytest.mark.skipif(not os.environ.get("APT_CORE_SLOW"), reason="APT_CORE_SLOW=1일 때만 (약 80초)")
def test_as_of_one_step_earlier_is_caught(raw, cols, v2_trade):
    # 시험의 시험: 원본을 한 단계(월 자료 한 달 · 주간 지수 한 주) 더 일찍 자르면 원천마다 값이 달라져야 한다 — 위 검사가 경계 자료를 실제로 쓴다.
    # 실거래가 한 달 모자라면 값이 달라지기 전에 실패한다 (market.check_until, 이어 붙인 달이 거래 0건으로 들어가지 않게)
    d = pd.Timestamp("2026-06-05")
    short = as_of(raw, d)
    t = short["trades"]
    short["trades"] = t[pd.to_datetime(dict(year=t["계약년도"], month=t["계약월"], day=t["계약일"])) < pd.Timestamp("2026-04-01")]
    with pytest.raises(ValueError, match="수집 확인"):
        sources.build(short, pd.PeriodIndex([pd.Period(d, "M")]))
    # 인구(KOSIS)가 한 달 모자라면 질의 달 행이 없어 merge가 실패한다
    month = pd.PeriodIndex([pd.Period(d, "M")])
    sel = v2_trade[pd.to_datetime(v2_trade["계약일자"]).eq(d) & v2_trade["거래유형"].eq("중개거래")]
    early, normal = as_of(raw, d, step=1), as_of(raw, d)
    src = sources.build({**normal, "kosis": early["kosis"]}, month)
    ct = merge.complex_table(src["history"])
    q = merge.query_rows(sel[sel["단지일련번호"].isin(ct["단지일련번호"])][["단지일련번호", "전용면적", "층"]].assign(기준일=d), ct)
    with pytest.raises(ValueError, match="표에 없는 키"):
        merge.features(q, src, cols)
    # 나머지 원천은 한 단계 일찍 자르면 값이 달라진다
    src = sources.build({**early, "trades": normal["trades"], "rent": normal["rent"], "kosis": normal["kosis"]}, month)
    got = merge.features(q, src, cols)
    ref = sel[sel["단지일련번호"].isin(ct["단지일련번호"])]
    changed = {c for c in cols if _diff_rows(got, ref, [c]).any()}
    for c in ["기준금리_전월", "주담대금리_최근공표", "매매수급지수_lag2", "주택가격전망CSI_lag1", "준공아파트_서울_3m", "미분양_서울", "직전거래가_시세보정"]:
        assert c in changed, c


def test_as_of_serving_month_equals_full_data(raw, src, cols):
    # 자료 끝 + 2개월(2026-08-07) 질의: 그날 공표분만 남긴 원본 = 전체 원본 (5,921개 단지), 필수 165열 결측 없음
    d = pd.Timestamp("2026-08-07")
    part = sources.build(as_of(raw, d), pd.PeriodIndex([SERVING_MONTH]))
    h = src["history"]
    rec = h[h["계약일자"] >= "2025-07-01"].sort_values("계약일자").drop_duplicates("단지일련번호", keep="last")
    q = rec[["단지일련번호", "전용면적", "층"]].assign(기준일=d)
    required = json.load(open(MODEL_DIR / "required_non_null.json", encoding="utf-8"))["columns"]
    a = merge.features(merge.query_rows(q, merge.complex_table(part["history"])), part, cols, required=required)
    b = merge.features(merge.query_rows(q, merge.complex_table(h)), src, cols)
    assert {c: n for c in cols if (n := int(_diff_rows(a, b, [c]).sum()))} == {}


# ---------------- 주간 서빙: 금요일 판을 그 주 내내 보여 준다 (설계 2-1) ----------------
WEEKLY_MONTHS = pd.period_range("2025-07", "2025-12", freq="M")  # 주간 재예측 백테스트와 같은 Valid 기간 (Test는 쓰지 않음)
LAST_TRADE = [
    "직전거래가_동일면적",
    "직전3건중위_동일면적",
    "직전거래_경과일",
    "직전거래_층",
    "동일면적_누적거래수",
    "직전거래후_구지수변화",
    "직전거래가_시세보정",
    "예상가격_단지만",
]
DATED = [
    "투기과열지구_계약일",
    "조정대상지역_계약일",
    "토허_구전역_계약일",
    "토허_단지지정",
    "주담대_LTV_적용",
    "재건축_단계",
    "재건축_구역",
    "재건축_조합설립이후",
]  # 월 단위가 아니라 계약일(기준일) 기준인 정책 · 재건축 열


@pytest.fixture(scope="module")
def weekly(src, cols, v2_trade):
    t = v2_trade
    sel = t[pd.to_datetime(t["거래월일자"]).dt.to_period("M").isin(WEEKLY_MONTHS) & t["거래유형"].eq("중개거래")]
    day = pd.to_datetime(sel["계약일자"])
    ct = merge.complex_table(src["history"])

    def at(q):
        return merge.features(merge.query_rows(sel[["단지일련번호", "전용면적", "층"]].assign(기준일=q.to_numpy()), ct), src, cols).set_axis(sel.index)

    own = src["history"].set_index("transaction_id").loc[sel["transaction_id"], merge.STATIC]
    first = merge.query_rows(sel[["단지일련번호", "전용면적", "층"]].assign(기준일=day.to_numpy()), ct)[merge.STATIC]
    other_record = ~(own.fillna("<NA>").astype(str).to_numpy() == first.fillna("<NA>").astype(str).to_numpy()).all(axis=1)
    month_start = day.dt.to_period("M").dt.start_time
    return {"sel": sel, "week": at(merge.serving_date(day)), "month": at(month_start), "other_record": other_record}


def test_weekly_serving_rows(weekly, same):
    # 그 주 거래를 금요일 판(serving_date)으로 본 행 vs 그 거래의 학습 행: 다른 열은 금요일 뒤 새로 생긴 직전 거래 · 지수(8개)와
    # 금요일 뒤 시행된 정책 · 재건축(DATED)뿐. 월 단위 열(시장 · 금리 · 인구 · 공급 · 전월세 · 위치 · 학교)은 한 주 안에서 같다.
    # 2026-11-30: 10.15 대책(조정 · 투기과열 10/16, 토허 10/20) 등 → 다음 금요일 판부터 반영
    sel, wk, odd = weekly["sel"], weekly["week"], weekly["other_record"]
    assert len(sel) == 32_193 and int(odd.sum()) == 2  # 단지 다수 표기와 다른 구로 적힌 거래 (T3와 같은 종류)
    changed = {c for c in same if (_diff_rows(wk, sel, [c]) & ~odd).any()}
    assert changed - set(LAST_TRADE) - set(DATED) == set()
    assert {"투기과열지구_계약일", "주담대_LTV_적용"} <= changed


def test_weekly_recomputes_all_columns(weekly):
    # 시험의 시험 — 금요일 판을 '1일 행 + 8개만 금요일 갱신'으로 만들면 달 중간 시행 정책이 다음 달까지 빠진다.
    # 그래서 금요일 판은 전체 열을 다시 계산한다 (2026-11-30 설계 변경, 8개만 갱신하면 1,888행이 다름)
    wk, mo = weekly["week"], weekly["month"]
    stale = mo.copy()
    stale[LAST_TRADE] = wk[LAST_TRADE]
    diff = {c for c in wk.columns if _diff_rows(stale, wk, [c]).any()}
    assert diff and diff <= set(DATED)
    assert int(_diff_rows(stale, wk, ["주담대_LTV_적용"]).sum()) == 1_888


@pytest.mark.skipif(not os.environ.get("APT_CORE_SLOW"), reason="APT_CORE_SLOW=1일 때만 (모델 6개 학습, 약 7분)")
def test_weekly_backtest(weekly, v2_trade, model_config):
    # 주간 재예측 채택 근거(설계 2-1 백테스트, 기준 결과 전 고정)를 apt-core 행으로 재현: 월 m 모델 = m-2월까지 학습,
    # 판정 대상(기존 단지 · 1일 기준 직전 거래 1년 이내)에서 주간이 월간(1일 판)보다 0.10%p 이상 낮고 6개월 중 4개월 이상 낮아야 한다
    from apt_core.models import regression
    from lightgbm import LGBMRegressor

    t, sel = v2_trade, weekly["sel"]
    X = regression.to_matrix(t, model_config)
    y = np.log(t["거래금액"].to_numpy(float))
    per = pd.to_datetime(t["거래월일자"]).dt.to_period("M")
    oof = pd.read_parquet(MODEL_DIR / "oof_predictions.parquet").set_index("transaction_id")
    out = []
    for m in WEEKLY_MONTHS:
        mdl = LGBMRegressor(**model_config["params"]).fit(X[(per <= m - 2).to_numpy()], y[(per <= m - 2).to_numpy()])
        idx = sel.index[pd.to_datetime(sel["거래월일자"]).dt.to_period("M") == m]
        o = pd.DataFrame({"월": str(m), "y": np.log(sel.loc[idx, "거래금액"].to_numpy(float))}, index=idx)
        for k, rows in [("매일", sel), ("주간", weekly["week"]), ("월간", weekly["month"])]:
            o[k] = mdl.predict(regression.to_matrix(rows.loc[idx], model_config))
        out.append(o)
    r = pd.concat(out)
    tid = sel.loc[r.index, "transaction_id"]
    assert np.abs(r["매일"].to_numpy() - oof.loc[tid, "p"].to_numpy()).max() == 0  # 재현 확인: 매일 = 저장된 OOF
    judge = oof.loc[tid, "단지"].eq("기존").to_numpy() & (weekly["month"].loc[r.index, "직전거래_경과일"] <= 365).to_numpy()
    ape = {k: np.abs(1 - np.exp(r[k] - r["y"])) * 100 for k in ["매일", "주간", "월간"]}
    mape = {k: round(float(v[judge].mean()), 3) for k, v in ape.items()}
    # 2026-12-04: 매입자 4열 M+3(R20) 뒤 주간 · 월간 행만 바뀜(모델은 v2_trade = M+2로 학습) → 4.609 · 4.777에서 0.002%p씩. 채택 기준은 그대로 통과
    assert int(judge.sum()) == 29_685 and mape == {"매일": 4.557, "주간": 4.607, "월간": 4.775}
    by_month = pd.DataFrame({k: v[judge] for k, v in ape.items()}).groupby(r.loc[judge, "월"]).mean()
    assert mape["월간"] - mape["주간"] >= 0.10 and int((by_month["주간"] < by_month["월간"]).sum()) >= 4
