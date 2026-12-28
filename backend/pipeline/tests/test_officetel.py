"""오피스텔 판 만들기: 보여 줄 층 · 비교해 줄 집 · 표 모양. 작은 자료로, 네트워크 · DB 없이."""

import numpy as np
import pandas as pd
from apt_core.models.grade import REASON_CHEAP
from jegap_pipeline import officetel

DAY = pd.Timestamp("2026-12-18")
LOT = {"법정동코드": "1150010200", "번지": "0001", "호": "0000"}


def _trades(rows):
    t = pd.DataFrame(rows, columns=["건물", "계약일", "면적", "층"])
    t["계약일"], t["면적키"] = pd.to_datetime(t["계약일"]), t["면적"].round()
    return t.assign(**LOT)


def _price(rows):
    return pd.DataFrame(rows, columns=["층", "면적키"]).astype(float).assign(**LOT)


def _floors(g, area):
    return g.loc[g["면적"] == area, "층"].tolist()


def test_floors_follow_base_price():
    """기준시가에 그 평형이 있는 층 + 거래된 층. 상가뿐인 1 ~ 2층은 지어내지 않는다."""
    t = _trades([("A", "2026-01-05", 20.12, 5), ("A", "2025-01-05", 20.12, 9), ("A", "2026-01-05", 33.0, 4)])
    g = officetel.grid(t, _price([(3, 20), (4, 20), (5, 20), (3, 59)]), DAY)
    assert _floors(g, 20.12) == [3, 4, 5, 9]  # 9층은 기준시가에 없어도 거래됐다
    assert _floors(g, 33.0) == list(range(1, 10))  # 기준시가에 없는 평형은 1층 ~ 건물의 거래 최고층
    assert (g["기준일"] == DAY).all() and set(LOT) <= set(g.columns)


def test_same_size_shares_floors():
    """소수점만 다른 면적은 한 평형 (화면의 평형 = 반올림 ㎡)."""
    t = _trades([("A", "2026-01-05", 20.12, 3), ("A", "2026-01-05", 19.98, 7)])
    g = officetel.grid(t, _price([]), DAY)
    g2 = officetel.grid(t, _price([(5, 20)]), DAY)
    assert _floors(g, 20.12) == _floors(g, 19.98) == list(range(1, 8))
    assert _floors(g2, 20.12) == _floors(g2, 19.98) == [3, 5, 7]


def test_only_five_years_of_trades():
    g = officetel.grid(_trades([("A", "2021-12-17", 20.0, 3), ("A", "2021-12-19", 30.0, 3)]), _price([]), DAY)
    assert g["면적"].unique().tolist() == [30.0]


def test_judgeable_is_one_year():
    """1년 안 같은 면적 거래가 있는 집만 비교한다 (사용자 결정 2026-12-20)."""
    n = 4
    rows = pd.DataFrame({"건물": "A", "면적": 20.0, "층": range(1, n + 1), "기준일": DAY})
    feat = pd.DataFrame({"직전경과일": [30, 365, 366, np.nan], "직전가": [1e4, 1e4, 1e4, np.nan], "직전층": [3, 3, 3, np.nan]})
    seg = pd.DataFrame({"직전": "x", "흐름": "±3%"}, index=range(n))
    band = pd.DataFrame({"lo": -0.1, "hi": 0.1}, index=range(n))
    f = officetel.fair_rows(rows, feat, np.full(n, np.log(500.0)), seg, band, np.zeros(n, bool))
    assert f["judgeable"].tolist() == [True, True, False, False]
    assert f["reference_reason"].tolist() == ["", "", officetel.REASON, officetel.REASON]
    assert (f["fair_price"] == 10000).all() and f["range_low"].iloc[0] == round(10000 * np.exp(-0.1))
    assert f["last_price"].iloc[0] == f["last_price_adjusted"].iloc[0] == 10000 and f["index_change"].isna().all()  # 지수 보정은 하지 않는다


def test_cheap_last_trade_is_reference_only():
    """직전 거래가 이상하게 싸면 참고용 (사용자 결정 2026-12-29). 1년 넘은 집은 1년 사유가 먼저다."""
    rows = pd.DataFrame({"건물": "A", "면적": 20.0, "층": [1, 2, 3], "기준일": DAY})
    feat = pd.DataFrame({"직전경과일": [30.0, 30.0, 400.0], "직전가": 1e4, "직전층": 3.0})
    seg, band = pd.DataFrame({"직전": "x", "흐름": "±3%"}, index=range(3)), pd.DataFrame({"lo": -0.1, "hi": 0.1}, index=range(3))
    f = officetel.fair_rows(rows, feat, np.full(3, np.log(500.0)), seg, band, np.array([True, False, True]))
    assert f["judgeable"].tolist() == [False, True, False]
    assert f["reference_reason"].tolist() == [REASON_CHEAP, "", officetel.REASON]


def test_building_rows():
    b = pd.DataFrame({"구": "강서구", "위도": 37.5, "경도": 126.8, "준공": [2020.0, np.nan], "연식": [6.0, np.nan], "호수": [200.0, np.nan],
                      "최고층": [15.0, 9.0], "역거리": [100.0, 900.0], "법정동코드": "1150010200"}, index=["11500-O1", "11500-O2"])  # fmt: skip
    raw = pd.DataFrame({"건물": ["11500-O1", "11500-O2"], "umdNm": "등촌동", "jibun": ["1", "2-3"], "offiNm": ["가", "(2-3)"]})
    c = officetel.building_rows(b, raw).set_index("complex_id")
    assert c["name"].tolist() == ["가", "등촌동 2-3"]  # 이름이 지번뿐인 건물
    assert c["address_jibun"].tolist() == ["등촌동 1", "등촌동 2-3"] and c["dong_code"].iloc[0] == "11500102"
    assert c["households"].tolist() == [200, pd.NA] or (c["households"].iloc[0] == 200 and pd.isna(c["households"].iloc[1]))
    assert c["tags"].tolist() == ["150실 이상 · 준신축 · 역 출입구 250m 이내", ""]


def test_trade_rows_keep_cancelled_and_number_repeats():
    """해제 거래도 남기고(건수 표시), 같은 날 같은 값 여러 건은 순번으로 나눈다. 해제가 나중에 붙어도 같은 줄이다."""
    r = dict(sggCd="11500", sggNm="강서구", umdNm="등촌동", jibun="1", offiNm="가", excluUseAr="20.1", dealYear="2026", dealMonth="12", dealDay="3",
             dealAmount="12,000", floor="3", buildYear="2015", cdealType=None, cdealDay=None, dealingGbn="중개거래")  # fmt: skip
    raw = pd.DataFrame([r, r, r | {"cdealType": "O", "cdealDay": "26.12.10", "dealingGbn": None}]).assign(계약일=pd.Timestamp("2026-12-03"), 거래금액=12000)
    t = officetel.trade_rows(raw, DAY.date())
    assert t["trade_key"].is_unique and t["cancelled"].tolist() == [False, False, True] and t["trade_type"].tolist() == ["중개거래", "중개거래", None]
    assert str(t["cancel_date"].iloc[2]) == "2026-12-10"
    later = raw.assign(cdealType=["O", None, "O"])
    assert officetel.trade_rows(later, DAY.date())["trade_key"].tolist() == t["trade_key"].tolist()
