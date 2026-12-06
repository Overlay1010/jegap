"""② 수집: API 응답 → 손으로 받던 파일 배치 변환이 apt-core 읽기 함수로 그대로 읽히는지 (네트워크 없음).
실제 API 값 대조(겹치는 기간 전부 같음)는 수집 폴더를 만든 뒤 따로 한다 — 2026-12-03 결과는 docs/v4-design.md 5-10."""

import pandas as pd
import pytest
from apt_core.features import market_leading as ml
from apt_core.features import rate
from jegap_pipeline.collect import molit, stats

MONTHS = pd.period_range("2020-12", "2021-03", freq="M")


def _table(paths: list[str], base: float) -> pd.DataFrame:
    return pd.DataFrame([{"경로": p, "기준월": m, "값": base * (1 + 0.01 * i) ** k} for i, p in enumerate(paths, 1) for k, m in enumerate(MONTHS)])


def test_rone_price_csv_reads_back_with_official_rounding(tmp_path):
    t = _table(["서울>강북지역>도심권>종로구", "서울>강남지역>동남권>강남구", "서울"], 100.123456)
    path = tmp_path / "p.csv"
    stats.rone_price_csv(t, "2021-01").to_csv(path, index=False, header=False, encoding="utf-8-sig")
    got = ml.clean_price(ml.read_rone_csv(path), "매매").set_index(["자치구", "기준월"])
    assert sorted(got.index.get_level_values(0).unique()) == ["강남구", "종로구"]  # 시도 · 권역 행은 읽기 함수가 버린다
    w = t[t["경로"].str.endswith("종로구")].set_index("기준월")["값"]
    jan = got.loc[("종로구", pd.Period("2021-01", "M"))]
    assert jan["매매가격지수"] == round(w[pd.Period("2021-01", "M")], 2)
    # 증감률 = 전체 자릿수 지수의 전월 대비 % 를 둘째 자리 반올림 (첫 달은 한 달 앞 지수로)
    assert jan["매매가격지수_전월증감률"] == round((w[pd.Period("2021-01", "M")] / w[pd.Period("2020-12", "M")] - 1) * 100, 2)
    assert pd.Period("2020-12", "M") not in got.index.get_level_values(1)


def test_rone_supply_csv_pads_region_levels(tmp_path):
    t = _table(["서울", "서울>강북지역", "서울>강북지역>도심권"], 101.0)
    path = tmp_path / "s.csv"
    stats.rone_supply_csv(t).to_csv(path, index=False, header=False, encoding="utf-8-sig")
    got = ml.clean_supply(ml.read_rone_csv(path), "매매수급지수")
    assert set(map(tuple, got[["시도", "대권역", "권역"]].drop_duplicates().to_numpy())) == {
        ("서울", "서울", "서울"),
        ("서울", "강북지역", "강북지역"),
        ("서울", "강북지역", "도심권"),
    }
    assert got["매매수급지수"].round(1).equals(got["매매수급지수"])  # 손으로 받은 CSV처럼 소수 첫째 자리


def test_ecos_files_read_back(tmp_path):
    s = pd.Series({"2020-12": 0.5, "2021-01": 0.5, "2021-02": 0.75})
    loan = {"주택담보대출": s + 2, "전세자금대출": s + 1.5}
    stats._rate_csv("기준금리", {"한국은행 기준금리": s}, "연%").to_csv(tmp_path / "b.csv", index=False)
    stats._rate_csv("대출금리", loan, "연리%").to_csv(tmp_path / "l.csv", index=False)
    r = rate.monthly_rates(pd.read_csv(tmp_path / "b.csv"), pd.read_csv(tmp_path / "l.csv")).set_index("거래월일자")
    assert r.loc["2021-02-01", "기준금리"] == 0.75 and r.loc["2021-02-01", "주담대금리"] == 2.75 and r.loc["2021-02-01", "전세대출금리"] == 2.25
    stats._bok_xlsx("CCSI", s * 100, tmp_path / "c.xlsx")
    b = ml.clean_bok(pd.read_excel(tmp_path / "c.xlsx", header=None), "CCSI")
    assert b["CCSI"].tolist() == [50.0, 50.0, 75.0] and str(b["기준월"].iloc[-1]) == "2021-02"


@pytest.mark.parametrize("amount", ["89,500", " 89500 "])
def test_trade_frame_matches_publicdatareader_types(amount):
    rows = [{"sggCd": "11110", "aptNm": "가", "dealAmount": amount, "excluUseAr": "59.36", "dealYear": "2026", "dealMonth": "6", "dealDay": "17",
             "floor": "4", "buildYear": "2000", "cdealType": None}]  # fmt: skip
    df = molit.trade_frame(rows)
    assert list(df.columns) == list(molit.TRADE_KO.values())
    assert df.loc[0, "거래금액"] == 89500 and str(df["거래금액"].dtype) == "Int64" and df.loc[0, "전용면적"] == 59.36
    assert df.loc[0, "해제여부"] == "None" and df.loc[0, "등기일자"] == "nan"  # 노트북 CSV 왕복에서 둘 다 결측 → 'nan' 문자열


def test_boundary_simplify_rounds_and_keeps_fields():
    from jegap_pipeline.collect import boundary

    sq = {"type": "Polygon", "coordinates": [[[127.0, 37.0], [127.0000012345, 37.5], [127.5, 37.5], [127.5, 37.0], [127.0, 37.0]]]}
    out = boundary.simplify([{"geometry": sq, "properties": {"sig_cd": "11110", "sig_kor_nm": "종로구", "extra": 1}}], ["sig_cd", "sig_kor_nm"])
    f = out["features"][0]
    assert f["properties"] == {"sig_cd": "11110", "sig_kor_nm": "종로구"} and out["attribution"] == boundary.ATTRIBUTION
    assert all(round(x, 5) == x for ring in f["geometry"]["coordinates"] for pt in ring for x in pt)
