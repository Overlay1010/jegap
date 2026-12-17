"""배포 때 새 앱보다 먼저 도는 DB 칸 추가 (app.migrate). 빈 시험용 DB를 만들어 쓰고 지운다."""

import os

import psycopg
import pytest
from app import migrate
from jegap_pipeline import db
from psycopg.conninfo import make_conninfo

NAME = "pytest_migrate"


@pytest.fixture
def conn():
    try:
        admin = psycopg.connect(db.conninfo(), autocommit=True, connect_timeout=2)
    except psycopg.OperationalError:
        if os.environ.get("CI"):
            raise
        pytest.skip("서빙 DB 없음")
    with admin:
        admin.execute(f"DROP DATABASE IF EXISTS {NAME}")
        admin.execute(f"CREATE DATABASE {NAME}")
        with psycopg.connect(make_conninfo(db.conninfo(), dbname=NAME)) as c:
            yield c
        admin.execute(f"DROP DATABASE {NAME}")


def _has(conn, column):
    return conn.execute("SELECT count(*) FROM information_schema.columns WHERE table_schema = 'serving' AND column_name = %s", (column,)).fetchone()[0]


def test_empty_db_is_left_empty(conn):
    """빈 DB에 표를 만들면 db-load.sh가 '이미 데이터가 있다'며 멈춘다."""
    assert migrate.migrate(conn) is False
    assert conn.execute("SELECT to_regclass('serving.serving_current')").fetchone()[0] is None


def test_missing_column_is_added_and_rows_stay(conn):
    conn.execute(migrate.SCHEMA.read_text(encoding="utf-8"))
    conn.execute("ALTER TABLE serving.complex DROP COLUMN dong_code")
    conn.execute("INSERT INTO serving.school (name, kind, lat, lon, year) VALUES ('가', '초', 1, 1, 2026)")
    assert migrate.migrate(conn) is True
    assert _has(conn, "dong_code") == 1
    assert conn.execute("SELECT count(*) FROM serving.school").fetchone()[0] == 1
    assert migrate.migrate(conn) is True  # 여러 번 돌아도 된다
