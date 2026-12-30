"""서울 · 경기 · 인천 (2026-12-29 설계 4장). CI에는 경기 · 인천 판이 없어 작은 판 넷을 빈 DB에 만들어 쓴다."""

import json
from datetime import date, timedelta

import pandas as pd
import psycopg
import pytest
from app import main
from fastapi.testclient import TestClient
from jegap_pipeline import db, serving
from psycopg.conninfo import make_conninfo
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool

NAME, DAY = "pytest_areas", date(2026, 12, 25)
#          번호            이름            시군구            동                동 번호     값(만원, 84㎡)  배정 학교
HOMES = {
    "apartment": [
        ("11710-1", "위례한빛", "송파구", "장지동", "11710108", 200000, "계성초등학교"),
        ("11140-1", "남산한빛", "중구", "신당동", "11140162", 150000, None),
    ],
    "capital": [
        ("41450-1", "위례롯데", "하남시", "학암동", "41450111", 170000, "계성초등학교 · 서울대왕초등학교"),
        ("41111-1", "한빛", "수원시 장안구", "정자동", "41111130", 60000, None),
        ("41117-1", "영통한빛", "수원시 영통구", "영통동", "41117105", 90000, None),
        ("41117-2", "매탄", "수원시 영통구", "매탄동", "41117101", 70000, None),
        ("41220-1", "현화마을", "평택시", "안중읍 현화리", "41220253", 20000, None),
        ("41220-2", "안중마을", "평택시", "안중읍 안중리", "41220253", 24000, None),
        ("41830-1", "양근", "양평군", "양평읍 양근리", "41830250", 30000, None),
        ("28185-1", "한빛", "연수구", "송도동", "28185106", 80000, None),
    ],
    "officetel": [("11710-Oaaaaaaaa", "문정오피스", "송파구", "문정동", "11710108", 30000, None)],
    "capital_officetel": [("41135-Obbbbbbbb", "정자오피스", "성남시 분당구", "정자동", "41135103", 25000, None)],
}


def _write(conn, kind):
    homes = pd.DataFrame(HOMES[kind], columns=["complex_id", "name", "gu", "dong", "dong_code", "price", "assigned_school"])
    cx = homes.drop(columns="price").assign(
        address_jibun=None, address_road=None, lat=37.4, lon=127.0, households=500, top_floor=20, built_year=2010, tags="", rebuild_stage="",
        main_complex=False, station_exit_m=100.0, elementary_school=None, elementary_m=None, assigned_school_m=200.0, school_zone_date=DAY,
        parking_per_household=None, index_region=homes["gu"].map({"양평군": "경기"}).astype(object).where(homes["gu"].eq("양평군"), None),
    )  # fmt: skip
    fair = pd.DataFrame(
        [{"base_date": DAY, "complex_id": c, "area_m2": 84.0, "floor": f, "fair_price": p, "range_low": int(p * 0.9), "range_high": int(p * 1.1),
          "log_lo": -0.1, "log_hi": 0.1, "pred_log": 11.0, "segment_kind": "기존", "segment_band": "b", "segment_flow": "f", "judgeable": True,
          "reference_reason": "", "last_price": p, "last_days": 40, "last_floor": 3, "index_change": 0.01, "last_price_adjusted": p}
         for c, p in zip(homes["complex_id"], homes["price"], strict=True) for f in (3, 10)]
    )  # fmt: skip
    trades = pd.DataFrame(
        [{"trade_key": f"{c}-{ago}", "complex_id": c, "area_m2": 84.0, "floor": 3, "building": None, "contract_date": DAY - timedelta(days=ago), "price": 100,
          "trade_type": "중개거래", "cancelled": False, "cancel_date": None, "registered_date": None, "first_seen": DAY}
         for c in homes["complex_id"] for ago in (10, 40)]
    )  # fmt: skip
    flow = lambda area, gus: pd.DataFrame(  # noqa: E731
        [{"week": date(2026, 12, 14), "gu": g, "region": "권역", "published": date(2026, 12, 17), "sale_4w_pct": 0.5, "sale_13w_pct": 1.0,
          "jeonse_4w_pct": 0.2, "rank_4w": i + 1, "top_rising": i == 0, "sale_supply_demand": 100.0, "jeonse_supply_demand": 100.0, "area": area}
         for i, g in enumerate(gus)]
    )  # fmt: skip
    school = lambda *rows: pd.DataFrame(rows, columns=["area", "name"]).assign(kind="초등학교", lat=37.4, lon=127.0, year=2025)  # noqa: E731
    event = lambda i, scope, gu: {"event_id": i, "announce_date": date(2026, 12, 18), "name": i, "target_scope": scope, "target_gu": gu, "verified": True}  # noqa: E731
    events = pd.DataFrame(
        [event("전국", "전국", "전체"), event("서울만", "서울전역", "전체"), event("송파만", "특정구", "송파구"), event("G001", "특정구", "하남시")]
    )
    tables = {
        "apartment": (flow("seoul", ["송파구", "중구"]), events, school(("seoul", "계성초등학교"))),
        "capital": (
            pd.concat([flow("gyeonggi", ["하남시", "수원시 장안구", "평택시"]), flow("incheon", ["연수구"])]),
            None,
            school(("gyeonggi", "계성초등학교")),
        ),
    }.get(kind, (None, None, None))
    version = {"version": "2026-12" + ("" if kind == "apartment" else f"-{kind}"), "confirmed_month": "2026-10", "train_rows": 1, "model_file": "", "note": ""}
    supply = pd.DataFrame({"complex_id": pd.Series(dtype=object), "pyeong": pd.Series(dtype=int), "supply_m2": pd.Series(dtype=float)})
    none = pd.DataFrame(columns=["complex_id", "scope", "rank", "similar_id", "distance"])
    serving.publish(conn, version, DAY, cx, none, fair, trades, *tables, supply, kind=kind)


@pytest.fixture(scope="module")
def dsn():
    try:
        admin = psycopg.connect(db.conninfo(), autocommit=True, connect_timeout=2)
    except psycopg.OperationalError:
        pytest.skip("서빙 DB 없음")
    with admin:
        admin.execute(f"DROP DATABASE IF EXISTS {NAME}")
        admin.execute(f"CREATE DATABASE {NAME}")
        info = make_conninfo(db.conninfo(), dbname=NAME)
        with psycopg.connect(info) as conn:
            for kind in HOMES:
                _write(conn, kind)
        yield info
        admin.execute(f"DROP DATABASE {NAME} WITH (FORCE)")


@pytest.fixture
def api(dsn, monkeypatch):
    monkeypatch.setattr(main, "pool", ConnectionPool(dsn, kwargs={"row_factory": dict_row}, open=False))
    monkeypatch.setattr(main, "_map_cache", {})
    with TestClient(main.app) as c:
        yield lambda path, code=200, **kw: _json(c.request(kw.pop("method", "GET"), path, **kw), code)


def _json(r, code):
    assert r.status_code == code, r.text
    return r.json() | {"etag": r.headers.get("etag")}


ids = lambda m: {r[0] for r in m["complexes"]}  # noqa: E731


def test_calls_without_area_stay_seoul(api):
    assert ids(api("/api/map")) == {"11710-1", "11140-1"} and ids(api("/api/map?kind=officetel")) == {"11710-Oaaaaaaaa"}
    found = api("/api/complexes?q=위례")
    assert [i["complex_id"] for i in found["items"]] == ["11710-1"]
    assert api("/api/complexes?q=수원")["regions"] == [] and len(api("/api/complexes?q=계성")["schools"]) == 1
    assert api("/api/schools/계성초등학교/complexes")["complex_ids"] == ["11710-1"]
    assert api("/api/meta")["scope"] == "서울 아파트" and api("/api/meta?area=incheon&kind=officetel", 503)
    assert api("/api/meta?area=gyeonggi")["scope"] == "경기 아파트"


def test_gyeonggi_and_incheon_maps_do_not_mix(api):
    """두 지역은 판 이름이 같다. 담아 둔 지도의 열쇠에 지역이 없으면 서로의 지도가 나간다."""
    for _ in range(2):
        g, i = api("/api/map?area=gyeonggi"), api("/api/map?area=incheon")
        assert ids(i) == {"28185-1"} and len(ids(g)) == 7 and all(x.startswith("41") for x in ids(g))
        assert g["etag"] != i["etag"] and (g["area"], i["area"]) == ("gyeonggi", "incheon") and g["kind"] == "apartment"


def test_summary_matches_maps(api):
    s = api("/api/map/summary")
    assert [a["area"] for a in s["areas"]] == ["seoul", "gyeonggi", "incheon"] and [a["n"] for a in s["areas"]] == [2, 7, 1]
    for area in ("seoul", "gyeonggi", "incheon"):
        want = {g["gu"]: (g["value"], g["n"]) for g in api(f"/api/map?area={area}")["gu"]}
        assert {g["gu"]: (g["value"], g["n"]) for g in s["gu"] if g["area"] == area} == want
    (city,) = s["cities"]
    assert (city["area"], city["city"], city["n"]) == ("gyeonggi", "수원시", 3) and city["value"] == pytest.approx(70000 / 84 * 3.3058, abs=0.1)


def test_summary_hides_unpublished_area(api, dsn):
    assert [a["area"] for a in api("/api/map/summary?kind=officetel")["areas"]] == ["seoul", "gyeonggi"]  # 인천 오피스텔 판에는 건물이 없다
    with psycopg.connect(dsn, autocommit=True) as conn:
        row = conn.execute("DELETE FROM serving.serving_current WHERE kind = 'capital' RETURNING kind, version, base_date").fetchone()
        try:
            assert [a["area"] for a in api("/api/map/summary")["areas"]] == ["seoul"]
            api("/api/map?area=gyeonggi", 503)
        finally:
            conn.execute("INSERT INTO serving.serving_current (kind, version, base_date) VALUES (%s, %s, %s)", row)
    api("/api/map?area=busan", 400)
    api("/api/complexes?q=한빛&area=busan", 400)


def test_towns_group_ri(api):
    m = api("/api/map?area=gyeonggi")
    town = [d for d in m["dong"] if d["code"] == "41220253"]
    assert [(d["dong"], d["n"]) for d in town] == [("안중읍", 2)]
    assert {r[3] for r in m["complexes"] if r[0].startswith("41220")} == {"안중읍 현화리", "안중읍 안중리"}


def test_search_puts_chosen_area_first(api):
    first = lambda q, area: api(f"/api/complexes?q={q}&area={area}")["items"][0]  # noqa: E731
    assert (first("한빛", "gyeonggi")["complex_id"], first("한빛", "incheon")["complex_id"]) == ("41111-1", "28185-1")
    r = api("/api/complexes?q=수원&area=seoul")["regions"]
    assert r[0] == {"area": "gyeonggi", "gu": "수원시", "dong": None, "city": True}
    assert {x["gu"] for x in r[1:]} == {"수원시 장안구", "수원시 영통구"} and not any(x["city"] for x in r[1:])
    assert {"area": "gyeonggi", "gu": "평택시", "dong": "안중읍", "city": False} in api("/api/complexes?q=안중&area=seoul")["regions"]
    assert [s["area"] for s in api("/api/complexes?q=계성&area=gyeonggi")["schools"]] == ["gyeonggi", "seoul"]


def test_search_understands_full_region_names(api):
    first = lambda q, area="seoul": api(f"/api/complexes?q={q}&area={area}")["regions"][0]  # noqa: E731
    assert first("수원시 장안구")["gu"] == "수원시 장안구" and first("수원시 영통구")["gu"] == "수원시 영통구"  # 구 이름까지 쳤으면 그 구가 맨 위
    assert first("경기 수원시 장안구")["gu"] == "수원시 장안구" and first("경기도 평택시")["gu"] == "평택시"  # 목록에 보이는 이름 그대로
    assert first("평")["gu"] == "평택시"  # 그 말로 시작하는 이름 먼저: "양주시"에 남양주시가 앞서지 않게
    assert api("/api/complexes?q=경기 한빛&area=incheon")["items"][0]["complex_id"] == "41111-1"  # 시도를 적었으면 그 시도가 먼저


def test_kind_and_area_come_from_the_server(api):
    kinds = {i["complex_id"]: (i["kind"], i["area"]) for q in ("한빛", "오피스") for i in api(f"/api/complexes?q={q}&area=seoul")["items"]}
    assert kinds["41111-1"] == ("apartment", "gyeonggi") and kinds["28185-1"] == ("apartment", "incheon")
    assert kinds["41135-Obbbbbbbb"] == ("officetel", "gyeonggi") and kinds["11710-Oaaaaaaaa"] == ("officetel", "seoul")
    p = api("/api/complexes/41450-1?record=false")
    assert (p["complex"]["kind"], p["complex"]["area"]) == ("apartment", "gyeonggi")
    assert p["complex"]["linked_schools"] == ["계성초등학교"]  # 서울 학교가 배정된 곳: 이름은 보이되 누를 곳이 없다
    for path in ("/api/map?area=gyeonggi", "/api/map/summary", "/api/complexes?q=한빛&area=seoul", "/api/complexes/41450-1?record=false"):
        assert '"kind": "capital' not in json.dumps(api(path), ensure_ascii=False)


@pytest.mark.parametrize(
    "cid, marks", [("41450-1", [False, False]), ("11710-1", [False, False]), ("41135-Obbbbbbbb", [True, False]), ("11710-Oaaaaaaaa", [True, False])]
)
def test_recent_trades_are_marked_by_the_rule_of_the_edition(api, cid, marks):
    """아파트는 기준일 전까지, 오피스텔은 30일 전까지의 중개거래를 쓴다. 경기 · 인천도 서울과 같은 규칙이다."""
    assert [t["not_in_model"] for t in api(f"/api/complexes/{cid}/trades?area=84")["trades"]] == marks


def test_flow_for_county_without_index(api):
    y = api("/api/regions/양평군/flow?area=gyeonggi")
    assert y["weeks"] == [] and [e["name"] for e in y["policy_events"]] == ["전국"]
    h = api("/api/regions/하남시/flow?area=gyeonggi")
    assert (h["weeks"][0]["rank_4w"], h["weeks"][0]["rank_of"]) == (1, 3) and {e["name"] for e in h["policy_events"]} == {"전국", "G001"}
    s = api("/api/regions/송파구/flow")
    assert s["weeks"][0]["rank_of"] == 2 and {e["name"] for e in s["policy_events"]} == {"전국", "서울만", "송파만"}
    api("/api/regions/없는구/flow?area=gyeonggi", 404)
    api("/api/regions/없는구/flow", 404)


def test_explanation_names_the_index_that_was_used(api):
    body = {"area": 84, "floor": 3, "asking_price": 30000, "record": False}
    ask = lambda cid: api("/api/judgments", method="POST", json=body | {"complex_id": cid})["explain"]["index_region"]  # noqa: E731
    assert ask("41830-1") == "경기" and ask("41450-1") is None


def test_school_page_by_area(api):
    assert api("/api/schools/계성초등학교/complexes?area=gyeonggi")["complex_ids"] == ["41450-1"]
    api("/api/schools/계성초등학교/complexes?area=incheon", 404)
