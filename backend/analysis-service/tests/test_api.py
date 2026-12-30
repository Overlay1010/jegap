"""analysis API ↔ 서빙 표 (로컬 끝단 연결). 서빙 DB가 없으면 건너뛴다 (`python -m jegap_pipeline.run --day ...`로 채운 뒤 실행)."""

import math
import os
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta

import pandas as pd
import psycopg
import pytest
from app import main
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
            """WITH apt AS (SELECT * FROM serving.serving_current WHERE kind = 'apartment')
            SELECT f.complex_id, f.area_m2, f.floor, f.fair_price, f.range_low, f.range_high, f.log_lo, f.log_hi, f.reference_reason
                            FROM serving.fair_price f JOIN apt c USING (version, base_date)
                            WHERE f.judgeable = %s AND NOT EXISTS (SELECT 1 FROM serving.fair_price o WHERE o.version = f.version
                                  AND o.base_date = f.base_date AND o.complex_id = f.complex_id AND o.area_m2 <> f.area_m2 AND abs(o.area_m2 - f.area_m2) < 1)
                            ORDER BY f.complex_id, f.area_m2, f.floor LIMIT 1""",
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
    assert set(e) == {"last_price", "last_floor", "last_contract_date", "index_change_pct", "index_region", "adjusted_price", "model_adjust_pct"}
    assert e["index_region"] is None  # 서울은 모두 자기 구 지수를 쓴다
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
    # 평형(반올림 ㎡)마다 기준일 전 1년 해제 아닌 거래를 합쳐 가장 많은 평형
    with psycopg.connect(OWNER) as conn:
        rows = conn.execute("""WITH apt AS (SELECT * FROM serving.serving_current WHERE kind = 'apartment')
            SELECT t.area_m2, count(*) FROM serving.trade t JOIN apt c ON true
            WHERE NOT t.cancelled AND t.contract_date <= c.base_date AND t.contract_date > c.base_date - 365 AND t.complex_id = '11680-218'
            GROUP BY 1""").fetchall()
    by_key: dict[int, int] = {}
    for a, n in rows:
        by_key[round(float(a))] = by_key.get(round(float(a)), 0) + n
    p = client.get("/api/complexes/11680-218").json()
    assert p["default_area"] == max(by_key, key=by_key.get) and p["default_area"] in p["areas"]


@pytest.fixture(scope="module")
def grouped():
    """같은 평형에 소수점만 다른 면적이 여럿인 단지 · 평형 하나 (예: 헬리오시티 84.94 ~ 84.99㎡ → 85㎡)."""
    with psycopg.connect(DB) as conn:
        cid, key, n = conn.execute("""WITH apt AS (SELECT * FROM serving.serving_current WHERE kind = 'apartment')
            SELECT f.complex_id, round(f.area_m2)::int, count(DISTINCT f.area_m2) FROM serving.fair_price f
            JOIN apt c USING (version, base_date) WHERE f.judgeable
            GROUP BY 1, 2 HAVING count(DISTINCT f.area_m2) >= 3 ORDER BY 3 DESC, 1 LIMIT 1""").fetchone()
    return cid, key


def test_areas_are_grouped_like_the_model(client, grouped):
    # 모델의 '같은 면적' = 반올림 ㎡ (apt_core last_trade). 화면 · API도 같은 묶음 — 소수점 면적을 줘도 같은 평형 값
    cid, key = grouped
    p = client.get(f"/api/complexes/{cid}").json()
    assert key in p["areas"] and all(isinstance(a, int) for a in p["areas"]) and len(p["areas"]) == len(set(p["areas"]))
    a = client.get(f"/api/complexes/{cid}/fair-price?area={key}").json()
    b = client.get(f"/api/complexes/{cid}/fair-price?area={key - 0.04}").json()
    assert a["floors"] == b["floors"] and a["area_m2"] == key and round(a["area_exact"]) == key


def test_explained_last_trade_is_in_the_trade_list(client, grouped):
    # 설명 단계 ①의 '기준으로 삼은 거래'가 바로 옆 거래 목록에 있다 (2026-12-04: 소수점 면적별 목록이면 없던 문제)
    cid, key = grouped
    floors = client.get(f"/api/complexes/{cid}/fair-price?area={key}").json()["floors"]
    row = next(f for f in floors if f["judgeable"])
    e = _judge(client, {"complex_id": cid, "area": key, "floor": row["floor"]}, row["fair_price"])["explain"]
    trades = client.get(f"/api/complexes/{cid}/trades?area={key}&limit=50").json()["trades"]
    assert any(t["contract_date"] == e["last_contract_date"] and t["price"] == e["last_price"] for t in trades)
    base = pd.Timestamp(body_base(client))
    for t in trades:  # 기준일 전 중개거래는 최근 것도 계산에 들어간다 (보정 B). 기준일부터의 거래 · 최근 직거래는 아니다
        d = pd.Timestamp(t["contract_date"])
        assert t["not_in_model"] == (d >= base or (d > base - pd.Timedelta(30, "D") and t["trade_type"] != "중개거래"))


def body_base(client) -> str:
    return client.get("/api/meta").json()["base_date"]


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


def test_search_only_returns_complexes_in_current_version(client):
    # 단지 표에는 옛 판에만 있는 단지가 남는다(보관 판의 외래 키) — 검색에 나오면 눌렀을 때 평형이 없는 화면이 된다
    with psycopg.connect(OWNER) as conn:
        stale = conn.execute("""WITH apt AS (SELECT * FROM serving.serving_current WHERE kind = 'apartment')
            SELECT c.name FROM serving.complex c WHERE c.kind = 'apartment' AND NOT EXISTS (SELECT 1 FROM serving.fair_price f
            JOIN apt s USING (version, base_date) WHERE f.complex_id = c.complex_id) ORDER BY c.complex_id""").fetchall()
    for (name,) in stale:
        for item in client.get(f"/api/complexes?q={name}").json()["items"]:
            assert client.get(f"/api/complexes/{item['complex_id']}").json()["areas"], name


# ---- 평형 표 serving.area_version (웹 설계 5-1, 2026-12-06): API는 평형을 이 표에서만 읽는다 ----
def _av(cid: str) -> dict:
    with psycopg.connect(DB) as conn:
        rows = conn.execute(
            """WITH apt AS (SELECT * FROM serving.serving_current WHERE kind = 'apartment')
            SELECT a.pyeong, a.area_exact, a.total, a.is_default FROM serving.area_version a
            JOIN apt c USING (version, base_date) WHERE a.complex_id = %s""",
            (cid,),
        ).fetchall()
    return {p: {"exact": float(e), "total": t, "default": d} for p, e, t, d in rows}


def test_profile_default_area_comes_from_area_version(client, grouped):
    cid, _ = grouped
    av = _av(cid)
    p = client.get(f"/api/complexes/{cid}").json()
    assert p["areas"] == sorted(av) and p["default_area"] == next(k for k, v in av.items() if v["default"])


def test_profile_gives_supply_area_and_parking_only_when_known(client, grouped):
    # 공급면적 · 세대당 주차는 아는 곳만 준다 — 모르는 평형은 supply에 없다 (web-design 7-2)
    cid, key = grouped
    with psycopg.connect(OWNER) as conn:
        old = conn.execute("SELECT parking_per_household FROM serving.complex WHERE complex_id = %s", (cid,)).fetchone()[0]
        kept = conn.execute("SELECT version, base_date, pyeong, supply_m2 FROM serving.area_version WHERE complex_id = %s", (cid,)).fetchall()
    try:
        with psycopg.connect(OWNER) as conn:
            conn.execute("UPDATE serving.complex SET parking_per_household = 1.33 WHERE complex_id = %s", (cid,))
            conn.execute("UPDATE serving.area_version SET supply_m2 = CASE WHEN pyeong = %s THEN 110.17 END WHERE complex_id = %s", (key, cid))
        p = client.get(f"/api/complexes/{cid}").json()
        assert p["complex"]["parking_per_household"] == 1.33 and p["supply"] == {str(key): 110.17}
    finally:
        with psycopg.connect(OWNER) as conn, conn.cursor() as cur:
            cur.execute("UPDATE serving.complex SET parking_per_household = %s WHERE complex_id = %s", (old, cid))
            cur.executemany(
                "UPDATE serving.area_version SET supply_m2 = %s WHERE version = %s AND base_date = %s AND complex_id = %s AND pyeong = %s",
                [(s, v, d, cid, k) for v, d, k, s in kept],
            )


def test_fair_price_uses_area_version_exact(client, grouped):
    cid, key = grouped
    v = _av(cid)[key]
    b = client.get(f"/api/complexes/{cid}/fair-price?area={key}").json()
    assert b["area_exact"] == v["exact"] and b["total"] == v["total"]
    assert abs(b["value"] - v["total"] / v["exact"] * 3.3058) <= 0.05


def test_rollback_reads_old_area_version(client):
    # 판 되돌리기(serving_current 한 줄 바꾸기) 뒤에는 평형 · 대표 면적이 그 판의 area_version 값이어야 한다 (거래 표는 새 판 그대로라도)
    with psycopg.connect(OWNER) as conn:
        cur = conn.execute("SELECT version, base_date FROM serving.serving_current WHERE kind = 'apartment'").fetchone()
        # 평형이 둘 이상이고, 그중 면적이 여럿 묶인 평형이 있는 단지
        cid, key = conn.execute(
            """SELECT a.complex_id, a.pyeong FROM serving.area_version a WHERE a.version = %s AND a.base_date = %s
            AND cardinality(a.members) >= 2 AND a.judgeable AND (SELECT count(*) FROM serving.area_version o WHERE (o.version, o.base_date, o.complex_id)
            = (a.version, a.base_date, a.complex_id)) >= 2 ORDER BY a.complex_id, a.pyeong LIMIT 1""",
            cur,
        ).fetchone()
        rows = conn.execute(
            """SELECT pyeong, area_exact, members, n1, total, judgeable, is_default FROM serving.area_version
            WHERE version = %s AND base_date = %s AND complex_id = %s""",
            (*cur, cid),
        ).fetchall()
        others = [r for r in rows if r[0] != key]
        assert others, "평형이 둘 이상인 단지가 필요"
        fake_default = others[0][0]
        # 가짜 옛 판: 같은 단지, 첫 평형을 다른 평형으로, key 평형의 대표 면적을 묶음 안 다른 면적으로
        conn.execute("""INSERT INTO serving.model_version (version, confirmed_month, train_rows, model_file, note)
            VALUES ('1999-01', '1998-11', 0, '-', 'pytest')""")
        alt = {}
        for p, exact, members, n1, total, j, _d in rows:
            e = next((m for m in members if m != exact), exact) if p == key else exact
            alt[p] = e
            conn.execute(
                """INSERT INTO serving.area_version VALUES ('1999-01', %s, %s, %s, %s, %s, %s, %s, %s, %s)""",
                (cur[1], cid, p, e, members, n1, total, j, p == fake_default),
            )
            conn.execute(
                """INSERT INTO serving.fair_price SELECT '1999-01', base_date, complex_id, area_m2, floor, fair_price, range_low, range_high,
                log_lo, log_hi, pred_log, segment_kind, segment_band, segment_flow, judgeable, reference_reason, last_price, last_days, last_floor,
                index_change, last_price_adjusted FROM serving.fair_price WHERE version = %s AND base_date = %s AND complex_id = %s AND area_m2 = %s""",
                (cur[0], cur[1], cid, e),
            )
        conn.execute("UPDATE serving.serving_current SET version = '1999-01' WHERE kind = 'apartment'")
    try:
        p = client.get(f"/api/complexes/{cid}").json()
        f = client.get(f"/api/complexes/{cid}/fair-price?area={key}").json()
        floor = f["floors"][0]["floor"]
        j = _judge(client, {"complex_id": cid, "area": key, "floor": floor}, f["floors"][0]["fair_price"])
        assert p["default_area"] == fake_default and f["area_exact"] == float(alt[key])
        m = client.get("/api/map?kind=apartment").json()  # 지도도 그 판 값 (판별 캐시)
        row = next(r for r in m["complexes"] if r[0] == cid)
        assert m["version"] == "1999-01" and row[8] == float(alt[fake_default])
        assert j["fair_price"] == f["floors"][0]["fair_price"] and j["version"] == "1999-01"
    finally:
        with psycopg.connect(OWNER) as conn:
            conn.execute("UPDATE serving.serving_current SET version = %s, base_date = %s WHERE kind = 'apartment'", cur)
            conn.execute("DELETE FROM serving.judgment_events WHERE version = '1999-01'")
            conn.execute("DELETE FROM serving.fair_price WHERE version = '1999-01'")
            conn.execute("DELETE FROM serving.area_version WHERE version = '1999-01'")
            conn.execute("DELETE FROM serving.model_version WHERE version = '1999-01'")


# ---- 지도 · 지역 · 학교 (웹 설계 5-1, 2026-12-06) ----
COLS = ["complex_id", "name", "gu", "dong", "lat", "lon", "households", "built_year", "area", "total", "value", "judgeable"]


@pytest.fixture(scope="module")
def mapdata(client):
    res = client.get("/api/map?kind=apartment")
    assert res.status_code == 200, res.text
    return res


def test_map_counts_and_values(client, mapdata):
    m = mapdata.json()
    rows = [dict(zip(COLS, r, strict=True)) for r in m["complexes"]]
    with psycopg.connect(DB) as conn:
        n = conn.execute(
            """WITH apt AS (SELECT * FROM serving.serving_current WHERE kind = 'apartment')
            SELECT count(DISTINCT complex_id) FROM serving.fair_price f JOIN apt c USING (version, base_date)"""
        ).fetchone()[0]
    assert len(rows) == n and len({r["complex_id"] for r in rows}) == n
    assert all(abs(r["value"] - r["total"] / r["area"] * 3.3058) <= 0.05 for r in rows)  # 0.1만원 단위
    for r in rows[:: max(1, n // 40)]:  # 단지 40곳: 지도 값 = 프로필 첫 평형의 예상 거래가 요약 (화면마다 같은 값)
        p = client.get(f"/api/complexes/{r['complex_id']}").json()
        f = client.get(f"/api/complexes/{r['complex_id']}/fair-price?area={p['default_area']}").json()
        assert (r["area"], r["total"], r["value"]) == (f["area_exact"], f["total"], f["value"])
        assert f["total"] == round(float(pd.Series([x["fair_price"] for x in f["floors"]]).median()))
    for k in ("gu", "dong", "complex"):
        b = m["breaks"][k]
        assert len(b) == 4 and b == sorted(b), k
    assert len(m["gu"]) == 25 and {"version", "base_date", "confirmed_month", "kind"} <= set(m)


def test_map_gu_and_dong_values_are_medians(mapdata):
    m = mapdata.json()
    rows = pd.DataFrame(m["complexes"], columns=COLS)
    gu = {g["gu"]: g for g in m["gu"]}
    assert math.isclose(gu["송파구"]["value"], rows.loc[rows["gu"] == "송파구", "value"].median(), rel_tol=1e-9)
    assert gu["송파구"]["n"] == int((rows["gu"] == "송파구").sum()) and gu["송파구"]["sale_4w_pct"] is not None
    with psycopg.connect(DB) as conn:
        code = dict(conn.execute("SELECT complex_id, dong_code FROM serving.complex").fetchall())
    rows["code"] = rows["complex_id"].map(code)
    d = next(x for x in m["dong"] if x["n"] >= 5)
    assert math.isclose(d["value"], rows.loc[rows["code"] == d["code"], "value"].median(), rel_tol=1e-9)


def test_unknown_kind_is_400(client):
    assert client.get("/api/map?kind=villa").status_code == 400
    assert client.get("/api/meta?kind=villa").status_code == 400


# ---- 오피스텔 (계획 2026-12-20-officetel-service Task 6): 같은 주소, 판은 건물의 유형으로 고른다 ----
def _orow(judgeable: bool) -> dict:
    with psycopg.connect(DB) as conn:
        r = conn.execute(
            """SELECT f.complex_id, a.pyeong, f.floor, f.fair_price, f.log_lo, f.log_hi FROM serving.fair_price f
               JOIN serving.serving_current c USING (version, base_date)
               JOIN serving.area_version a ON (a.version, a.base_date, a.complex_id, a.area_exact) = (f.version, f.base_date, f.complex_id, f.area_m2)
               WHERE c.kind = 'officetel' AND f.judgeable = %s ORDER BY f.complex_id, f.area_m2, f.floor LIMIT 1""",
            (judgeable,),
        ).fetchone()
    return dict(zip(["complex_id", "area", "floor", "fair", "lo", "hi"], r, strict=True))


def test_map_by_kind(client):
    a, o = client.get("/api/map?kind=apartment").json(), client.get("/api/map?kind=officetel").json()
    assert o["kind"] == "officetel" and a["kind"] == "apartment" and o["version"] != a["version"]
    ids = {r[0] for r in o["complexes"]}
    assert ids and not ids & {r[0] for r in a["complexes"]} and all("-O" in i for i in ids)
    assert o["breaks"]["complex"] != a["breaks"]["complex"] and len(o["breaks"]["complex"]) == 4
    assert client.get("/api/map?kind=apartment").headers["etag"] == client.get("/api/map?kind=apartment").headers["etag"] != ""
    assert client.get("/api/meta?kind=officetel").json()["version"] == o["version"]


def test_search_returns_both_kinds(client):
    o = _orow(True)
    name = client.get(f"/api/complexes/{o['complex_id']}").json()["complex"]["name"]
    items = client.get(f"/api/complexes?q={name}").json()["items"]
    assert any(i["complex_id"] == o["complex_id"] and i["kind"] == "officetel" for i in items)
    assert all(i["kind"] == "apartment" for i in client.get("/api/complexes?q=은마").json()["items"])


def test_officetel_profile(client):
    o = _orow(True)
    p = client.get(f"/api/complexes/{o['complex_id']}").json()
    assert p["complex"]["kind"] == "officetel" and p["version"].endswith("officetel") and o["area"] in p["areas"]
    near = p["similar"]["same_gu"]
    assert len(near) == 5 and {s["gu"] for s in near} == {p["complex"]["gu"]} and all("-O" in s["complex_id"] for s in near)
    f = client.get(f"/api/complexes/{o['complex_id']}/fair-price?area={o['area']}").json()
    assert f["version"] == p["version"] and any(x["floor"] == o["floor"] for x in f["floors"])


def test_officetel_recent_trades_marked(client):
    """오피스텔 판은 기준일 30일 전까지의 중개거래로 계산한다 (아파트는 최근 거래 보정 B로 기준일 전까지)."""
    with psycopg.connect(DB) as conn:
        cid, area = conn.execute("""SELECT t.complex_id, round(t.area_m2)::int FROM serving.trade t JOIN serving.serving_current c ON c.kind = 'officetel'
            WHERE t.kind = 'officetel' AND NOT t.cancelled AND t.contract_date > c.base_date - 30 AND t.contract_date < c.base_date
            AND t.trade_type = '중개거래' ORDER BY t.contract_date DESC LIMIT 1""").fetchone()
    body = client.get(f"/api/complexes/{cid}/trades?area={area}&limit=50").json()
    base, marks = date.fromisoformat(body["base_date"]), set()
    for t in body["trades"]:
        recent = date.fromisoformat(t["contract_date"]) > base - timedelta(days=30)
        assert t["not_in_model"] == (recent or t["trade_type"] == "직거래"), t
        marks.add(t["not_in_model"])
    assert True in marks  # 고른 30일 안 중개거래


def test_officetel_judgment(client):
    o = _orow(True)
    inside = _judge(client, o, o["fair"])
    assert inside["judgment"] == "in_range" and inside["version"].endswith("officetel")
    assert inside["explain"]["index_change_pct"] is None  # 오피스텔은 지수로 보정하지 않는다
    assert inside["explain"]["adjusted_price"] == inside["explain"]["last_price"]
    high = _judge(client, o, int(o["fair"] * math.exp(o["hi"] * 2.1)))
    assert high["judgment"] == "high"
    ref = _orow(False)
    assert _judge(client, ref, ref["fair"])["judgment"] == "reference"


def test_map_etag_304(client, mapdata):
    tag = mapdata.headers["etag"]
    assert "apartment" in tag and client.get("/api/map?kind=apartment", headers={"If-None-Match": tag}).status_code == 304


def test_search_returns_regions_and_schools(client):
    body = client.get("/api/complexes?q=송파").json()
    assert {"area": "seoul", "gu": "송파구", "dong": None, "city": False} in body["regions"] and "items" in body
    with psycopg.connect(DB) as conn:
        name = conn.execute("SELECT name FROM serving.school WHERE area = 'seoul' ORDER BY name LIMIT 1").fetchone()[0]
    hits = client.get(f"/api/complexes?q={name[:4]}").json()["schools"]
    assert any(h["name"] == name for h in hits) and len(hits) <= 5


def test_school_search_joint_zone(client):
    # 공동통학구역(배정 학교 둘) 단지는 두 학교 검색 모두에 나온다
    with psycopg.connect(DB) as conn:
        cid, names = conn.execute("""WITH apt AS (SELECT * FROM serving.serving_current WHERE kind = 'apartment')
            SELECT c.complex_id, c.assigned_school FROM serving.complex c WHERE c.assigned_school LIKE '%% · %%'
            AND EXISTS (SELECT 1 FROM serving.area_version a JOIN apt s USING (version, base_date) WHERE a.complex_id = c.complex_id)
            ORDER BY 1 LIMIT 1""").fetchone()
    for name in names.split(" · "):
        body = client.get(f"/api/schools/{name}/complexes").json()
        assert cid in body["complex_ids"] and body["school"]["name"] == name and body["zone_date"]
    assert client.get("/api/schools/없는학교/complexes").status_code == 404


def test_map_is_gzipped(client):
    res = client.get("/api/map?kind=apartment", headers={"Accept-Encoding": "gzip"})
    assert res.headers.get("content-encoding") == "gzip"


def test_map_refreshes_when_same_version_is_rewritten(client):
    # 같은 (판, 기준일)을 다시 쓰면(published_at 갱신) 지도 캐시 · ETag도 새로 — 패널은 새 값인데 지도만 옛 값이면 안 된다 (최종 검토 2026-12-06)
    first = client.get("/api/map?kind=apartment")
    cid, total = first.json()["complexes"][0][0], first.json()["complexes"][0][9]
    with psycopg.connect(OWNER) as conn:
        cur = conn.execute("SELECT version, base_date FROM serving.serving_current WHERE kind = 'apartment'").fetchone()
        old_pub = conn.execute("SELECT published_at FROM serving.model_version WHERE version = %s", (cur[0],)).fetchone()[0]
        conn.execute("UPDATE serving.area_version SET total = total + 1 WHERE version = %s AND base_date = %s AND complex_id = %s AND is_default", (*cur, cid))
        conn.execute("UPDATE serving.model_version SET published_at = published_at + interval '1 second' WHERE version = %s", (cur[0],))
    try:
        second = client.get("/api/map?kind=apartment", headers={"If-None-Match": first.headers["etag"]})
        assert second.status_code == 200 and second.headers["etag"] != first.headers["etag"]
        row = next(r for r in second.json()["complexes"] if r[0] == cid)
        assert row[9] == total + 1
    finally:
        with psycopg.connect(OWNER) as conn:
            conn.execute(
                "UPDATE serving.area_version SET total = total - 1 WHERE version = %s AND base_date = %s AND complex_id = %s AND is_default", (*cur, cid)
            )
            conn.execute("UPDATE serving.model_version SET published_at = %s WHERE version = %s", (old_pub, cur[0]))


def _record_counts(cid: str) -> tuple[int, int, int]:
    with psycopg.connect(OWNER) as conn:
        ev = dict(
            conn.execute(
                "SELECT kind, coalesce(sum(count), 0) FROM serving.events_daily WHERE complex_id = %s AND kind IN ('complex_view', 'judgment') GROUP BY kind",
                (cid,),
            ).fetchall()
        )
        n = conn.execute("SELECT count(*) FROM serving.judgment_events WHERE complex_id = %s AND session_id = 'pytest'", (cid,)).fetchone()[0]
    return int(ev.get("complex_view", 0)), int(ev.get("judgment", 0)), n


def _judge_body(row, record=None):
    body = {"complex_id": row["complex_id"], "area": float(row["area"]), "floor": row["floor"], "asking_price": row["fair"], "session_id": "pytest"}
    return body if record is None else {**body, "record": record}


def test_record_false_writes_nothing(client):
    # ai-service가 같은 조회를 다시 불러도 판정 기록 · 조회 수가 부풀지 않게 (ai-design 5장)
    row = _row(True)
    cid = row["complex_id"]
    plain_profile = client.get(f"/api/complexes/{cid}").json()
    plain_judge = client.post("/api/judgments", json=_judge_body(row)).json()
    before = _record_counts(cid)
    quiet_profile = client.get(f"/api/complexes/{cid}?record=false")
    quiet_judge = client.post("/api/judgments", json=_judge_body(row, False))
    assert quiet_profile.status_code == quiet_judge.status_code == 200
    assert quiet_profile.json() == plain_profile
    assert quiet_judge.json() == plain_judge and quiet_judge.json()["explain"] is not None
    assert _record_counts(cid) == before


def test_record_default_still_writes(client):
    row = _row(True)
    cid = row["complex_id"]
    v, j, n = _record_counts(cid)
    client.get(f"/api/complexes/{cid}")
    client.post("/api/judgments", json=_judge_body(row))
    assert _record_counts(cid) == (v + 1, j + 1, n + 1)


def test_map_is_built_once_when_requests_arrive_together(client, monkeypatch):
    """서비스가 막 뜬 직후 여럿이 함께 열어도 한 번만 만든다 (검토 2026-12-15: 30개 요청에 10~23번 만들었다)"""
    built, real = [], main.jsonable_encoder
    monkeypatch.setattr(main, "jsonable_encoder", lambda b: (built.append(1), time.sleep(0.2), real(b))[-1])
    main._map_cache.clear()
    with ThreadPoolExecutor(8) as ex:
        codes = list(ex.map(lambda _: client.get("/api/map?kind=apartment").status_code, range(8)))
    assert codes == [200] * 8 and len(built) == 1


def test_map_is_built_and_compressed_once(client, monkeypatch):
    """지도는 판마다 한 번만 만들고 압축한다 — 요청마다 하면 135ms (2026-12-15 부하 시험)"""
    plain = client.get("/api/map?kind=apartment", headers={"Accept-Encoding": "identity"})
    assert "content-encoding" not in plain.headers

    def again(*_a, **_k):
        raise AssertionError("다시 만들었다")

    monkeypatch.setattr("app.main.jsonable_encoder", again)
    monkeypatch.setattr("gzip.compress", again)
    monkeypatch.setattr("gzip.GzipFile.write", again)
    zipped = client.get("/api/map?kind=apartment", headers={"Accept-Encoding": "gzip"})
    assert zipped.headers["content-encoding"] == "gzip" and "accept-encoding" in zipped.headers["vary"].lower()
    assert zipped.json() == plain.json() and zipped.headers["etag"] == plain.headers["etag"]
