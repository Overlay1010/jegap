"""배포 때 새 앱보다 먼저 DB에 빠진 표 · 칸을 더한다 (차트의 migrate Job). 접속 정보는 PG* 환경 변수로 받는다."""

from pathlib import Path

import psycopg

SCHEMA = Path(__file__).parents[2] / "pipeline/jegap_pipeline/schema.sql"


def migrate(conn: psycopg.Connection) -> bool:
    # 빈 DB는 그대로 둔다 — 표가 생기면 db-load.sh가 데이터가 있는 줄 알고 멈춘다
    if conn.execute("SELECT to_regclass('serving.serving_current')").fetchone()[0] is None:
        return False
    conn.execute("SET LOCAL lock_timeout = '10s'")  # 잠금을 오래 기다리면 그동안 서비스 조회도 막힌다 → 포기하고 Job이 다시 한다
    conn.execute(SCHEMA.read_text(encoding="utf-8"))
    return True


if __name__ == "__main__":
    with psycopg.connect("") as c:
        print("DB 칸 확인함" if migrate(c) else "빈 DB — 건너뜀")
