"""배포 때 새 앱보다 먼저 도는 DB 칸 추가 (app.migrate)."""

from app import migrate


def _has(conn, column):
    return conn.execute("SELECT count(*) FROM information_schema.columns WHERE table_schema = 'serving' AND column_name = %s", (column,)).fetchone()[0]


def test_empty_db_is_left_empty(empty_db):
    """빈 DB에 표를 만들면 db-load.sh가 '이미 데이터가 있다'며 멈춘다."""
    assert migrate.migrate(empty_db) is False
    assert empty_db.execute("SELECT to_regclass('serving.serving_current')").fetchone()[0] is None


def test_missing_column_is_added_and_rows_stay(empty_db):
    empty_db.execute(migrate.SCHEMA.read_text(encoding="utf-8"))
    empty_db.execute("ALTER TABLE serving.complex DROP COLUMN dong_code")
    empty_db.execute("INSERT INTO serving.school (name, kind, lat, lon, year) VALUES ('가', '초', 1, 1, 2026)")
    assert migrate.migrate(empty_db) is True
    assert _has(empty_db, "dong_code") == 1
    assert empty_db.execute("SELECT count(*) FROM serving.school").fetchone()[0] == 1
    assert migrate.migrate(empty_db) is True  # 여러 번 돌아도 된다
