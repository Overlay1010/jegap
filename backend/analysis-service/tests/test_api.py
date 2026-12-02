"""analysis API ↔ 서빙 표 (로컬 끝단 연결). 서빙 DB가 없으면 건너뛴다 (`python -m jegap_pipeline.run --day ...`로 채운 뒤 실행)."""

import math
import os

import pandas as pd
import psycopg
import pytest
from app.main import DB, app
from fastapi.testclient import TestClient
from jegap_pipeline import db

try:
    psycopg.connect(DB, connect_timeout=2).close()
except psycopg.OperationalError:
    if os.environ.get("CI"):  # CI(services.yml)는 DB를 띄우고 채운 뒤 돈다 — 건너뛰어 '통과'로 보이지 않게 실패시킨다
        raise
    pytest.skip("서빙 DB 없음", allow_module_level=True)


OWNER = db.conninfo()  # 테스트 뒷정리용 파이프라인 계정 (API 계정은 지울 권한이 없다)


@pytest.fixture(scope="module")
def client():
    # 테스트가 남긴 판정 기록 · 일별 집계를 되돌린다 (분석용 데이터에 섞이지 않게)
    with psycopg.connect(OWNER) as conn:
        before = conn.execute("SELECT day, kind, complex_id, count FROM serving.events_daily").fetchall()
    with TestClient(app) as c:
        yield c
    with psycopg.connect(OWNER) as conn:
        conn.execute("DELETE FROM serving.judgment_events WHERE session_id = 'pytest'")
        conn.execute("DELETE FROM serving.events_daily")
        with conn.cursor() as cur:
            cur.executemany("INSERT INTO serving.events_daily VALUES (%s, %s, %s, %s)", before)


def _row(judgeable: bool) -> dict:
    with psycopg.connect(DB) as conn:
        r = conn.execute(
            """SELECT f.complex_id, f.area_m2, f.floor, f.fair_price, f.range_low, f.range_high, f.log_lo, f.log_hi, f.reference_reason
                            FROM serving.fair_price f JOIN serving.serving_current c USING (version, base_date)
                            WHERE f.judgeable = %s ORDER BY f.complex_id, f.area_m2, f.floor LIMIT 1""",
            (judgeable,),
        ).fetchone()
    return dict(zip(["complex_id", "area", "floor", "fair", "low", "high", "lo", "hi", "reason"], r, strict=True))


def _judge(client, row, asking):
    res = client.post(
        "/api/judgments",
        json={"complex_id": row["complex_id"], "area": float(row["area"]), "floor": row["floor"], "asking_price": asking, "session_id": "pytest"},
    )
    assert res.status_code == 200, res.text
    return res.json()


def test_every_response_has_base_date(client):
    row = _row(True)
    for path in [
        "/api/meta",
        f"/api/complexes/{row['complex_id']}",
        f"/api/complexes/{row['complex_id']}/fair-price?area={float(row['area'])}",
        f"/api/complexes/{row['complex_id']}/trades?area={float(row['area'])}",
        "/api/regions/강남구/flow",
    ]:
        body = client.get(path).json()
        assert {"version", "base_date", "confirmed_month"} <= set(body), path


def test_judgment_boundaries_follow_grade_rule(client):
    # 3-3: log(호가/적정가)가 [lo, hi] 안이면 범위 안, 밖이면 그 방향 반폭 이하 → 다소, 넘으면 한 단계 위 (11 등급 규칙)
    row = _row(True)
    f, lo, hi = row["fair"], row["lo"], row["hi"]
    at = lambda x: int(math.floor(f * math.exp(x)))  # noqa: E731
    cases = [
        (f, "in_range"),
        (at(hi * 0.99), "in_range"),
        (at(hi * 1.5), "slightly_high"),
        (at(hi * 2.1), "high"),
        (at(lo * 1.5), "slightly_low"),
        (at(lo * 2.1), "low"),
    ]
    for asking, want in cases:
        r = _judge(client, row, asking)
        assert r["judgment"] == want, (asking, r["judgment"])
        assert (r["fair_price"], r["range_low"], r["range_high"]) == (row["fair"], row["low"], row["high"])  # 표 숫자 그대로
    e = _judge(client, row, f)["explain"]
    # 설명 단계 6-3: ② = ① × (1 + 구 지수 변화), ③ = 적정가 ÷ ② − 1 — 화면이 보여 줄 값이 모두 있고 서로 맞는다
    assert set(e) == {"last_price", "last_floor", "last_contract_date", "index_change_pct", "adjusted_price", "model_adjust_pct"}
    assert math.isclose(e["adjusted_price"], e["last_price"] * (1 + e["index_change_pct"] / 100), rel_tol=1e-9)
    assert math.isclose(e["model_adjust_pct"], (f / e["adjusted_price"] - 1) * 100, rel_tol=1e-9)


def test_reference_rows_are_not_judged(client):
    row = _row(False)
    r = _judge(client, row, row["fair"] * 3)
    assert r["judgment"] == "reference" and r["reference_reason"] == row["reason"] != "" and r["explain"] is None


def test_unknown_inputs(client):
    row = _row(True)
    assert client.get("/api/complexes/없는단지").status_code == 404
    assert client.get(f"/api/complexes/{row['complex_id']}/fair-price?area=1.2345").status_code == 404
    bad = client.post(
        "/api/judgments", json={"complex_id": row["complex_id"], "area": float(row["area"]), "floor": 999, "asking_price": 1, "session_id": "pytest"}
    )
    assert bad.status_code == 422


def test_search_finds_by_name_and_address(client):
    items = client.get("/api/complexes?q=은마").json()["items"]
    assert items and items[0]["name"] == "은마" and len(items) <= 10
    # 같은 이름이 많은 단지(현대 29곳)는 동을 붙이면 그 동 단지만 나온다
    items = client.get("/api/complexes?q=현대 대치동").json()["items"]
    assert items and all(i["dong"] == "대치동" for i in items)


def test_default_area_is_most_traded_last_year(client):
    with psycopg.connect(OWNER) as conn:
        cid, want = conn.execute("""SELECT t.complex_id, t.area_m2 FROM serving.trade t JOIN serving.serving_current c ON true
            WHERE NOT t.cancelled AND t.contract_date <= c.base_date AND t.contract_date > c.base_date - 365 AND t.complex_id = '11680-218'
            GROUP BY 1, 2 ORDER BY count(*) DESC, max(t.contract_date) DESC LIMIT 1""").fetchone()
    p = client.get(f"/api/complexes/{cid}").json()
    assert p["default_area"] == float(want) and p["default_area"] in p["areas"]


def test_bar_uses_grade_scale(client):
    # 막대 축 = log(가격/적정가), 양 끝 = 2·lo · 2·hi (범위에서 반폭만큼 더 나간 곳 = '다소'와 한 단계 위의 경계)
    row = _row(True)
    lo, hi = row["lo"], row["hi"]
    b = _judge(client, row, row["fair"])["bar"]  # 호가 = 적정가 → r = 0
    w = 2 * (hi - lo)
    assert math.isclose(b["range_start"], -lo / w) and math.isclose(b["range_end"], (hi - 2 * lo) / w) and math.isclose(b["mark"], -2 * lo / w)
    assert not b["beyond"]
    far = _judge(client, row, int(row["fair"] * math.exp(hi * 2.5)))
    assert far["bar"]["mark"] == 1.0 and far["bar"]["beyond"] and far["judgment"] == "high"


def test_policy_window_matches_model(client):
    # 정책 Feature의 가장 긴 창(6개월) 안에 발표됐거나, 발표됐지만 아직 시행 전인 것만
    body = client.get("/api/regions/강남구/flow").json()
    base = pd.Timestamp(body["base_date"])
    assert body["policy_events"]
    for e in body["policy_events"]:
        d = pd.Timestamp(e["announce_date"] or e["effective_date"])
        pending = e["effective_date"] is not None and pd.Timestamp(e["effective_date"]) > base
        assert d <= base and (d > base - pd.DateOffset(months=6) or pending), e["event_id"]


def test_api_account_cannot_change_serving_tables():
    # 5-3: API 계정은 읽기 + 이벤트 두 표 쓰기만
    with psycopg.connect(DB) as conn, pytest.raises(psycopg.errors.InsufficientPrivilege):
        conn.execute("UPDATE serving.fair_price SET fair_price = 1 WHERE false")
