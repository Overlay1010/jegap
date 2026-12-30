"""판 쓰기 (serving.publish): 쓰는 동안 화면이 막히지 않고, 처음 본 날짜가 남고, 옛 판은 KEEP개만. 빈 시험용 DB에서."""

from contextlib import contextmanager
from datetime import date, timedelta

import pandas as pd
import psycopg
import pytest
from jegap_pipeline import serving
from psycopg.rows import dict_row

NONE = pd.DataFrame(columns=["complex_id", "scope", "rank", "similar_id", "distance"])


def _publish(conn, day, trades, cid="11110-1", similar=NONE, common=True, tables=None, extra=None, **kw):
    cx = pd.DataFrame([{"complex_id": cid, "name": "가", "gu": "종로구", "dong": "나", "lat": 37.5, "lon": 127.0}])
    cols = """address_jibun address_road households top_floor built_year station_exit_m elementary_school elementary_m assigned_school assigned_school_m
              school_zone_date dong_code parking_per_household""".split()
    cx[cols] = None
    cx["tags"], cx["rebuild_stage"], cx["main_complex"] = "", "", False
    cx = cx.assign(**(extra or {}))
    fair = pd.DataFrame([{"base_date": day, "complex_id": cid, "area_m2": 84.9, "floor": 3, "fair_price": 100, "range_low": 90, "range_high": 110,
                          "log_lo": -0.1, "log_hi": 0.1, "pred_log": 4.6, "segment_kind": "기존", "segment_band": "b", "segment_flow": "f",
                          "judgeable": True, "reference_reason": "", "last_price": 100, "last_days": 30, "last_floor": 3, "index_change": 0.0,
                          "last_price_adjusted": 100}])  # fmt: skip
    version = {
        "version": f"{day:%Y-%m}" + ("" if cid == "11110-1" else f"-{kw['kind']}"),
        "confirmed_month": "2026-10",
        "train_rows": 1,
        "model_file": "m",
        "note": "",
    }
    return serving.publish(
        conn, version, day, cx, similar, fair, trades,
        *(tables or ([pd.DataFrame(columns=["week", "gu"]), pd.DataFrame(columns=["event_id"]), SCHOOL] if common else [None] * 3)),
        pd.DataFrame({"complex_id": [], "pyeong": pd.Series(dtype=int), "supply_m2": []}), **kw,
    )  # fmt: skip


SCHOOL = pd.DataFrame([{"name": "가초", "kind": "초등학교", "lat": 37.5, "lon": 127.0, "year": 2026}])


def _trades(*keys, seen, cid="11110-1"):
    return pd.DataFrame([{"trade_key": k, "complex_id": cid, "area_m2": 84.9, "floor": 3, "building": None, "contract_date": date(2026, 11, 1),
                          "price": 100, "trade_type": "중개거래", "cancelled": False, "cancel_date": None, "registered_date": None, "first_seen": seen}
                         for k in keys])  # fmt: skip


def test_first_seen_survives_the_next_edition(empty_db):
    _publish(empty_db, date(2026, 12, 4), _trades("a", seen=date(2026, 12, 3)))
    _publish(empty_db, date(2026, 12, 11), _trades("a", "b", seen=date(2026, 12, 11)))
    got = dict(empty_db.execute("SELECT trade_key, first_seen FROM serving.trade").fetchall())
    assert got == {"a": date(2026, 12, 3), "b": date(2026, 12, 11)}


def test_only_recent_editions_are_kept(empty_db):
    for i in range(serving.KEEP + 2):
        _publish(empty_db, date(2026, 11, 6) + timedelta(weeks=i), _trades("a", seen=date(2026, 11, 6)))
    days = [r[0] for r in empty_db.execute("SELECT DISTINCT base_date FROM serving.fair_price ORDER BY 1").fetchall()]
    assert days == [date(2026, 11, 6) + timedelta(weeks=i) for i in range(2, serving.KEEP + 2)]
    assert empty_db.execute("SELECT count(*) FROM serving.area_version").fetchone()[0] == serving.KEEP


OFFICETEL = "11500-O0a1b2c3d"


def _officetel(conn, day, *keys):
    similar = pd.DataFrame([{"complex_id": OFFICETEL, "scope": "same_gu", "rank": 1, "similar_id": OFFICETEL, "distance": 0.0}])
    return _publish(conn, day, _trades(*keys, seen=day, cid=OFFICETEL), cid=OFFICETEL, similar=similar, common=False, kind="officetel")


def test_publish_keeps_other_kind(empty_db):
    """오피스텔 판을 써도 아파트 거래 · 비슷한 단지 · 판 · 학교가 남고, 그 반대도 같다."""
    apt = pd.DataFrame([{"complex_id": "11110-1", "scope": "seoul", "rank": 1, "similar_id": "11110-1", "distance": 0.0}])
    _publish(empty_db, date(2026, 12, 4), _trades("a", seen=date(2026, 12, 4)), similar=apt)
    _officetel(empty_db, date(2026, 12, 11), "o1", "o2")
    _publish(empty_db, date(2026, 12, 18), _trades("a", "b", seen=date(2026, 12, 18)), similar=apt)
    q = lambda s: empty_db.execute(s).fetchall()  # noqa: E731
    assert q("SELECT trade_key, kind FROM serving.trade ORDER BY 1") == [("a", "apartment"), ("b", "apartment"), ("o1", "officetel"), ("o2", "officetel")]
    assert q("SELECT complex_id, scope FROM serving.similar_complex ORDER BY 1") == [("11110-1", "seoul"), (OFFICETEL, "same_gu")]
    assert q("SELECT kind, version, base_date FROM serving.serving_current ORDER BY 1") == [
        ("apartment", "2026-12", date(2026, 12, 18)),
        ("officetel", "2026-12-officetel", date(2026, 12, 11)),
    ]
    assert q("SELECT complex_id, kind FROM serving.complex ORDER BY 1") == [("11110-1", "apartment"), (OFFICETEL, "officetel")]
    assert q("SELECT name FROM serving.school") == [("가초",)]


def test_editions_are_kept_per_kind(empty_db):
    """오래된 판은 유형마다 따로 센다 — 오피스텔을 쓰다가 아파트의 되돌릴 판이 지워지면 안 된다."""
    _publish(empty_db, date(2026, 11, 6), _trades("a", seen=date(2026, 11, 6)))
    for i in range(1, serving.KEEP + 2):
        _officetel(empty_db, date(2026, 11, 6) + timedelta(weeks=i), "o")
    n = dict(empty_db.execute("SELECT v.kind, count(*) FROM serving.fair_price JOIN serving.model_version v USING (version) GROUP BY 1").fetchall())
    assert n == {"apartment": 1, "officetel": serving.KEEP}


def test_readers_are_not_blocked_while_publishing(empty_db, monkeypatch):
    """화면 조회가 판 쓰기(서버에서 수십 초)를 기다리면 안 된다."""
    _publish(empty_db, date(2026, 12, 4), _trades("a", seen=date(2026, 12, 3)))
    empty_db.commit()
    seen, real = [], serving.copy

    def copy(conn, table, df):
        with psycopg.connect(empty_db.info.dsn, password=empty_db.info.password, options="-c statement_timeout=2000", row_factory=dict_row) as r:
            seen.append(r.execute("""SELECT c.name, a.total FROM serving.complex c JOIN serving.area_version a USING (complex_id)
                                     JOIN serving.serving_current s USING (version, base_date)""").fetchone()["name"])  # fmt: skip
        return real(conn, table, df)

    monkeypatch.setattr(serving, "copy", copy)
    _publish(empty_db, date(2026, 12, 11), _trades("a", seen=date(2026, 12, 11)))
    assert set(seen) == {"가"}


def test_old_judgments_become_monthly_counts(empty_db):
    _publish(empty_db, date(2026, 12, 4), _trades("a", seen=date(2026, 12, 3)))
    rows = [("2025-11-03 10:00+09", "s1", 105), ("2025-11-03 11:00+09", "s1", 105), ("2025-11-20 10:00+09", "s2", 300), ("2025-12-01 09:00+09", "s3", 100)]
    for hour, session, asking in rows:
        empty_db.execute(
            """INSERT INTO serving.judgment_events (hour, session_id, complex_id, area_m2, floor, asking_price, fair_price, range_low, range_high,
                   judgment, reference_reason, version, base_date) VALUES
               (%s, %s, '11110-1', 84.9, 3, %s, 100, 90, 110, 'high', '', '2025-11', '2025-11-01')""",
            (hour, session, asking),
        )  # fmt: skip
    for _ in range(2):  # 두 번 돌려도 같다
        serving.retire_judgments(empty_db, date(2026, 12, 18), [6, 9, 15])
    left = [r[0] for r in empty_db.execute("SELECT session_id FROM serving.judgment_events").fetchall()]
    got = empty_db.execute("SELECT month, gu, price_band, judgment, ratio, n FROM serving.judgment_monthly ORDER BY ratio").fetchall()
    assert left == ["s3"]  # 12개월이 안 된 달은 원본 그대로
    assert [tuple(map(str, r)) for r in got] == [  # 같은 탭 · 같은 호가는 한 건, 0.5 미만 · 2 초과는 입력 오류 후보(0.49 · 2.01)
        ("2025-11-01", "종로구", "6억 미만", "high", "1.05", "1"),
        ("2025-11-01", "종로구", "6억 미만", "high", "2.01", "1"),
    ]


def test_search_without_area_hides_other_areas(empty_db, monkeypatch):
    """지역을 모르는 예전 화면은 area 없이 부른다. 거기에 경기 · 인천이 나오면 눌렀을 때 지도에 없는 단지다."""
    from app import main

    day, cid = date(2026, 12, 25), "41111-1"
    _publish(empty_db, day, _trades("a", seen=day))
    _publish(empty_db, day, _trades("c1", seen=day, cid=cid), cid=cid, common=False, kind="capital")

    class Pool:
        @contextmanager
        def connection(self):
            empty_db.row_factory = dict_row
            yield empty_db

    monkeypatch.setattr(main, "pool", Pool())
    assert [x["complex_id"] for x in main.search(q_="가")["items"]] == ["11110-1"]
    assert {x["complex_id"] for x in main.search(q_="가", area="seoul")["items"]} == {"11110-1", cid}


def _flow(area, gu):
    return pd.DataFrame([{"week": date(2026, 12, 14), "gu": gu, "region": "r", "published": date(2026, 12, 17), "sale_4w_pct": 0.1, "sale_13w_pct": 0.2,
                          "jeonse_4w_pct": 0.1, "rank_4w": 1, "top_rising": True, "area": area}])  # fmt: skip


@pytest.mark.parametrize("seoul_last", [True, False])
def test_seoul_edition_keeps_other_areas(empty_db, seoul_last):
    """학교 · 4주 집값은 지역마다 다른 판이 쓴다. 서울 판이 표를 통째로 바꾸면 경기 · 인천이 사라진다."""
    day, events = date(2026, 12, 25), pd.DataFrame(columns=["event_id"])
    seoul = lambda: _publish(empty_db, day, _trades("a", seen=day), tables=[_flow("seoul", "종로구"), events, SCHOOL.assign(area="seoul")])  # noqa: E731
    capital = lambda: _publish(empty_db, day, _trades("c", seen=day, cid="41171-1"), cid="41171-1", kind="capital",  # noqa: E731
                               tables=[_flow("gyeonggi", "안양시 만안구"), None, SCHOOL.assign(area="gyeonggi")])  # fmt: skip
    capital(), seoul()
    if not seoul_last:
        capital()
    q = lambda s: empty_db.execute(s).fetchall()  # noqa: E731
    assert q("SELECT area, name FROM serving.school ORDER BY 1") == [("gyeonggi", "가초"), ("seoul", "가초")]
    assert q("SELECT area, gu FROM serving.region_flow_weekly ORDER BY 1") == [("gyeonggi", "안양시 만안구"), ("seoul", "종로구")]


def test_index_region_is_stored_when_given(empty_db):
    day = date(2026, 12, 25)
    _publish(empty_db, day, _trades("a", seen=day))
    _publish(empty_db, day, _trades("c", seen=day, cid="41830-1"), cid="41830-1", kind="capital", common=False, extra={"index_region": "경기"})
    assert empty_db.execute("SELECT complex_id, index_region FROM serving.complex ORDER BY 1").fetchall() == [("11110-1", None), ("41830-1", "경기")]
