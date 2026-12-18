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


def test_supply_shown_only_where_kapt_agrees_or_building_is_new():
    units = pd.DataFrame(
        [
            ("A", 85, 85.0, 110.5, 10),
            ("A", 60, 60.0, 78.0, 10),
            ("B", 85, 85.0, 97.0, 10),
            ("C", 85, 85.0, 110.0, 5),
            ("D", 85, 85.0, 103.0, 5),
            ("E", 85, 85.0, None, 5),
        ],
        columns=["lot", "pyeong", "area_m2", "supply_m2", "units"],
    )
    built = pd.Series({"A": 1993, "B": 1993, "C": 2010, "D": 1993, "E": 1975})
    got = facts.supply(units, built, _kapt(A=(1, None, 1.30), B=(1, None, 1.253), C=(1, None, 2.3)))
    assert got.set_index(["lot", "pyeong"])["supply_m2"].to_dict() == {("A", 85): 110.5, ("A", 60): 78.0, ("C", 85): 110.0}
    # A 1.30 일치 · B 1.14 vs 1.253 → 숨김 · C는 K-apt 값이 이상해(2.3) 쓰지 않고 2000년 이후라 표시 · D는 맞댈 값이 없는 옛 단지 → 숨김


def test_kapt_table_reads_lot_parking_and_ratio():
    cols = ["kaptCode", "bjdCode", "kaptAddr", "hoCnt", "kaptdaCnt", "kaptMarea", "privArea"]
    rows = [
        ("K1", "1168010600", "서울특별시 강남구 대치동 316 은마", "4424.0", "6000.0", "440000", "340000"),
        ("K2", "1168010600", "서울특별시 강남구 대치동 317-2 가", "", "", "", "0"),
    ]
    basic = pd.DataFrame(rows, columns=cols)
    detail = pd.DataFrame([dict(kaptCode="K1", kaptdPcnt="3021", kaptdPcntu=""), dict(kaptCode="K2", kaptdPcnt="", kaptdPcntu="")])
    k = facts.kapt_table(basic, detail)
    assert k.loc["116801060003160000", "parking"].round(2) == 0.68 and k.loc["116801060003160000", "supply_ratio"].round(2) == 1.29
    assert pd.isna(k.loc["116801060003170002", "parking"]) and pd.isna(k.loc["116801060003170002", "supply_ratio"])
