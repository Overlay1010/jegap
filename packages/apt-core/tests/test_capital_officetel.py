"""경기 · 인천 오피스텔 (apt_core.capital_officetel): 자료 읽기와 80% 범위 규칙 (노트북 capital_officetel/01 · 03)."""

import numpy as np
import pandas as pd
import pytest
from apt_core import capital_officetel as co
from apt_core import officetel as of
from conftest import ROOT

JUNE = pd.Period("2026-06")
GG, IC = "경기도 부천시", "인천광역시 부평구"


def residuals(rows):
    d = pd.DataFrame(rows, columns=["월", "구", "r", "직전경과일", "화면", "통째"])
    return d.assign(월=pd.PeriodIndex(d["월"], freq="M"), 직전="180일 안", 흐름="±3%", 거래유형="중개거래")


def test_size_compares_within_the_province():
    """시군구 크기 = 지난 12달 비교해 줄 집의 틀린 크기 ÷ 그 시도 평균, 100건만큼 1로 당김."""
    one = lambda gu, r, month="2026-04", days=90, shown=True: (month, gu, r, days, shown, False)  # noqa: E731
    ref = residuals(
        [one(GG, 0.15)] * 100
        + [one("경기도 구리시", -0.05)] * 100
        + [one(IC, 0.3)] * 100  # 인천은 모두 더 크게 틀리지만 인천끼리 견주면 1이다
        + [one("경기도 구리시", 9.0, "2026-05"), one("경기도 구리시", 9.0, "2025-04"), one("경기도 구리시", 9.0, shown=False)]
    )
    q = pd.DataFrame({"구": [GG, "경기도 구리시", IC, "경기도 연천군"], "직전경과일": 30.0, "화면": True})
    assert co.size(q, ref, JUNE) == pytest.approx([1.25, 0.75, 1.0, 1.0])


def test_size_grows_with_the_age_of_the_last_trade():
    """1년 안 거래가 없는 집 = 경과 묶음마다 (틀린 크기 ÷ 그런 집 전체 평균), 100건만큼 1로 당김. 통째로 넘긴 거래는 세지 않는다."""
    one = lambda days, r, bulk=False: ("2026-04", GG, r, days, True, bulk)  # noqa: E731
    ref = residuals([one(400, 0.1)] * 100 + [one(1200, 0.3)] * 100 + [one(np.nan, 0.2)] * 100 + [one(1200, 9.0, True)] * 5)
    q = pd.DataFrame({"구": GG, "직전경과일": [366.0, 1096.0, np.nan, 800.0, 365.0, 1096.0], "화면": [True] * 5 + [False]})
    assert co.size(q, ref, JUNE) == pytest.approx([0.75, 1.25, 1.0, 1.0, 1.0, 1.0])


def test_band_scales_back_to_each_home():
    """잔차를 그달 크기로 나눠 분위수를 내고, 물어본 집의 크기를 다시 곱한다. 30건이 안 되는 시도 칸은 두 시도를 합친 칸의 값을 쓴다."""
    rng = np.random.default_rng(0)
    months = pd.period_range("2025-01", "2026-04", freq="M").astype(str)
    ref = residuals([(m, gu, r, 90, True, False) for m in months for gu, s in ((GG, 0.1), ("경기도 구리시", 0.02)) for r in rng.normal(0, s, 200)])
    few = residuals([("2026-04", IC, 0.9, 90, True, False)] * 3)
    ref = pd.concat([ref, few], ignore_index=True)
    rows = pd.DataFrame({"구": [GG, "경기도 구리시", IC]}, index=[5, 6, 7])
    seg = pd.DataFrame({"직전": "180일 안", "흐름": "±3%"}, index=rows.index)
    got = co.scaled_band(rows, pd.DataFrame({"직전경과일": 90.0}, index=rows.index), seg, ref, JUNE)
    assert got.index.tolist() == [5, 6, 7] and got["hi"][5] > 2.5 * got["hi"][6] and got["hi"][7] < 0.5
    assert (got["lo"] < 0).all()


def test_features_take_the_district_list_from_the_source():
    """구 이름표가 서울 25개 구로 고정돼 있으면 경기 · 인천은 구 입력이 통째로 빈다."""
    t = pd.DataFrame(
        {
            "건물": ["41190-O1"],
            "구": [GG],
            "법정동코드": ["4119010100"],
            "번지": ["0001"],
            "호": ["0000"],
            "위도": [37.5],
            "경도": [126.8],
            "준공": [2010.0],
            "면적": [20.0],
            "면적키": [20.0],
            "층": [3],
            "계약일": pd.to_datetime(["2025-01-02"]),
            "거래금액": [1e4],
            "거래유형": ["중개거래"],
            "㎡당": [500.0],
            "기준시가㎡당": [300.0],
        }
    )
    rents = pd.DataFrame({"계약일": pd.to_datetime([]), "deposit": [], "monthlyRent": [], "건물": [], "면적": [], "면적키": []})
    price = pd.DataFrame({"연도": [2025], "법정동코드": ["4119010100"], "번지": ["0001"], "호": ["0000"], "층": [3], "면적키": [20.0], "고시㎡당": [300.0]})
    src = {"trades": t, "past": t.iloc[:0], "rents": rents, "levels": of.price_levels(price), "gu": [GG, IC]}
    f = of.features(t.assign(기준일=pd.Timestamp("2025-06-01")), src)
    assert f["구c"].tolist() == [GG] and f["구c"].cat.categories.tolist() == [GG, IC]


def raw(**more):
    d = {"sggCd": "28237", "umdNm": "부평동", "jibun": "10-2", "offiNm": "가나", "sggNm": "부평구", "excluUseAr": "20.4", "floor": "3", "buildYear": "2010"}
    d |= {"dealYear": "2026", "dealMonth": "9", "dealDay": "3", "dealAmount": "12,000", "dealingGbn": "중개거래", "cdealType": None, "cdealDay": None}
    return d | more


@pytest.fixture
def folders(tmp_path):
    merged = tmp_path / "merged"
    merged.mkdir()
    pd.DataFrame([raw(), raw(cdealType="O"), raw(jibun=None, offiNm="지번없음")], dtype="string").to_parquet(merged / "offi_trade.parquet")
    r = {"sggCd": "28237", "umdNm": "부평동", "jibun": "10-2", "offiNm": "가나", "excluUseAr": "20.4", "deposit": "1,000", "monthlyRent": "50"}
    pd.DataFrame([r | {"dealYear": "2026", "dealMonth": "8", "dealDay": "30"}], dtype="string").to_parquet(merged / "offi_rent.parquet")
    return merged, ROOT / "data" / "capital"


def test_read_makes_the_same_shape_as_seoul(folders):
    src = co.read(*folders)
    t = src["trades"]
    assert len(t) == 2  # 해제 거래는 뺀다
    assert t.loc[0, ["구", "거래금액", "번지", "호", "면적키", "층"]].tolist() == [IC, 12000, "0010", "0002", 20.0, 3]
    assert t.loc[0, "법정동코드"].startswith("28237") and t.loc[0, "계약일"] == pd.Timestamp("2026-09-03") and pd.isna(t.loc[1, "번지"])
    assert src["rents"].loc[0, ["deposit", "monthlyRent"]].tolist() == [1000, 50] and src["rents"].loc[0, "건물"] == t.loc[0, "건물"]
    assert src["price"]["연도"].nunique() == 1 and src["price"]["전용"].notna().all() and src["past"]["계약일"].max() < pd.Timestamp("2021-01-01")


def test_read_stops_at_an_unknown_district(folders):
    merged, tables = folders
    pd.DataFrame([raw(sggCd="28999")], dtype="string").to_parquet(merged / "offi_trade.parquet")
    with pytest.raises(ValueError, match="28999"):
        co.read(merged, tables)
