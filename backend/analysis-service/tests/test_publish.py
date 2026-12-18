"""판 쓰기 (serving.publish): 쓰는 동안 화면이 막히지 않고, 처음 본 날짜가 남고, 옛 판은 KEEP개만. 빈 시험용 DB에서."""

from datetime import date, timedelta

import pandas as pd
import psycopg
from jegap_pipeline import serving
from psycopg.rows import dict_row


def _publish(conn, day, trades, **kw):
    cx = pd.DataFrame([{"complex_id": "11110-1", "name": "가", "gu": "종로구", "dong": "나", "lat": 37.5, "lon": 127.0}])
    cols = """address_jibun address_road households top_floor built_year station_exit_m elementary_school elementary_m assigned_school assigned_school_m
              school_zone_date dong_code parking_per_household""".split()
    cx[cols] = None
    cx["tags"], cx["rebuild_stage"], cx["main_complex"] = "", "", False
    fair = pd.DataFrame([{"base_date": day, "complex_id": "11110-1", "area_m2": 84.9, "floor": 3, "fair_price": 100, "range_low": 90, "range_high": 110,
                          "log_lo": -0.1, "log_hi": 0.1, "pred_log": 4.6, "segment_kind": "기존", "segment_band": "b", "segment_flow": "f",
                          "judgeable": True, "reference_reason": "", "last_price": 100, "last_days": 30, "last_floor": 3, "index_change": 0.0,
                          "last_price_adjusted": 100}])  # fmt: skip
    version = {"version": f"{day:%Y-%m}", "confirmed_month": "2026-10", "train_rows": 1, "model_file": "m", "note": ""}
    return serving.publish(
        conn, version, day, cx, pd.DataFrame(columns=["complex_id", "scope", "rank", "similar_id", "distance"]), fair, trades,
        pd.DataFrame(columns=["week", "gu"]), pd.DataFrame(columns=["event_id"]), pd.DataFrame(columns=["name"]),
        pd.DataFrame({"complex_id": [], "pyeong": pd.Series(dtype=int), "supply_m2": []}), **kw,
    )  # fmt: skip


def _trades(*keys, seen):
    return pd.DataFrame([{"trade_key": k, "complex_id": "11110-1", "area_m2": 84.9, "floor": 3, "building": None, "contract_date": date(2026, 11, 1),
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
