"""화면에만 쓰는 단지 사실 (web-design 7-2): 세대당 주차 · 공급면적. 틀린 값을 보여 주느니 비운다."""

import pandas as pd
from jegap_pipeline import facts
from jegap_pipeline.collect import register_area as ra


def _r(floor, kind, part, use, area, dong="203동", ho="1104"):
    return dict(dongNm=dong, hoNm=ho, flrNoNm=floor, exposPubuseGbCdNm=kind, mainAtchGbCdNm=part, etcPurps=use, area=area)


def test_supply_adds_wall_stairs_and_hall_only():
    # 헬리오시티 203동 1104호 (2026-12-16 실제 응답)
    rows = [
        _r("11층", "전유", "주건축물", "아파트", 84.95),
        _r("11층", "공용", "주건축물", "벽체", 8.51),
        _r("각층", "공용", "주건축물", "계단실,승강기,홀", 16.71),
        _r("지3-1층", "공용", "부속건축물", "지하주차장", 59.04),
        _r("1층", "공용", "부속건축물", "경로당", 0.16),
    ]
    assert ra.supply_m2(rows, 84.95) == 110.17


def test_supply_underground_counts_only_old_shelters():
    new = [
        _r("4층", "전유", "주건축물", "공동주택", 45.98),
        _r("각층", "공용", "주건축물", "계단실,홀", 25.0),
        _r("지8~지1", "공용", "주건축물", "지하계단실", 2.14),
    ]
    assert ra.supply_m2(new, 45.98) == 70.98  # 지하 계단은 기타공용
    old = [_r("1층", "전유", "주건축물", "아파트", 84.96), _r("", "공용", "주건축물", "계단", 10.92), _r("지층", "공용", "주건축물", "대피소", 6.35)]
    assert ra.supply_m2(old, 84.96) == 102.23  # 옛 아파트 공급면적에는 지하 대피소가 들어 있다


def test_supply_is_empty_without_common_rows_or_matching_unit():
    only = [_r("1층", "전유", "주건축물", "아파트", 49.45)]
    assert ra.supply_m2(only, 49.45) is None  # 1970년대 대장: 공용 줄이 없다 → 전용을 공급으로 쓰지 않는다
    assert ra.supply_m2(only, 84.95) is None
    # 호 이름만으로 찾으면 여러 동이 섞인다 → 전용면적이 맞는 한 집만
    mixed = [_r("1층", "전유", "주건축물", "아파트", 59.9, dong="1"), _r("각층", "공용", "주건축물", "계단", 9.0, dong="1"),
             _r("1층", "전유", "주건축물", "아파트", 84.9, dong="2"), _r("각층", "공용", "주건축물", "계단", 12.0, dong="2")]  # fmt: skip
    assert ra.supply_m2(mixed, 84.9) == 96.9


def _kapt(**k):
    return pd.DataFrame([{"lot": lot, "households": h, "parking": p, "supply_ratio": s} for lot, (h, p, s) in k.items()]).set_index("lot")


def test_parking_hides_values_that_two_sources_disagree_on():
    cx = pd.DataFrame(
        {
            "lot": ["A", "B", "C", "D", "E", "F", "G", "H"],
            "households": [1000, 1476, 4424, 3515, 100, 80, 200, 1340],
            "register": [1.33, 4.13, None, 0.28, 1.2, 2.6, None, 0.07],
        },
        index=["a", "b", "c", "d", "e", "f", "g", "h"],
    )
    kapt = _kapt(A=(1010, 1.30, None), B=(1476, 0.46, None), C=(4424, 0.68, None), D=(299, 1.66, None), G=(200, 5.83, None))
    p = facts.parking(cx, kapt)
    assert p["a"] == 1.33  # 두 자료가 맞음 → 대장 값
    assert pd.isna(p["b"])  # 가양6단지: 4.13 vs 0.46 → 모름
    assert p["c"] == 0.68  # 은마: 대장에 없음 → K-apt
    assert pd.isna(p["d"])  # 신구로자이: 세대수부터 3,515 vs 299 → 어느 쪽도 쓰지 않는다
    assert pd.isna(p["h"])  # 압구정 현대6차 0.07: 주차장이 일부만 적힌 대장
    assert p["e"] == 1.2 and pd.isna(p["f"]) and pd.isna(p["g"])  # 한 자료에만 있으면 0.3 ~ 1.5대만


def test_supply_shown_only_where_another_record_agrees():
    cols = ["lot", "pyeong", "area_m2", "supply_m2", "units", "wall", "floor_ratio"]
    units = pd.DataFrame(
        [
            ("A", 85, 85.0, 110.5, 10, False, None),  # K-apt 1.30과 일치
            ("A", 60, 60.0, 78.0, 10, False, None),
            ("B", 85, 85.0, 97.0, 10, True, 1.14),  # K-apt 1.253과 어긋남 → 연면적과 맞아도 숨김
            ("C", 85, 85.0, 110.0, 5, True, 1.30),  # K-apt 값이 이상해(2.3) 쓰지 않고 연면적 · 벽체 · 2003년으로 확인
            ("D", 85, 85.0, 110.0, 5, True, 1.30),  # 2002년 → 숨김
            ("E", 85, 85.0, None, 5, False, 1.30),
            ("F", 85, 85.0, 97.0, 5, False, 1.14),  # 벽체가 안 적힘
            ("G", 85, 85.0, 110.0, 5, True, 1.40),  # 연면적과 어긋남
            ("H", 85, 85.0, 110.0, 5, True, None),  # 연면적을 모름
        ],
        columns=cols,
    )
    built = pd.Series({"A": 1993, "B": 2015, "C": 2003, "D": 2002, "E": 2015, "F": 2015, "G": 2015, "H": 2015})
    got = facts.supply(units, built, _kapt(A=(1, None, 1.30), B=(1, None, 1.253), C=(1, None, 2.3)))
    assert got.set_index(["lot", "pyeong"])["supply_m2"].to_dict() == {("A", 85): 110.5, ("A", 60): 78.0, ("C", 85): 110.0}


def test_register_table_marks_wall_and_floor_ratio():
    rows = [_r("11층", "전유", "주건축물", "아파트", 84.95), _r("각층", "공용", "주건축물", "계단", 16.7)]
    assert ra.has_wall(rows + [_r("11층", "공용", "주건축물", "벽체", 8.5)], 84.95)
    assert not ra.has_wall(rows, 84.95) and not ra.has_wall(rows + [_r("지1층", "공용", "부속건축물", "벽체", 8.5)], 84.95)
    base = dict(sigunguCd="11110", bjdongCd="10100", platGbCd="0", bun="0001", mainAtchGbCdNm="주건축물")
    title = pd.DataFrame(
        [
            base | dict(ji="0000", mgmBldrgstPk=1, vlRatEstmTotArea=600.0),
            base | dict(ji="0000", mgmBldrgstPk=2, vlRatEstmTotArea=700.0),
            base | dict(ji="0000", mgmBldrgstPk=2, vlRatEstmTotArea=700.0),  # 같은 건물이 두 번
            base | dict(ji="0000", mgmBldrgstPk=3, vlRatEstmTotArea=90.0, mainAtchGbCdNm="부속건축물"),
            base | dict(ji="0001", mgmBldrgstPk=4, vlRatEstmTotArea=0.0),  # 연면적이 안 적힘 → 모름
        ]
    )
    price = pd.DataFrame({"lot": ["111101010000010000"] * 2 + ["111101010000010001"], "area_m2": [500.0, 500.0, 80.0]})
    assert ra.floor_ratio(title, price).to_dict() == {"111101010000010000": 1.3}


def test_kapt_table_reads_lot_parking_and_ratio():
    cols = ["kaptCode", "bjdCode", "kaptAddr", "hoCnt", "kaptdaCnt", "kaptMarea", "privArea", "kaptDongCnt"]
    rows = [
        ("K1", "1168010600", "서울특별시 강남구 대치동 316 은마", "4424.0", "6000.0", "440000", "340000", "28"),
        ("K2", "1168010600", "서울특별시 강남구 대치동 317-2 가", "", "", "", "0", ""),
    ]
    basic = pd.DataFrame(rows, columns=cols)
    detail = pd.DataFrame([dict(kaptCode="K1", kaptdPcnt="3021", kaptdPcntu=""), dict(kaptCode="K2", kaptdPcnt="", kaptdPcntu="")])
    k = facts.kapt_table(basic, detail)
    assert k.loc["116801060003160000", "dongs"] == 28
    assert k.loc["116801060003160000", "parking"].round(2) == 0.68 and k.loc["116801060003160000", "supply_ratio"].round(2) == 1.29
    assert pd.isna(k.loc["116801060003170002", "parking"]) and pd.isna(k.loc["116801060003170002", "supply_ratio"])


def test_households_adds_same_complex_on_neighbour_lots():
    """한 단지가 여러 필지에 걸치면 대장이 나뉜다: 상계주공4 98세대(거래 지번) + 2,038세대 = K-apt 2,136 (2026-12-26)."""

    def b(bun, dongs, name="상계주공아파트", year="19880101", units=100):
        return [dict(sigunguCd="11350", bjdongCd="10500", bun=bun, ji="0000", bldNm=name, dongNm=d, hhldCnt=units, useAprDay=year) for d in dongs]

    title = pd.DataFrame(
        b("0010", ["401동"]) + b("0011", ["402동", "403동"])  # 4단지: 거래 지번은 10
        + b("0020", ["101동"], "가") + b("0021", ["101동", "102동"], "나")  # 이웃이지만 다른 아파트
        + b("0030", ["1동"], "다") + b("0031", ["2동", "3동"], "다")  # 1 · 2단지: 31도 다른 이름으로 거래됨
        + b("0040", ["1동"], "라")  # K-apt가 오피스텔 호까지 셈
        + b("0050", ["1동"], "마") + b("0051", ["2동", "3동"], "마", year="20050101")  # 준공이 다름
        + b("0060", ["301동"], "바") + b("0061", ["302동", "303동"], "바")  # 고층 · 저층으로 나뉘어 거래되는 한 단지
    )  # fmt: skip
    lot = lambda bun: f"1135010500{bun}0000"  # noqa: E731
    cx = pd.DataFrame(
        [("10", "상계주공4(고층)", 100), ("20", "가", 100), ("30", "다1단지", 100), ("31", "다2단지", 200), ("40", "라", 100), ("50", "마", 100),
         ("60", "바3(고층)", 100), ("61", "바3(저층)", 200)],
        columns=["bun", "name", "households"],
    )  # fmt: skip
    cx["lot"] = ("00" + cx["bun"]).map(lot)
    kapt = pd.DataFrame({"households": 300.0, "dongs": 3.0}, index=[lot("00" + x) for x in ("10", "20", "30", "40", "50", "60")])
    got = facts.households(cx, title, kapt)
    assert got.tolist() == [300, 100, 100, 200, 100, 100, 300, 300]
    # K-apt의 동 수가 맞지 않거나 자료가 없으면 대장 값을 그대로 둔다
    assert facts.households(cx, title, kapt.assign(dongs=9.0)).tolist() == cx["households"].tolist()
    assert facts.households(cx, title, kapt.iloc[:0]).tolist() == cx["households"].tolist()
