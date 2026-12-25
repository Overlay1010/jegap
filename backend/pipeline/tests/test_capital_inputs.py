"""경기 · 인천 나머지 재료: 다른 지역이 섞이거나 빠진 지역을 조용히 넘기지 않는다."""

import zipfile

import pandas as pd
import pytest
from jegap_pipeline.collect import capital_inputs as ci


def meta(rows):
    return pd.DataFrame(
        [("A", "행정구역(시군구)별", c, n) for c, n in rows] + [("ITEM", "항목", "T1", "세대수")], columns=["OBJ_ID", "OBJ_NM", "ITM_ID", "ITM_NM"]
    )


def test_kosis_picks_sido_and_every_district_under_it():
    m = meta([("11", "서울특별시"), ("11680", "강남구"), ("28", "인천광역시"), ("28275", "서해구"), ("41", "경기도"), ("41135", "분당구"), ("30170", "서구")])
    assert ci.capital_codes(m) == ("A", ["28", "28275", "41", "41135"])
    # 주택총조사는 읍 · 면 · 동까지 있고 시도 번호도 다르다 (31 = 경기)
    m = meta([("23", "인천광역시"), ("23080", "서구"), ("2308051", "검암동"), ("31", "경기도"), ("31023", "분당구"), ("3102351", "분당동")])
    assert ci.capital_codes(m) == ("A", ["23", "23080", "31", "31023"])
    with pytest.raises(ValueError, match="경기도"):
        ci.capital_codes(meta([("28", "인천광역시"), ("28275", "서해구")]))


def make_zip(path, files):
    with zipfile.ZipFile(path, "w") as z:
        for name, text, enc in files:
            z.writestr(name, text.encode(enc))
    return path


@pytest.mark.parametrize("enc", ["utf-8-sig", "cp949"])
def test_store_zip_keeps_education_in_the_two_regions(tmp_path, enc):
    head = "상가업소번호,상호명,상권업종대분류코드,상권업종중분류코드,상권업종소분류코드,상권업종소분류명,시도명,시군구코드,시군구명,행정동명,경도,위도,기타\n"
    row = "{},{},{},P105,P10501,입시·교과학원,{},41135,성남시 분당구,정자동,127.1,37.3,x\n"
    gg = head + row.format("1", "가학원", "P1", "경기도") + row.format("2", "나식당", "I2", "경기도")
    ic = head + row.format("3", "다학원", "P1", "인천광역시")
    seoul = head + row.format("4", "라학원", "P1", "서울특별시")
    z = make_zip(tmp_path / "s.zip", [("상가_경기_202609.csv", gg, enc), ("상가_인천_202609.csv", ic, enc), ("상가_서울_202609.csv", seoul, enc)])
    d = ci.education(z)
    assert d["상가업소번호"].tolist() == ["1", "3"]
    assert d["시도업소수"].tolist() == [2, 1]
    z = make_zip(tmp_path / "t.zip", [("상가_경기_202609.csv", gg, enc)])
    with pytest.raises(ValueError, match="인천"):
        ci.education(z)


def test_official_price_keeps_text_and_checks_the_year(tmp_path):
    head = "기준연도,기준월,법정동코드,시도,시군구,단지명,동명,호명,전용면적,공시가격,단지코드,모르는칸\n"
    text = head + "2026,1,4113510300,경기도,성남시 분당구,가,101,0101,84.90,900000000,7,z\n2026,1,1168010100,서울특별시,강남구,나,1,1,59.1,1,8,z\n"
    text += "2026,1,2827510100,인천광역시,서해구,다,1,2,59.10,300000000,9,z\n"
    z = make_zip(tmp_path / "p.zip", [("공시가격.csv", text, "utf-8"), ("샘플.csv", head, "utf-8")])
    d = ci.official_price(z, 2026)
    assert d["단지명"].tolist() == ["가", "다"] and d.iloc[0]["호명"] == "0101" and d.iloc[0]["전용면적"] == "84.90"
    assert "모르는칸" not in d
    with pytest.raises(ValueError, match="2025"):
        ci.official_price(z, 2025)


def test_file_versions_are_not_downloaded_twice_and_the_zip_is_removed(monkeypatch, tmp_path):
    class Fake:
        asked = 0

        def versions(self):
            return [{"name": "x_20260930", "day": "20260930"}, {"name": "x_20191231", "day": "20191231"}, {"name": "카페", "day": None}]

        def download(self, v, folder):
            Fake.asked += 1
            p = folder / v["day"]
            p.write_bytes(b"zip")
            return p

    monkeypatch.setattr(ci.datago, "Dataset", lambda pk: Fake())
    seen = []
    take = lambda p, v: seen.append(v["day"]) or pd.DataFrame({"a": ["1"]})  # noqa: E731
    for _ in range(2):
        ci.each_version("1", tmp_path, lambda v: v["day"][:6] if (v["day"] or "") >= "2020" else None, take)
    assert seen == ["20260930"] and Fake.asked == 1
    assert [p.name for p in tmp_path.iterdir()] == ["202609.parquet"]


def test_gyeonggi_posts_keep_quarter_and_upload_day():
    row = (
        """<tr onclick="selectBoardContent('{}','5318')"><td>48</td><td class="text-left">{}</td><td><img alt="x"></td><td>과</td><td>{}</td><td>1</td></tr>"""
    )
    html = row.format("11882", "경기도 정비사업 추진 현황(2026년 3분기)", "2026-10-19") + row.format("7", "공지", "2026-01-01")
    assert ci.gg_posts(html) == [("11882", "2026q3", "2026-10-19")]


def test_incheon_posts_keep_only_monthly_status():
    a = '<a href="board_inscr.do?bbs_id=B&ntt_id={}&page=1">\n <span>{}</span></a>'
    html = a.format("1336", "인천광역시 도시정비사업 추진현황(2026.11월말 기준)") + a.format("1332", "2026년 제10회 정비사업 통합심의위원회 개최 결과 공개")
    assert ci.incheon_posts(html) == [("1336", "202611")]


def test_a_dropped_connection_is_retried_but_captcha_stops(monkeypatch, tmp_path):
    replies = [ci.requests.ConnectTimeout("끊김"), None, RuntimeError("CAPTCHA")]

    class Fake:
        def versions(self):
            return [{"day": "20260930"}, {"day": "20260630"}]

        def download(self, v, folder):
            if e := replies.pop(0):
                raise e
            (p := folder / "raw").write_bytes(b"")
            return p

    monkeypatch.setattr(ci.datago, "Dataset", lambda pk: Fake())
    waits = []
    monkeypatch.setattr(ci.time, "sleep", waits.append)
    with pytest.raises(RuntimeError, match="CAPTCHA"):
        ci.each_version("1", tmp_path, lambda v: v["day"][:6], lambda p, v: pd.DataFrame({"a": ["1"]}))
    assert 600 in waits
    assert [p.name for p in tmp_path.iterdir()] == ["202609.parquet"]


def _addr(code="4159710900", dong="목동", kind="REGION_ADDR", y="37.18"):
    return {"address_type": kind, "address": {"b_code": code, "region_3depth_name": dong}, "y": y, "x": "127.12"}


def _place(address, category="부동산 > 주거시설 > 아파트"):
    return {"address_name": address, "category_name": category, "y": "37.3", "x": "127.0"}


BUILDING = {"sggCd": "41597", "umdNm": "목동", "jibun": "485", "name": "한신더휴", "gu": "경기도 화성시 동탄구", "road": "동탄순환대로20길 70"}


def _kakao(monkeypatch, answers):
    asked = []
    monkeypatch.setattr(ci.places, "kakao", lambda endpoint, query: asked.append((endpoint, query)) or answers.get(query, []))
    return asked


def test_coord_by_lot(monkeypatch):
    asked = _kakao(monkeypatch, {"경기도 화성시 동탄구 목동 485": [_addr()]})
    assert ci.locate(BUILDING) == (37.18, 127.12, "지번")
    assert len(asked) == 1


def test_coord_refuses_other_town_and_town_center(monkeypatch):
    """다른 동 · 다른 시군구, 번지 없이 동만 맞은 결과는 쓰지 않고 도로명으로 넘어간다."""
    for wrong in (_addr(dong="신동"), _addr(code="4159510900"), _addr(kind="REGION")):
        _kakao(monkeypatch, {"경기도 화성시 동탄구 목동 485": [wrong], "경기도 화성시 동탄구 동탄순환대로20길 70": [_addr(kind="ROAD_ADDR", y="37.19")]})
        assert ci.locate(BUILDING) == (37.19, 127.12, "도로명")


def test_coord_by_road_even_if_the_town_border_moved(monkeypatch):
    """택지 개발로 동 경계가 바뀐 단지: 도로명 + 건물 번호는 시군구 안에 하나뿐이라 동이 달라도 쓴다. 시군구가 다르면 안 쓴다."""
    b = {"sggCd": "41220", "gu": "경기도 평택시", "umdNm": "동삭동", "jibun": "가-", "name": "힐스테이트지제역", "road": "지제동삭1로 91"}
    hit = {"address_type": "ROAD_ADDR", "address": {"b_code": "4122012000", "region_3depth_name": "세교동"}, "y": "37.02", "x": "127.07"}
    monkeypatch.setattr(ci.places, "kakao", lambda e, q: [hit] if e == "address" else [])
    assert ci.locate(b) == (37.02, 127.07, "도로명(다른 동)")
    assert ci.locate(b | {"road": "지제동삭1로"})[2] == "실패"  # 건물 번호가 없으면 길 한가운데일 수 있다
    hit["address"]["b_code"] = "4159012000"
    assert ci.locate(b)[2] == "실패"


def test_coord_by_name_when_lot_is_a_block(monkeypatch):
    """지번이 '가-' · 'BL-7'이면 지번으로 묻지 않는다. 이름은 같은 동의 아파트 · 오피스텔만 (중개소 제외)."""
    b = {**BUILDING, "jibun": "BL-7", "road": None}
    found = [
        _place("경기 화성시 동탄구 목동 1", "부동산 > 부동산서비스 > 부동산중개업"),
        _place("경기 화성시 동탄구 신동 2"),
        _place("경기 화성시 동탄구 목동 485"),
    ]
    asked = _kakao(monkeypatch, {"경기도 화성시 동탄구 목동 한신더휴": found})
    assert ci.locate(b) == (37.3, 127.0, "이름")
    assert [e for e, _ in asked] == ["keyword"]
    _kakao(monkeypatch, {})
    assert ci.locate(b) == (None, None, "실패")


def test_buildings_latest_deal_per_complex(tmp_path):
    apt = {"aptSeq": "1-1", "sggCd": "41597", "umdNm": "목동", "jibun": "485"}
    trade = {**apt, "roadNm": "동탄순환대로20길", "roadNmBonbun": "00070", "roadNmBubun": "00002"}
    rows = {
        "apt_trade/41597_202001": [{**trade, "aptNm": "옛이름"}],
        "apt_trade/41597_202611": [{**trade, "aptNm": "새이름"}],
        "apt_trade/41597_202610": [],
        "apt_rent/41597_202611": [{**apt, "aptNm": "x", "roadnm": "동탄순환대로20길 70"}, {**apt, "aptSeq": "1-2", "aptNm": "전세만", "roadnm": None}],
        "offi_trade/41597_202611": [{"sggCd": "41597", "umdNm": "목동", "jibun": None, "offiNm": "가오피스텔"}],
        "offi_rent/41597_202611": [{"sggCd": "41597", "umdNm": "목동", "jibun": "7", "offiNm": "나오피스텔"}],
    }
    for name, r in rows.items():
        (tmp_path / name).parent.mkdir(exist_ok=True)
        pd.DataFrame(r, dtype="string").to_parquet(tmp_path / f"{name}.parquet")
    b = ci.buildings(tmp_path).set_index("key")
    assert b.loc["1-1", ["name", "road", "kind"]].tolist() == ["새이름", "동탄순환대로20길 70-2", "apt"]
    assert sorted(b.index) == ["1-1", "1-2", "41597|목동|7|나오피스텔", "41597|목동||가오피스텔"]


def test_officetel_base_price_keeps_officetels_in_the_two_regions(tmp_path):
    from openpyxl import Workbook

    head = ["상가종류코드", "법정동코드", "번지", "호", "건물층구분코드", "상가건물층주소", "고시가격(원)", "전용면적(㎡)", "공유면적", "기타"]
    rows = [
        ["오피스텔", "4113510900", "10", "1", "지상층", "3", "1500000", "24.5", "20", "x"],
        ["상가", "4113510900", "10", "1", "지상층", "1", "1", "1", "1", "x"],
        ["오피스텔", "1168010100", "7", "0", "지상층", "3", "2", "2", "2", "x"],
        ["오피스텔", "2818510600", "5", "0", "지상층", "9", "900000", "30", "18", "x"],
    ]
    wb = Workbook()
    for r in [head, *rows[:2]]:
        wb.active.append(r)
    second = wb.create_sheet()
    for r in [head, *rows[2:]]:
        second.append(r)
    wb.save(tmp_path / "a.xlsx")
    z = tmp_path / "x.zip"
    with zipfile.ZipFile(z, "w") as f:
        f.write(tmp_path / "a.xlsx", "a.xlsx")
        f.writestr("code.csv", "법정동코드,이름\n4113510900,정자동\n".encode("cp949"))  # 함께 든 코드표는 건너뛴다
    d = ci.officetel_price(z)
    assert d["법정동코드"].tolist() == ["4113510900", "2818510600"] and d["고시가격"].tolist() == ["1500000", "900000"]
    plain = tmp_path / "y.zip"  # 2020년 판은 이름만 zip인 CSV
    plain.write_bytes("\n".join(",".join(r) for r in [head, *rows]).encode("cp949"))
    assert ci.officetel_price(plain)["고시가격"].tolist() == ["1500000", "900000"]
    plain.write_bytes("\n".join(",".join(r) for r in [head, rows[2]]).encode("cp949"))
    with pytest.raises(ValueError, match="경기"):
        ci.officetel_price(plain)


def test_schools_asks_every_district_and_drops_the_same_school_twice(monkeypatch, tmp_path):
    asked = []

    def answer(url, params=None, **_):
        asked.append((params["apiType"], params["sggCode"], params["schulKndCode"], params.get("pbanYr")))
        if params["sggCode"] == "28110":
            body = {"resultCode": "fail", "resultMsg": "해당 시도 및 시군구에 데이터가 존재하지 않습니다."}
        else:  # 화성시(옛 코드)와 동탄구(새 코드)가 같은 학교를 준다
            body = {
                "resultCode": "success",
                "list": [{"SCHUL_CODE": "S" + params["schulKndCode"], "SCHUL_KND_SC_CODE": params["schulKndCode"], "COL_S_SUM": 375}],
            }
        return type("R", (), {"json": lambda self: body})()

    monkeypatch.setattr(ci, "get", answer)
    monkeypatch.setattr(ci, "key", lambda name: "k")
    monkeypatch.setattr(ci, "school_districts", lambda: ["28110", "41590", "41597"])
    ci.schools(tmp_path, pd.Period("2025-11"))
    basic, size = pd.read_parquet(tmp_path / "basic.parquet"), pd.read_parquet(tmp_path / "size.parquet")
    assert len(basic) == 3 and set(basic["SCHUL_KND_SC_CODE"]) == {"02", "03", "04"}
    assert len(size) == 6 and set(size["기준연도"]) == {2024, 2025}
    assert ("0", "41597", "02", None) in asked and ("09", "41597", "02", "2025") in asked


def test_schools_stops_on_an_unknown_answer(monkeypatch, tmp_path):
    monkeypatch.setattr(ci, "get", lambda *a, **k: type("R", (), {"json": lambda self: {"resultCode": "fail", "resultMsg": "인증키 오류"}})())
    monkeypatch.setattr(ci, "key", lambda name: "k")
    monkeypatch.setattr(ci, "school_districts", lambda: ["41597"])
    with pytest.raises(RuntimeError, match="인증키 오류"):
        ci.schools(tmp_path, pd.Period("2025-11"))


def test_school_coords_ask_only_full_road_addresses(monkeypatch, tmp_path):
    (tmp_path / "schools").mkdir()
    road = ["경기도 구리시 왕숙천로 339", "경기도 의정부시 동일로454번길", None]
    pd.DataFrame({"SCHUL_CODE": ["S1", "S2", "S3"], "SCHUL_RDNMA": road}).to_parquet(tmp_path / "schools" / "basic.parquet")
    asked = _kakao(monkeypatch, {road[0]: [{"y": "37.605", "x": "127.146", "address_type": "ROAD_ADDR"}]})
    ci.school_coords(tmp_path / "school_coords", pd.Period("2025-11"))
    d = pd.read_parquet(tmp_path / "schools" / "coords.parquet").set_index("SCHUL_CODE")
    assert d.loc["S1", ["lat", "lon"]].tolist() == [37.605, 127.146]
    assert d.loc[["S2", "S3"], "lat"].isna().all() and len(asked) == 1  # 건물 번호가 없으면 길 한가운데가 나온다
