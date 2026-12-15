"""ai 스키마 읽기 · 쓰기 (ai-design 7장): 하루 · 월 비용, IP · ODsay 횟수, 답 저장, 호출 기록, 피드백."""

from __future__ import annotations

import hashlib
import os
from datetime import date
from pathlib import Path

from dotenv import load_dotenv
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb
from psycopg_pool import ConnectionPool

load_dotenv(Path(__file__).resolve().parents[3] / ".env")  # 이미 있는 환경 변수는 덮지 않는다 (배포에서는 Secret)


def conninfo() -> str:
    """JEGAP_AI_DB(접속 문자열) 또는 로컬 compose DB + .env의 ai 계정 비밀번호 (분석 API와 같은 방식)."""
    return os.environ.get("JEGAP_AI_DB") or f"host=127.0.0.1 port=5432 dbname=jegap user=jegap_ai password={os.environ['JEGAP_AI_DB_PASSWORD']}"


def ip_key(ip: str, day: date, salt: str) -> str:
    """IP 원문은 저장하지 않는다: 날마다 바뀌는 솔트 해시 (ai-design 7장)."""
    return "ip:" + hashlib.sha256(f"{salt}:{day}:{ip}".encode()).hexdigest()[:16]


class Store:
    def __init__(self, dsn: str | None = None):
        self.pool = ConnectionPool(dsn or conninfo(), kwargs={"row_factory": dict_row, "autocommit": True}, min_size=1, max_size=4, open=True)

    def close(self) -> None:
        self.pool.close()

    def _one(self, sql: str, args=()):
        with self.pool.connection() as c:
            return c.execute(sql, args).fetchone()

    def _run(self, sql: str, args=()) -> None:
        with self.pool.connection() as c:
            c.execute(sql, args)

    # ---- 답 저장 ----
    def get_answer(self, cache_key: str) -> dict | None:
        return self._one("SELECT answer_id, question, text, chips, prompt_version, model, trace_id FROM ai.answer WHERE cache_key = %s", (cache_key,))

    def put_answer(self, cache_key, question, text, chips, prompt_version, model, trace_id) -> int:
        """같은 키가 이미 있으면 먼저 것을 그대로 두고 그 id를 돌려준다 (동시에 두 번 만들어진 경우)."""
        r = self._one(
            """INSERT INTO ai.answer (cache_key, question, text, chips, prompt_version, model, trace_id) VALUES (%s, %s, %s, %s, %s, %s, %s)
               ON CONFLICT (cache_key) DO NOTHING RETURNING answer_id""",
            (cache_key, question, text, Jsonb(chips), prompt_version, model, trace_id),
        )
        return r["answer_id"] if r else self.get_answer(cache_key)["answer_id"]

    def answer_trace(self, answer_id: int) -> tuple[bool, str | None]:
        r = self._one("SELECT trace_id FROM ai.answer WHERE answer_id = %s", (answer_id,))
        return (r is not None, r["trace_id"] if r else None)

    def put_feedback(self, answer_id: int, vote: int) -> None:
        self._run("INSERT INTO ai.feedback (answer_id, vote) VALUES (%s, %s)", (answer_id, vote))

    # ---- 호출 기록 ----
    def log_call(self, question, prompt_version, model, outcome, cost_usd=0.0, latency_ms=None, usage=None) -> None:
        u = usage
        self._run(
            """INSERT INTO ai.call (question, prompt_version, model, outcome, cost_usd, latency_ms,
                                   input_tokens, output_tokens, cache_read_tokens, cache_write_tokens)
               VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)""",
            (
                question,
                prompt_version,
                model,
                outcome,
                cost_usd,
                latency_ms,
                getattr(u, "input_tokens", None),
                getattr(u, "output_tokens", None),
                getattr(u, "cache_read_input_tokens", None),
                getattr(u, "cache_creation_input_tokens", None),
            ),
        )

    def calls(self) -> list[dict]:
        with self.pool.connection() as c:
            return c.execute("SELECT * FROM ai.call ORDER BY id").fetchall()

    # ---- 비용 · 횟수 ----
    def add_cost(self, day: date, usd: float) -> None:
        self._run(
            """INSERT INTO ai.usage_daily (day, key, count, cost_usd) VALUES (%s, 'cost', 1, %s)
               ON CONFLICT (day, key) DO UPDATE SET count = usage_daily.count + 1, cost_usd = usage_daily.cost_usd + EXCLUDED.cost_usd""",
            (day, usd),
        )

    def spent(self, day: date) -> tuple[float, float]:
        """(그날 비용, 그 달 1일 ~ 그날 비용) USD."""
        r = self._one(
            """SELECT coalesce(sum(cost_usd) FILTER (WHERE day = %s), 0) AS d, coalesce(sum(cost_usd), 0) AS m
               FROM ai.usage_daily WHERE key = 'cost' AND day BETWEEN date_trunc('month', %s::date) AND %s""",
            (day, day, day),
        )
        return float(r["d"]), float(r["m"])

    def count(self, day: date, key: str) -> int:
        r = self._one("SELECT count FROM ai.usage_daily WHERE day = %s AND key = %s", (day, key))
        return r["count"] if r else 0

    def bump(self, day: date, key: str) -> None:
        self._run(
            "INSERT INTO ai.usage_daily (day, key, count) VALUES (%s, %s, 1) ON CONFLICT (day, key) DO UPDATE SET count = usage_daily.count + 1",
            (day, key),
        )

    def drop_old_ip(self, today: date) -> None:
        """IP 해시는 그날 한도에만 쓰고 하루 지나면 지운다 (ai-design 7장 · 8장)."""
        self._run("DELETE FROM ai.usage_daily WHERE key LIKE 'ip:%%' AND day < %s", (today,))
