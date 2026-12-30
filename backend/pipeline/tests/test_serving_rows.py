"""서빙 표 행 만들기 (설계 2-4 거래 행 키)."""

from datetime import date

import pandas as pd
import pytest
from jegap_pipeline import monthly, schools, serving
from jegap_pipeline.collect import ROOT
from jegap_pipeline.serving import trade_rows


def _raw(**over):
    base = {
        "단지일련번호": "A",
        "전용면적": 84.9,
        "층": 7,
        "아파트동명": "nan",
        "계약년도": 2026,
        "계약월": 5,
        "계약일": 3,
        "거래금액": "120,000",
        "거래유형": "중개거래",
        "해제여부": "nan",
        "해제사유발생일": "nan",
        "등기일자": "nan",
    }
    return {**base, **over}


def test_trade_key_stable_when_mutable_columns_change():
    # 같은 거래가 나중에 해제 · 등기되면 행 키는 그대로, 완전히 같은 거래 두 건은 순번으로 갈린다
    before = trade_rows(pd.DataFrame([_raw(), _raw(), _raw(층=8)]), "2026-06-01")
    after = trade_rows(pd.DataFrame([_raw(해제여부="O", 해제사유발생일="26.06.20"), _raw(등기일자="26.07.01"), _raw(층=8)]), "2026-07-01")
    assert before["trade_key"].tolist() == after["trade_key"].tolist() and before["trade_key"].is_unique
    assert after["cancelled"].tolist() == [True, False, False] and str(after["cancel_date"][0]) == "2026-06-20"
    assert before["price"].tolist() == [120000] * 3 and before["trade_type"][0] == "중개거래"


def test_first_seen_keeps_repo_date_for_known_trades():
    # 저장소 원본에 있던 거래는 나중에 해제 · 등기돼도 처음 본 날짜 = 저장소 커밋일, 새로 받은 거래만 수집일 (2-4)
    repo = pd.DataFrame([_raw(), _raw(층=8)])
    new = pd.DataFrame([_raw(해제여부="O", 해제사유발생일="26.06.20"), _raw(층=8), _raw(층=9)])
    t = monthly.trade_rows(new, date(2026, 12, 3), repo_raw=repo)
    assert t["first_seen"].tolist() == [monthly.FIRST_SEEN_REPO, monthly.FIRST_SEEN_REPO, date(2026, 12, 3)]


def test_retag_uses_assigned_school_distance():
    # '초등학교 가까움'(가장 가까운 학교 300m)은 그 학교가 배정 학교가 아닐 수 있어 → 배정 학교 거리로 다시 붙인다 (2026-12-04)
    from jegap_pipeline import schools

    tags = pd.Series(["대단지 · 초등학교 가까움 · 학원가 인접", "대단지 · 초등학교 가까움", "준신축", ""])
    got = schools.retag(tags, pd.Series([120.0, 450.0, 280.0, float("nan")]))
    assert got.tolist() == ["대단지 · 배정 초등학교 300m 이내 · 학원가 인접", "대단지", "준신축 · 배정 초등학교 300m 이내", ""]


# ---- 평형 표 (웹 설계 5-1, 2026-12-06): 지금 API _groups · complex_profile 규칙을 파이프라인으로 ----
from jegap_pipeline import areas  # noqa: E402


def _fair(cid, rows):
    return pd.DataFrame([{"complex_id": cid, "area_m2": a, "floor": f, "fair_price": p, "judgeable": j} for a, f, p, j in rows])


def _trades(cid, rows):
    return pd.DataFrame(
        [{"complex_id": cid, "area_m2": a, "cancelled": c, "contract_date": d} for a, c, d in rows],
        columns=["complex_id", "area_m2", "cancelled", "contract_date"],
    )


def test_area_rows_groups_by_rounded_m2_and_picks_most_traded_exact():
    fair = _fair("A", [(84.94, 1, 100, True), (84.94, 2, 110, True), (84.97, 1, 101, True), (84.97, 2, 111, True), (59.9, 1, 70, False), (59.9, 2, 72, False)])
    trades = _trades("A", [(84.97, False, date(2026, 10, 1)), (84.97, False, date(2026, 9, 1)), (84.94, False, date(2026, 8, 1))])
    r = areas.area_rows(fair, trades, date(2026, 12, 4)).set_index("pyeong")
    assert r.loc[85, "area_exact"] == 84.97 and sorted(r.loc[85, "members"]) == [84.94, 84.97]
    assert r.loc[85, "total"] == 106 and r.loc[85, "n1"] == 3 and r.loc[85, "is_default"]  # total = 84.97 층별 중앙값 (101, 111)
    assert not r.loc[60, "judgeable"] and not r.loc[60, "is_default"] and r.loc[60, "total"] == 71


def test_area_rows_no_trades_picks_smallest():
    fair = _fair("B", [(84.9, 1, 100, True), (59.9, 1, 70, True)])
    r = areas.area_rows(fair, _trades("B", []), date(2026, 12, 4))
    assert r.loc[r["is_default"], "pyeong"].tolist() == [60]


def test_area_rows_ignores_cancelled_and_future_trades():
    fair = _fair("C", [(84.9, 1, 100, True), (59.9, 1, 70, True)])
    d = date(2026, 11, 1)
    trades = _trades("C", [(59.9, True, d)] * 3 + [(59.9, False, date(2026, 12, 10))] * 2 + [(84.9, False, d)])
    r = areas.area_rows(fair, trades, date(2026, 12, 4)).set_index("pyeong")
    assert r.loc[85, "is_default"] and r.loc[60, "n1"] == 0


def test_area_rows_tie_picks_smaller_exact_area():
    # 거래 수 · 마지막 거래가 같으면 작은 면적 (지금 API max가 면적 오름차순 첫째를 고르는 것과 같게)
    fair = _fair("D", [(84.97, 1, 100, True), (84.94, 1, 99, True)])
    trades = _trades("D", [(84.97, False, date(2026, 10, 1)), (84.94, False, date(2026, 10, 1))])
    assert areas.area_rows(fair, trades, date(2026, 12, 4))["area_exact"].tolist() == [84.94]


def test_school_rows_latest_year_elementary_unique():
    s = pd.DataFrame(
        {
            "학교명": ["가초", "가초", "나초", "다중"],
            "학교급구분": ["초등학교", "초등학교", "초등학교", "중학교"],
            "기준연도": [2025, 2024, 2025, 2025],
            "위도": [37.1, 37.0, 37.2, 37.3],
            "경도": [127.1, 127.0, 127.2, 127.3],
        }
    )
    r = areas.school_rows(s).set_index("name")
    assert sorted(r.index) == ["가초", "나초"] and r.loc["가초", "lat"] == 37.1 and r.loc["가초", "year"] == 2025


def test_dong_codes_uses_polygon_containment():
    from jegap_pipeline import complexes
    from jegap_pipeline.collect import ROOT

    cx = pd.DataFrame({"lat": [37.4972, 37.3], "lon": [127.1083, 127.5]}, index=pd.Index(["in", "out"], name="complex_id"))
    got = complexes.dong_codes(cx, ROOT / "data" / "external" / "boundary" / "seoul_dong.geojson")
    assert got["in"] == "11710107" and got["out"] is None


# ---- 경기 · 인천 배정 초등학교 (2026-12-29) ----
def _zone(lat, lon, *names):
    from shapely.geometry import box

    wkb = box(lon - 0.01, lat - 0.01, lon + 0.01, lat + 0.01).wkb
    return {"zone_id": f"{lat}{lon}", "schools": list(names), "wkb": wkb, "crs": WGS84, "zone_date": "2026-09-20"}


WGS84 = 'GEOGCS["WGS 84",DATUM["WGS_1984",SPHEROID["WGS 84",6378137,298.257223563]],PRIMEM["Greenwich",0],UNIT["degree",0.0174532925199433]]'


def _capital():
    s = pd.DataFrame(
        [("삼성초등학교", "안양시", 37.40, 126.91), ("삼성초등학교", "파주시", 37.80, 126.80), ("송도초등학교", "연수구", 37.38, 126.65),
         ("광희초등학교", "중구", 37.56, 127.00), ("신흥초등학교", "중구", 37.47, 126.63)],
        columns=["학교명", "자치구", "위도", "경도"],
    ).assign(학교급구분="초등학교", 기준연도=2025)  # fmt: skip
    patch = pd.DataFrame([("새동초등학교", "화성시 동탄구", 37.20, 127.10, "카카오")], columns=["학교명", "시군구", "위도", "경도", "출처"])
    return schools.capital_schools(s, patch)


def test_same_name_schools_carry_their_city():
    t = _capital()
    where = t.groupby("area")["name"].agg(sorted).to_dict()  # 서울 중구의 광희초는 들어오지 않는다
    assert where == {"gyeonggi": ["삼성초등학교(안양시)", "삼성초등학교(파주시)", "새동초등학교"], "incheon": ["송도초등학교", "신흥초등학교"]}
    cx = pd.DataFrame({"complex_id": ["41171-1"], "lat": [37.401], "lon": [126.911], "area": ["gyeonggi"]})
    got = schools.assigned_capital(cx, t, pd.DataFrame([_zone(37.40, 126.91, "삼성초등학교")])).iloc[0]
    assert got["assigned_school"] == "삼성초등학교(안양시)" and 100 < got["assigned_m"] < 200 and got["zone_date"] == "2026-09-20"


@pytest.mark.parametrize("gu", ["화성시", "화성시 동탄구"])
def test_patch_gives_way_when_the_school_table_catches_up(gu):
    s = pd.DataFrame([("새동초등학교", gu, 37.21, 127.11), ("새동초등학교", "파주시", 37.80, 126.80)], columns=["학교명", "자치구", "위도", "경도"]).assign(
        학교급구분="초등학교", 기준연도=2026
    )
    patch = pd.DataFrame([("새동초등학교", "화성시 동탄구", 37.20, 127.10, "카카오")], columns=["학교명", "시군구", "위도", "경도", "출처"])
    t = schools.capital_schools(s, patch)
    assert t["name"].tolist() == [f"새동초등학교({gu})", "새동초등학교(파주시)"] and t["lat"].tolist() == [37.21, 37.80]


def test_school_without_coordinates_shows_name_only():
    cx = pd.DataFrame({"complex_id": ["41590-1", "41590-2"], "lat": [37.40, 36.0], "lon": [126.91, 126.0], "area": "gyeonggi"})
    got = schools.assigned_capital(cx, _capital(), pd.DataFrame([_zone(37.40, 126.91, "없는초등학교")]))
    assert got["assigned_school"].tolist() == ["없는초등학교", None] and got["assigned_m"].isna().all()


def test_seoul_still_stops_on_missing_school():
    s = pd.DataFrame({"학교명": ["가초"], "학교급구분": ["초등학교"], "기준연도": [2025], "위도": [37.4], "경도": [126.9]})
    with pytest.raises(ValueError, match="학교 좌표표에 없음"):
        schools.assigned(pd.DataFrame({"complex_id": ["a"], "lat": [37.4], "lon": [126.9]}), s, pd.DataFrame([_zone(37.4, 126.9, "나초")]))


def test_zone_events_have_plain_names_and_sources():
    """경기 · 인천 지정 표 → 화면의 정책 목록 줄 (2026-12-29)."""
    e = serving.zone_event_rows()
    pick = lambda day, name: e[e["announce_date"].eq(date.fromisoformat(day)) & e["name"].eq(name)].iloc[0]  # noqa: E731
    new = pick("2025-10-15", "토지거래허가구역 지정")
    assert "과천시" in new["target_gu"].split(";") and "성남시 분당구" in new["target_gu"].split(";") and new["direction"] == "강화"
    longer = pick("2026-12-18", "토지거래허가구역 연장")
    assert len(longer["target_gu"].split(";")) == 12 and "구리시" not in longer["target_gu"]
    assert (longer["effective_date"], longer["end_date"]) == (date(2027, 1, 1), date(2027, 6, 30))
    assert e["source_url"].str.startswith("https://").all() and e["event_id"].is_unique and e["event_id"].str.match(r"G\d{3}$").all()
    seoul = serving.event_rows(pd.read_csv(ROOT / "data/external/housing_policy_events_v2.csv", encoding="utf-8-sig"))
    assert list(e.columns) == list(seoul.columns) and not set(e["event_id"]) & set(seoul["event_id"])


def test_national_policy_names_do_not_say_seoul():
    """전국 정책은 경기 · 인천 단지에도 보인다."""
    e = serving.event_rows(pd.read_csv(ROOT / "data/external/housing_policy_events_v2.csv", encoding="utf-8-sig"))
    now = e[e["target_scope"].eq("전국") & (pd.to_datetime(e["announce_date"]) >= "2026-06-01")]
    assert len(now) and not now["name"].str.contains("서울").any()
