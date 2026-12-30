"""오피스텔 계산(apt_core.officetel) ↔ 노트북 실험 산출물 (notebook/seoul_officetel/experiments/o9_expected.py · 비슷한 건물은 o7_expected.py가 만든 표본)."""

from datetime import date, timedelta

import numpy as np
import pandas as pd
import pytest
from apt_core import officetel as of
from conftest import EXTERNAL, REFERENCE_PLATFORM, ROOT

HERE = ROOT / "packages" / "apt-core" / "tests"
DATA = ROOT / "data" / "officetel_seoul"


@pytest.fixture(scope="module")
def src():
    return of.read(DATA, EXTERNAL / "boundary" / "seoul_dong.geojson")


@pytest.fixture(scope="module")
def feat(src):
    t = src["trades"]
    return of.features(t.assign(기준일=t["계약일"]), src)


@pytest.fixture(scope="module")
def expected():
    return pd.read_parquet(HERE / "officetel_expected.parquet").set_index("줄")


@pytest.fixture(scope="module")
def oof(src, feat):
    """2026-06월 범위 = 2 ~ 4월 잔차, 흐름은 그보다 395일 앞까지 본다 (학습 17번, 1분 반쯤)."""
    return of.walk_forward(feat, src["trades"], pd.period_range("2025-01", "2026-05", freq="M"))


@pytest.fixture(scope="module")
def june(src, feat):
    """2026-06월 중개거래와 그달 모델."""
    t = src["trades"]
    sel = t["계약일"].dt.to_period("M").eq(pd.Period("2026-06")) & t["거래유형"].eq("중개거래")
    return of.train(feat, t, pd.Period("2026-06")), t[sel].assign(기준일=t["계약일"]), feat[sel]


def same_rows(src, e):
    t = src["trades"].loc[e.index]
    assert (t["계약일"].to_numpy() == e["계약일"].to_numpy()).all() and (t["거래금액"].to_numpy() == e["거래금액"].to_numpy()).all()


# ---- 1. 입력 34개
def test_features_match_notebook(src, feat, expected):
    same_rows(src, expected)
    assert len(of.COLS) == 34
    for c in [c for c in of.COLS if c != "구c"]:
        a, b = feat.loc[expected.index, c].to_numpy(float), expected[c].to_numpy(float)
        ok = np.isclose(a, b, rtol=1e-12, atol=1e-12, equal_nan=True)
        assert ok.all(), f"{c}: 다른 값 {(~ok).sum()}개, 예 {a[~ok][:3]} ↔ {b[~ok][:3]}"
    assert (feat.loc[expected.index, "구c"].astype(str) == expected["구"]).all()


def tiny(trades, rents=(), price=None, past=0):
    """건물 하나짜리 작은 자료. trades = (계약일, 면적, 층, 금액, 거래유형). 앞의 past건은 2016 ~ 2020 거래 쪽으로 뗀다."""
    base = {"구": "강서구", "법정동코드": "1150010500", "번지": "0001", "호": "0000", "위도": 37.5, "경도": 126.8, "준공": 2015.0}
    t = pd.DataFrame(trades, columns=["계약일", "면적", "층", "거래금액", "거래유형"]).assign(건물="11500-O1", **base)
    t["계약일"], t["면적키"], t["㎡당"] = pd.to_datetime(t["계약일"]), t["면적"].round(), t["거래금액"] / t["면적"]
    r = pd.DataFrame(list(rents), columns=["계약일", "면적", "deposit", "monthlyRent"]).assign(건물="11500-O1")
    r["계약일"], r["면적키"] = pd.to_datetime(r["계약일"]), r["면적"].astype(float).round()
    price = pd.DataFrame(price or [], columns=["연도", "층", "면적키", "고시㎡당"]).astype(float).assign(법정동코드="1150010500", 번지="0001", 호="0000")
    levels = of.price_levels(price)
    t["기준시가㎡당"] = of.base_price(t, levels, t["계약일"])
    return {"trades": t.iloc[past:].reset_index(drop=True), "past": t.iloc[:past], "rents": r, "levels": levels}


def ask(src, day, **kw):
    q = src["trades"].iloc[[0]].assign(기준일=pd.Timestamp(day), **kw)
    return of.features(q, src).iloc[0]


def test_reporting_lag():
    """기준일 30일 전 거래부터 쓴다 (신고 기한 30일) · 직거래는 참고하지 않는다."""
    s = tiny([("2026-01-01", 20.0, 3, 10000, "중개거래"), ("2026-03-01", 20.0, 3, 12000, "중개거래"), ("2026-02-01", 20.0, 3, 5000, "직거래")])
    assert ask(s, "2026-03-30")["직전가"] == 10000  # 29일 전 거래는 아직 안 씀
    after = ask(s, "2026-03-31")
    assert (after["직전가"], after["직전경과일"], after["같은면적1년건수"]) == (12000, 30, 2)


def with_market(own, levels, past=0):
    """own = 우리 건물 거래. levels = {날짜: 그 무렵 같은 구 다른 건물의 ㎡당 가격} — 구 시세는 그날 30 ~ 120일 전 거래 5건부터 나온다."""
    other = [(str(date.fromisoformat(d) - timedelta(days=40 + i)), 60.0, 3, 60 * v, "중개거래") for d, v in levels.items() for i in range(6)]
    s = tiny(sorted([*own, *other]), price=[(2019, 3, 20, 100.0)], past=past)
    for k in ("past", "trades"):
        s[k] = s[k].assign(건물=np.where(s[k]["면적"] == 60, "11500-O2", "11500-O1"))
    return s


def test_old_trades_are_remembered():
    """1년 넘은 같은 건물 거래와 2016 ~ 2020 거래도 쓴다 — 오래될수록 · 면적이 다를수록 약하게 (2026-12-21)."""
    own = [("2019-06-01", 20.0, 3, 9000, "빈칸"), ("2024-01-01", 20.0, 3, 10000, "중개거래"), ("2024-01-01", 40.0, 3, 40000, "중개거래")]
    s = with_market(own, {"2019-06-01": 200, "2024-01-01": 200, "2022-01-01": 200, "2026-01-01": 200}, past=7)  # 2019년 7건
    me = dict(건물="11500-O1", 면적=20.0, 면적키=20.0)
    x = ask(s, "2026-01-01", **me)
    assert x["직전가"] == 10000 and x["건물365건수"] == 0  # 1년 안에는 없지만
    assert x["긴건물_무게"] == pytest.approx(0.5 ** (731 / 365) * (1 + np.exp(-np.log(2) / 0.2)) + 0.5 ** (2406 / 365))
    assert x["긴면적_무게"] == pytest.approx(0.5 ** (731 / 730) + 0.5 ** (2406 / 730))
    assert 450 < x["긴면적_㎡당"] < 500  # 2019년 450과 2024년 500 사이
    assert ask(s, "2022-01-01", **me)["직전가"] == 9000  # 2019년 거래


def test_history_follows_market_level():
    """옛 거래는 그때 구 시세와의 차이만 빌려 온다: 구 전체가 두 배가 되면 추정도 두 배."""
    s = with_market([("2022-01-01", 20.0, 3, 6000, "중개거래")], {"2022-01-01": 200, "2026-01-01": 400})
    x = ask(s, "2026-01-01", 건물="11500-O1", 면적=20.0, 면적키=20.0)
    assert x["긴면적_㎡당"] == x["긴건물_㎡당"] == pytest.approx(600)  # 300 × 400 / 200
    assert x["긴면적_기준시가"] == pytest.approx(600)  # 기준시가 100의 3배 × 400 / 200


def test_base_price_falls_back_to_last_year():
    """그해 파일은 2 ~ 3월에 올라온다 → 그 전에는 가장 최근 파일."""
    price = [(2024, 3, 20, 300.0), (2025, 3, 20, 400.0)]
    s = tiny([("2025-06-01", 20.0, 3, 10000, "중개거래"), ("2026-01-05", 20.0, 3, 10000, "중개거래")], price=price)
    assert s["trades"]["기준시가㎡당"].tolist() == [400.0, 400.0]
    s = tiny([("2024-06-01", 20.0, 3, 10000, "중개거래")], price=price)
    assert s["trades"]["기준시가㎡당"].tolist() == [300.0]  # 지난 거래에는 그해 값


def test_base_price_levels():
    """같은 층 · 면적 → 같은 면적 → 건물 전체 순서."""
    price = [(2025, 3, 20, 400.0), (2025, 4, 20, 500.0), (2025, 4, 30, 900.0)]
    t = [("2025-06-01", a, f, 10000, "중개거래") for a, f in ((20.0, 3), (20.0, 9), (50.0, 9))]
    assert tiny(t, price=price)["trades"]["기준시가㎡당"].tolist() == [400.0, 450.0, 500.0]


def test_building_id():
    d = pd.DataFrame({"sggCd": "11500", "umdNm": "가양동", "jibun": ["1", "2", "1"], "offiNm": "가나"})
    i = of.building_id(d)
    assert i[0] == i[2] != i[1]
    assert i.str.fullmatch(r"11500-O[0-9a-f]{8}").all()


def test_building_ids_are_unique(src):
    t = src["trades"][["건물", "구", "법정동코드", "jibun", "offiNm"]].drop_duplicates()
    assert t["건물"].is_unique


# ---- 2. 모델 · 80% 범위
def close(a, b):
    """Windows(표본을 만든 곳)에서는 노트북과 완전히 같아야 한다."""
    d = np.abs(np.asarray(a, float) - np.asarray(b, float))
    print(f"최대 |Δlog| = {d.max():.3e}, 평균 {d.mean():.3e}")
    assert d.max() <= 1e-9


# 다른 CPU(CI x86 · arm64, 배포 서버 arm64)에서는 다시 학습한 나무가 seed를 바꾼 만큼 갈린다 (2026-12-22): 자료 · 코드 · 입력(1e-12 안)은 같고
# 입력 · 정답에 마지막 자리 차이를 넣어도 예측은 그대로인데, CI x86은 기계에 따라 같기도 다르기도 했고 arm64는 매번 같은 만큼 달랐다
# (어느 계산에서 갈리는지는 확인 안 함).
# 그래서 거기서는 같은 값 대신 같은 정확도를 본다. seed 0 ~ 4 (Windows): 6월 오차율 5.41 ~ 5.47% (노트북 5.46%), 예측 평균 |Δlog| 0.82 ~ 0.86%,
# 80% 범위 포함률 86.6 ~ 87.4% (노트북 86.6%) · 폭 평균 0.2455 ~ 0.2500. CI 차이(예측 평균 0.3 ~ 0.5%, 범위 0.3 ~ 0.7%)는 그 안이다.
MAPE_GAP, MEAN_GAP, COVER_GAP, WIDTH_REL = 0.002, 0.02, 0.03, 0.05


def mape(p, rows):
    return np.mean(np.abs(np.exp(np.asarray(p, float) - np.log(rows["㎡당"].to_numpy(float))) - 1))


def cover(p, lo, hi, rows):
    r = np.log(rows["㎡당"].to_numpy(float)) - np.asarray(p, float)
    return np.mean((r >= np.asarray(lo, float)) & (r <= np.asarray(hi, float)))


def test_prediction_matches_notebook(june, expected):
    booster, rows, x = june
    e = expected[expected["p"].notna()]
    assert x.index.equals(e.index) and len(e) == 724
    p = of.predict_log(booster, x)
    if REFERENCE_PLATFORM:
        return close(p, e["p"])
    got, want, gap = mape(p, rows), mape(e["p"], rows), np.abs(p - e["p"].to_numpy()).mean()
    print(f"다른 CPU: 6월 오차율 {got:.3%} (노트북 {want:.3%}), 예측 평균 |Δlog| {gap:.3e}")
    assert abs(got - want) <= MAPE_GAP and gap <= MEAN_GAP


def test_prediction_does_not_depend_on_threads(src, feat, monkeypatch):
    """서버(코어 2개)와 개발 PC에서 같은 값. 2025-06월은 결과 고정 설정이 없으면 2 ↔ 4개에서 2.4% 달라졌다 (2026-12-20)."""
    t, m = src["trades"], pd.Period("2025-06")
    q = feat[t["계약일"].dt.to_period("M").eq(m)]
    out = []
    for n in (2, 4):
        monkeypatch.setitem(of.PARAMS, "n_jobs", n)
        out.append(of.predict_log(of.train(feat, t, m), q))
    assert np.abs(out[0] - out[1]).max() <= 1e-9


def test_band_matches_notebook(june, oof, expected):
    booster, rows, x = june
    e = expected[expected["p"].notna()]
    seg = of.segment(rows, x, oof)
    b = of.band(seg, oof, pd.Period("2026-06"))
    if REFERENCE_PLATFORM:
        assert (seg == e[["직전", "흐름"]]).mean().min() == 1
        close(b["lo"], e["lo"])
        return close(b["hi"], e["hi"])
    p = of.predict_log(booster, x)  # 흐름 구간은 지난 잔차로 정해져 모델이 바뀌면 같이 바뀐다
    got, want = cover(p, b["lo"], b["hi"], rows), cover(e["p"], e["lo"], e["hi"], rows)
    w, w0 = (b["hi"] - b["lo"]).mean(), (e["hi"] - e["lo"]).mean()
    print(f"다른 CPU: 범위 포함률 {got:.2%} (노트북 {want:.2%}), 폭 평균 {w:.4f} (노트북 {w0:.4f}), 구간 일치 {(seg == e[['직전', '흐름']]).mean().min():.1%}")
    assert abs(got - want) <= COVER_GAP and abs(w / w0 - 1) <= WIDTH_REL


def test_model_uses_only_confirmed_months(src, feat):
    """6월 모델은 4월 말까지의 거래로 배운다 (신고 기한) · 직거래 · 2021년 전 거래는 배우지 않는다 (참고만 한다)."""
    use = of.training_rows(src["trades"], pd.Period("2026-06"))
    t = src["trades"][use]
    assert (t["계약일"].min(), t["계약일"].max()) == (pd.Timestamp("2021-01-01"), pd.Timestamp("2026-04-30"))
    assert not t["거래유형"].eq("직거래").any()


def test_new_building_gets_price(june, oof):
    """거래 한 건(어제) · 기준시가 · 전세가 모두 없는 새 건물도 값과 범위가 나온다."""
    booster, _, _ = june
    s = tiny([("2026-06-18", 20.0, 3, 20000, "중개거래")])
    q = s["trades"].assign(기준일=pd.Timestamp("2026-06-19"))
    x = of.features(q, s)
    assert np.isnan(x["직전가"].iloc[0]) and np.isnan(x["기준시가㎡당"].iloc[0])
    assert 100 < np.exp(of.predict_log(booster, x)[0]) < 10000  # 만원/㎡
    seg = of.segment(q, x, oof)
    assert seg.iloc[0].tolist() == ["건물 거래 없음", "값 없음"]
    b = of.band(seg, oof, pd.Period("2026-06")).iloc[0]
    assert b["lo"] < 0 < b["hi"]


def residuals(rows):
    """(월, 구, r, 직전경과일, 직전, 화면, 통째) → 달별 예측 잔차 표 모양."""
    d = pd.DataFrame(rows, columns=["월", "구", "r", "직전경과일", "직전", "화면", "통째"])
    return d.assign(월=pd.PeriodIndex(d["월"], freq="M"), 흐름="±3%", 거래유형="중개거래")


def test_size_by_gu_is_pulled_to_one():
    """구 크기 = 지난 12달 비교해 줄 집의 틀린 크기 ÷ 서울 평균, 100건만큼 1로 당김. 비교하지 않는 집 · 창 밖의 달은 세지 않는다."""
    same = lambda month, gu, r, days=90, shown=True: (month, gu, r, days, "180일 안", shown, False)  # noqa: E731
    ref = residuals(
        [same("2026-04", "강남구", 0.15)] * 100
        + [same("2025-05", "강서구", -0.05)] * 100
        + [same("2026-05", "강서구", 9.0), same("2025-04", "강서구", 9.0), same("2026-04", "강서구", 9.0, 400), same("2026-04", "강서구", 9.0, 90, False)]
    )
    q = pd.DataFrame({"구": ["강남구", "강서구", "중구"], "직전경과일": [30.0, 30.0, 400.0], "화면": True})
    assert of.size(q, ref, pd.Period("2026-06")) == pytest.approx([1.25, 0.75, 1.0])


def test_size_of_homes_with_only_direct_trades():
    """직거래(또는 최근 30일 거래)뿐인 집은 같은 '직전' 칸 평균보다 얼마나 더 틀렸나만큼 넓힌다. 하루에 통째로 넘긴 거래는 세지 않는다."""
    ref = residuals(
        [("2026-04", "중구", 0.3, np.nan, "건물 거래 없음", True, False)] * 30
        + [("2026-04", "중구", 0.1, 400, "건물 거래 없음", True, False)] * 30
        + [("2026-04", "중구", 9.0, np.nan, "건물 거래 없음", True, True)] * 9
        + [("2026-04", "중구", 9.0, np.nan, "건물 거래 없음", False, False)] * 9
    )
    q = pd.DataFrame({"구": "중구", "직전경과일": [np.nan, 400.0, np.nan], "화면": [True, True, False]})
    assert of.size(q, ref, pd.Period("2026-06")) == pytest.approx([1.25, 1.0, 1.0])  # (30 × 1.5 + 30) ÷ (30 + 30)


def test_scaled_band_is_wider_where_errors_are_larger(june, oof):
    _, rows, x = june
    seg, m = of.segment(rows, x, oof), pd.Period("2026-06")
    size = of.size(rows.assign(직전경과일=x["직전경과일"], 화면=True), oof, m)
    b, wide = of.band(seg, oof, m), of.scaled_band(rows, x, seg, oof, m)
    assert wide.index.equals(rows.index) and (wide["lo"] < 0).all() and (wide["hi"] > 0).all()
    ratio = (wide["hi"] - wide["lo"]) / (b["hi"] - b["lo"])
    assert np.corrcoef(ratio, size)[0, 1] > 0.8 and 0.9 < ratio.mean() < 1.1


def test_walk_forward_marks_shown_and_bulk(src):
    """화면에 있던 집 = 같은 건물 · 전용면적이 그 전 5년 안에 거래됨(직거래도 센다). 통째 = 한 건물이 하루에 5건 이상."""
    t = tiny([("2020-06-01", 20.0, 3, 1e4, "중개거래"), ("2025-06-03", 20.0, 3, 1e4, "직거래"), ("2025-06-05", 20.0, 3, 1e4, "중개거래"),
              *[("2025-07-01", 30.0, 3, 1e4, "중개거래")] * 5])["trades"]  # fmt: skip
    m = of.marks(t)
    assert m["화면"].tolist() == [False, False, True, *[False] * 5]
    assert m["통째"].tolist() == [False] * 3 + [True] * 5


def test_cheap_last():
    """직전 거래가 그때 직전 3건 가운데값의 70%도 안 되면 참. 직거래와 30일 안 거래는 직전 거래가 아니다."""
    s = tiny([("2026-01-01", 20.0, 3, 20000, "중개거래"), ("2026-03-01", 20.0, 3, 13900, "중개거래"), ("2026-06-01", 20.0, 3, 20000, "중개거래"),
              ("2026-06-05", 20.0, 3, 9000, "직거래")])  # fmt: skip
    t = s["trades"]
    x = of.features(t.assign(기준일=t["계약일"]), s)
    q = pd.concat([t.iloc[[0]].assign(기준일=pd.Timestamp(d)) for d in ("2026-02-15", "2026-04-15", "2026-06-20", "2026-07-15")], ignore_index=True)
    assert of.cheap_last(q, t, x).tolist() == [False, True, True, False]


def test_last_trade_segments():
    """180일 · 365일 경계 (화면의 '비교해 줄 집' = 365일 안 같은 면적 거래)."""
    x = pd.DataFrame({"직전경과일": [180, 181, 365, 366, np.nan, np.nan], "건물365건수": [1, 1, 1, 2, 1, 0]})
    assert of.last_trade(x).tolist() == ["180일 안", "181~365일", "181~365일", "같은 건물만", "같은 건물만", "건물 거래 없음"]


# ---- 3. 비슷한 건물 · 태그
def test_neighbors_match_notebook():
    e = pd.read_parquet(HERE / "officetel_similar_expected.parquet").set_index("건물")
    n = of.neighbors(e)
    assert (n["scope"] == "same_gu").all() and len(n) == 5 * len(e)
    got = n.pivot(index="complex_id", columns="rank", values="similar_id").loc[e.index]
    assert (got.to_numpy() == e[[f"이웃{i}" for i in range(1, 6)]].to_numpy()).all()


def test_neighbors_in_small_gu():
    """구에 건물이 5곳이 안 되면 있는 만큼만."""
    e = pd.read_parquet(HERE / "officetel_similar_expected.parquet").set_index("건물")
    few = pd.concat([e[e["구"] == "강서구"].head(3), e[e["구"] == "마포구"].head(1)])
    n = of.neighbors(few)
    assert n.groupby("complex_id").size().to_dict() == dict.fromkeys(few.index[:3], 2)


def test_buildings_match_notebook(src):
    """거리는 노트북 06과 같고, 건물 정보는 가장 최근 기준시가로 (노트북은 마지막 거래 해의 것)."""
    e = pd.read_parquet(HERE / "officetel_similar_expected.parquet")
    e["건물"] = of.building_id(e["건물"].str.split("|", expand=True).set_axis(of.KEYS, axis=1))
    e = e.set_index("건물")
    b = of.buildings(src["trades"], src["price"], pd.Timestamp("2026-12-18"), pd.read_csv(EXTERNAL / "subway_entrances.csv")).loc[e.index]
    assert np.allclose(b["역거리"], e["역거리"]) and np.allclose(b["중심거리"], e["중심거리"])
    assert (b["호수"] == e["호수"]).mean() > 0.9
    assert b["연식"].dropna().ge(0).all() and b.index.is_unique


def test_tags():
    b = pd.DataFrame({"연식": [5, 6, 10, 11, np.nan], "역거리": [250, 251, 500, 501, np.nan], "호수": [150, 149, 1000, np.nan, np.nan]})
    assert of.tags(b).tolist() == [
        "150실 이상 · 신축 · 역 출입구 250m 이내", "준신축 · 역 출입구 500m 이내", "150실 이상 · 준신축 · 역 출입구 500m 이내", "", "",
    ]  # fmt: skip
