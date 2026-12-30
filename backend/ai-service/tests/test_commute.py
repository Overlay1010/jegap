import json
import logging
import re
from datetime import date
from pathlib import Path

import httpx2 as httpx
import pytest
from fake_analysis import Fake
from fastapi.testclient import TestClient
from jegap_ai.analysis import Analysis
from jegap_ai.commute import Commute
from jegap_ai.main import app

F = Path(__file__).parent / "fixtures"
TODAY = date(2026, 12, 14)
PLACE = "판교역비밀회사"  # 기록 어디에도 남으면 안 되는 문자열


def _routes(kakao="keyword-pangyo", odsay="route-pangyo", kakao_status=200, kakao_body=None, odsay_body=None):
    seen = []

    def handler(req: httpx.Request) -> httpx.Response:
        seen.append(req.url.host)
        if req.url.host == "dapi.kakao.com":
            if kakao_status != 200:
                return httpx.Response(kakao_status, json={"msg": "오류"})
            if kakao_body is not None:
                return httpx.Response(200, content=kakao_body)
            name = kakao if "keyword" in req.url.path else "address-empty"
            return httpx.Response(200, content=(F / "kakao" / f"{name}.json").read_bytes())
        if odsay_body is not None:
            return httpx.Response(200, content=odsay_body)
        return httpx.Response(200, content=(F / "odsay" / f"{odsay}.json").read_bytes())

    return httpx.MockTransport(handler), seen


class SpyTracer:
    def __init__(self):
        self.got = []

    def record(self, *a, **k):
        self.got.append((a, k))

    def score(self, *a, **k):
        self.got.append((a, k))


@pytest.fixture
def svc(store):
    with TestClient(app) as c:
        app.state.store = store
        app.state.analysis = Analysis("http://analysis", transport=Fake().transport())
        app.state.tracer = SpyTracer()
        app.state.today = lambda: TODAY
        yield c


def _go(svc, **routes):
    transport, seen = _routes(**routes)
    app.state.commute = Commute(transport=transport, kakao_key="k", odsay_key="o")
    r = svc.post("/api/ai/commute", json={"complex_id": "11710-8865", "place": PLACE})
    assert r.status_code == 200, r.text
    return r.json(), seen


def test_commute_card(svc):
    card, seen = _go(svc)
    assert card == {
        "place_name": "판교역 신분당선",
        "address": "경기 성남시 분당구 백현동 19-2",
        "minutes": 42,
        "transfers": 1,
        "walk_minutes": 9,
        "lines": ["수도권 8호선", "신분당선"],
        "steps": [
            {"mode": "walk", "minutes": 6},
            {"mode": "subway", "minutes": 8, "line": "수도권 8호선", "start": "송파", "end": "잠실", "stops": 4, "exit": None},
            {"mode": "subway", "minutes": 25, "line": "신분당선", "start": "강남", "end": "판교", "stops": 6, "exit": None},
            {"mode": "walk", "minutes": 3},
        ],
    }
    assert seen == ["dapi.kakao.com", "api.odsay.com"]


def test_route_steps_name_the_stations(svc):
    """어떻게 가는지 (사용자 2026-12-29): 타고 내리는 곳 · 정거장 수 · 나가는 출구."""
    app.state.analysis = Analysis("http://analysis", transport=Fake(complex_={"area": "gyeonggi"}).transport())
    card, _ = _go(svc, odsay="route-bundang-gangnam")
    assert (card["minutes"], card["transfers"]) == (30, 1)
    assert card["steps"] == [
        {"mode": "walk", "minutes": 1},
        {"mode": "bus", "minutes": 12, "line": "602", "start": "사송동자동차검사소", "end": "판교역동편", "stops": 6, "exit": None},
        {"mode": "walk", "minutes": 2},
        {"mode": "subway", "minutes": 12, "line": "수도권 신분당선", "start": "판교", "end": "강남", "stops": 4, "exit": "1"},
        {"mode": "walk", "minutes": 3},
    ]


def test_route_without_station_names(svc):
    sub = [{"trafficType": 1, "sectionTime": 9}, {"trafficType": 3, "sectionTime": 2}]
    body = json.dumps({"result": {"path": [{"info": {"totalTime": 11}, "subPath": sub}]}}).encode()
    card, _ = _go(svc, odsay_body=body)
    ride = {"mode": "subway", "minutes": 9, "line": "", "start": None, "end": None, "stops": None, "exit": None}
    assert card["steps"] == [ride, {"mode": "walk", "minutes": 2}] and card["lines"] == []


def test_place_not_found(svc):
    card, seen = _go(svc, kakao="keyword-empty")
    assert card["fallback"] == "not_found" and "api.odsay.com" not in seen


def test_no_route_message(svc):
    card, _ = _go(svc, odsay="near")
    assert card == {"fallback": "no_route", "message": "출, 도착지가 700m이내입니다."}


def test_odsay_auth_error_is_error(svc):
    assert _go(svc, odsay="auth-failed")[0] == {"fallback": "error"}


def test_odsay_daily_cap(svc, store):
    with store.pool.connection() as c:
        c.execute("INSERT INTO ai.usage_daily (day, key, count) VALUES (%s, 'odsay', 900)", (TODAY,))
    card, seen = _go(svc)
    assert card == {"fallback": "limit"} and seen == []  # 한도를 카카오보다 먼저 본다 (리뷰 I2)


def test_place_length_422(svc):
    assert svc.post("/api/ai/commute", json={"complex_id": "11710-8865", "place": ""}).status_code == 422
    assert svc.post("/api/ai/commute", json={"complex_id": "11710-8865", "place": "가" * 61}).status_code == 422


@pytest.mark.parametrize("routes", [{}, {"kakao_status": 500}, {"odsay": "auth-failed"}])
def test_commute_leaves_no_trace(svc, store, caplog, routes):
    caplog.set_level(logging.DEBUG)
    _go(svc, **routes)
    assert PLACE not in caplog.text and "판교역" not in caplog.text
    with store.pool.connection() as c:
        rows = [c.execute(f"SELECT * FROM ai.{t}").fetchall() for t in ("usage_daily", "answer", "call", "feedback")]
        dump = json.dumps(rows, default=str, ensure_ascii=False)
        keys = [r["key"] for r in c.execute("SELECT key FROM ai.usage_daily").fetchall()]
    assert PLACE not in dump and "판교" not in dump and "127.11" not in dump
    assert app.state.tracer.got == []
    assert {k for k in keys if not re.fullmatch(r"ip:c:[0-9a-f]{16}", k)} <= {"odsay"}  # IP는 솔트 해시만 (장소 · IP 원문 없음)


# 리뷰 지적 I1 (2026-12-14): 200인데 모양이 다른 응답 · JSON 아닌 응답이 500이 됐다
@pytest.mark.parametrize(
    "routes",
    [{"kakao_body": b"{}"}, {"kakao_body": b"<html>"}, {"odsay_body": b'{"result": {}}'}, {"odsay_body": b"not json"}],
)
def test_odd_upstream_body_is_error(svc, routes):
    assert _go(svc, **routes)[0] == {"fallback": "error"}


# 리뷰 지적 I2 (2026-12-14): 통근에도 IP별 하루 한도 — 한 사람이 ODsay 하루 한도를 다 쓰지 못하게
def test_commute_ip_cap(svc):
    import dataclasses

    app.state.cfg = dataclasses.replace(app.state.cfg, ip_daily=2)
    assert "minutes" in _go(svc)[0] and "minutes" in _go(svc)[0]
    card, seen = _go(svc)
    assert card == {"fallback": "limit"} and seen == []


def test_fastest_route_not_first(svc):
    """ODsay는 걸리는 시간 순서로 주지 않는다 (2026-12-15 실제 16건 중 5건은 첫 경로보다 빠른 경로가 뒤에 있었다)."""
    body = json.loads((F / "odsay" / "route-pangyo.json").read_text(encoding="utf-8"))
    slow = json.loads(json.dumps(body["result"]["path"][0]))
    slow["info"]["totalTime"] = 99
    body["result"]["path"].insert(0, slow)
    card, _ = _go(svc, odsay_body=json.dumps(body).encode())
    assert card["minutes"] == 42


def test_officetel_is_closed_before_any_lookup(svc):
    seen = []
    app.state.analysis = Analysis("http://analysis", transport=Fake(complex_={"kind": "officetel"}).transport())
    app.state.commute = Commute(transport=httpx.MockTransport(lambda r: seen.append(r) or httpx.Response(500)), kakao_key="k", odsay_key="o")
    assert svc.post("/api/ai/commute", json={"complex_id": "11710-8865", "place": PLACE}).json() == {"fallback": "error"} and seen == []
