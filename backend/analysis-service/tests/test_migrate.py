"""배포 때 새 앱보다 먼저 도는 DB 칸 추가 (app.migrate)."""

from app import main, migrate
from jegap_pipeline import db
from psycopg.conninfo import make_conninfo
from psycopg_pool import ConnectionPool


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


def test_one_row_current_becomes_one_row_per_kind(empty_db):
    """유형 칸이 없던 DB(2026-12-20 전): 지금 공개된 아파트 판이 그대로 아파트 판이 된다."""
    empty_db.execute(migrate.SCHEMA.read_text(encoding="utf-8"))
    empty_db.execute("""DROP TABLE serving.serving_current;
        CREATE TABLE serving.serving_current (id boolean PRIMARY KEY DEFAULT true CHECK (id), version text NOT NULL REFERENCES serving.model_version,
                                              base_date date NOT NULL);
        ALTER TABLE serving.complex DROP COLUMN kind; ALTER TABLE serving.trade DROP COLUMN kind; ALTER TABLE serving.model_version DROP COLUMN kind;
        INSERT INTO serving.model_version (version, confirmed_month, train_rows, model_file) VALUES ('2026-12', '2026-10', 1, 'm');
        INSERT INTO serving.serving_current (version, base_date) VALUES ('2026-12', '2026-12-18')""")
    for _ in range(2):  # 여러 번 돌아도 된다
        assert migrate.migrate(empty_db) is True
        assert empty_db.execute("SELECT kind, version, base_date::text FROM serving.serving_current").fetchall() == [("apartment", "2026-12", "2026-12-18")]
    empty_db.execute("INSERT INTO serving.model_version (version, confirmed_month, train_rows, model_file) VALUES ('x', '2026-10', 1, 'm')")
    empty_db.execute("INSERT INTO serving.serving_current (kind, version, base_date) VALUES ('officetel', 'x', '2026-12-18')")
    assert empty_db.execute("SELECT count(*) FROM serving.model_version WHERE kind = 'apartment'").fetchone()[0] == 2


def test_added_column_does_not_break_the_running_app(empty_db, monkeypatch):
    """배포 때 칸이 늘어난 직후, 아직 내려가지 않은 앱의 같은 조회가 계속 되어야 한다."""
    empty_db.execute(migrate.SCHEMA.read_text(encoding="utf-8"))
    empty_db.commit()
    with ConnectionPool(make_conninfo(db.conninfo(), dbname=empty_db.info.dbname), kwargs=main.pool.kwargs, min_size=1, max_size=1) as pool:
        monkeypatch.setattr(main, "pool", pool)
        for _ in range(8):  # psycopg는 같은 조회를 5번 넘게 하면 준비해 둔다
            main.q("SELECT * FROM serving.complex WHERE complex_id = %s", ("x",))
        empty_db.execute("ALTER TABLE serving.complex ADD COLUMN new_column int")
        empty_db.commit()
        for _ in range(8):
            assert main.q("SELECT * FROM serving.complex WHERE complex_id = %s", ("x",)) == []


def test_school_key_becomes_area_and_name(empty_db):
    """지역 칸이 없던 DB(2026-12-29 전): 있던 학교는 서울이 되고, 같은 이름의 경기 학교를 따로 넣을 수 있다."""
    empty_db.execute(migrate.SCHEMA.read_text(encoding="utf-8"))
    empty_db.execute("""DROP TABLE serving.school;
        CREATE TABLE serving.school (name text PRIMARY KEY, kind text NOT NULL, lat double precision NOT NULL, lon double precision NOT NULL,
                                     year integer NOT NULL);
        INSERT INTO serving.school VALUES ('계성초등학교', '초등학교', 37.5, 127.0, 2025);
        ALTER TABLE serving.region_flow_weekly DROP COLUMN area; ALTER TABLE serving.complex DROP COLUMN index_region""")
    for _ in range(2):  # 여러 번 돌아도 된다
        assert migrate.migrate(empty_db) is True
    empty_db.execute("INSERT INTO serving.school (area, name, kind, lat, lon, year) VALUES ('gyeonggi', '계성초등학교', '초등학교', 37.0, 127.1, 2025)")
    assert empty_db.execute("SELECT area, name FROM serving.school ORDER BY 1").fetchall() == [("gyeonggi", "계성초등학교"), ("seoul", "계성초등학교")]
    assert _has(empty_db, "index_region") == 1


def test_old_refresh_can_still_write_schools(empty_db):
    """배포 도중 아직 도는 예전 갱신 작업은 지역 칸을 모른다."""
    empty_db.execute(migrate.SCHEMA.read_text(encoding="utf-8"))
    empty_db.execute("INSERT INTO serving.school (name, kind, lat, lon, year) VALUES ('가', '초', 1, 1, 2026)")
    assert empty_db.execute("SELECT area FROM serving.school").fetchone()[0] == "seoul"
