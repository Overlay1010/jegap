"""analysis API (설계 3-3). 서빙 표(Postgres `serving`)를 읽기만 한다 — 모델 없음 (3-1).

모든 응답에 version · base_date · confirmed_month (6-1 "모든 숫자에 기준일"). 호가는 POST 본문으로만 받고 로그에 남기지 않는다 (3-3).
판정 규칙은 apt_core.models.grade 그대로 (화면 · 판정 · AI가 같은 규칙). 판정 코드는 중립 영문 — 화면 문구는 프런트 문구 파일 (6-3 · 6-8).
"""

from __future__ import annotations

import math
import os
import secrets
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path

from apt_core.models import grade as gr
from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException, Query
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool
from pydantic import BaseModel, Field

# 접속 정보: JEGAP_API_DB(접속 문자열) 또는 로컬 compose DB + .env의 API 계정 비밀번호 (5-3: 비밀값은 환경 변수로만, 배포는 Secret)
load_dotenv(Path(__file__).resolve().parents[3] / ".env")
DB = os.environ.get("JEGAP_API_DB") or f"host=127.0.0.1 port=5432 dbname=jegap user=jegap_api password={os.environ['JEGAP_API_DB_PASSWORD']}"
GRADE_CODE = {"적정": "in_range", "다소 고평가": "slightly_high", "고평가": "high", "다소 저평가": "slightly_low", "저평가": "low"}
pool = ConnectionPool(DB, kwargs={"row_factory": dict_row}, open=False)


@asynccontextmanager
async def lifespan(_app):
    pool.open()
    yield
    pool.close()


app = FastAPI(title="JeGap analysis", lifespan=lifespan)


def q(sql: str, params=(), one=False):
    with pool.connection() as conn:
        cur = conn.execute(sql, params)
        return cur.fetchone() if one else cur.fetchall()


def current() -> dict:
    row = q(
        """SELECT c.version, c.base_date, v.confirmed_month FROM serving.serving_current c
               JOIN serving.model_version v USING (version)""",
        one=True,
    )
    if row is None:
        raise HTTPException(503, "공개된 판이 없습니다")
    return row


def complex_or_404(cid: str) -> dict:
    row = q("SELECT * FROM serving.complex WHERE complex_id = %s", (cid,), one=True)
    if row is None:
        raise HTTPException(404, "단지를 찾을 수 없습니다")
    return row


def count_event(kind: str, cid: str = "") -> None:
    with pool.connection() as conn:
        conn.execute(
            """INSERT INTO serving.events_daily (day, kind, complex_id, count) VALUES (current_date, %s, %s, 1)
                        ON CONFLICT (day, kind, complex_id) DO UPDATE SET count = events_daily.count + 1""",
            (kind, cid),
        )


@app.get("/api/meta")
def meta():
    return {**current(), "scope": "서울 아파트"}


@app.get("/api/complexes")
def search(q_: str = Query("", alias="q", max_length=50)):
    text = q_.strip()
    if len(text) < 1:
        return {"items": []}
    # 단어마다 이름 · 구 · 동 · 주소 어딘가에 있어야 한다 ("현대 대치동"). 2026-12-02 실측(단지 7,871곳을 이름 + 동으로 검색):
    # 1위 99.7% · 10위 안 100% (이전 방식 87.3% · 99.2% — 같은 이름 단지가 최대 29곳). 같은 순위 안에서는 세대수 큰 순 (추정: 큰 단지를 더 많이 찾는다,
    # 6-7 '많이 본 단지' 기록이 쌓이면 그것으로 바꾼다)
    toks = text.split()[:5]
    rows = q(
        """SELECT complex_id, name, gu, dong, address_road, households, built_year FROM serving.complex
                WHERE (SELECT bool_and(concat_ws(' ', name, gu, dong, address_jibun, address_road) ILIKE '%%' || t || '%%')
                       FROM unnest(%(toks)s::text[]) t)
                ORDER BY (name = %(first)s) DESC, (name ILIKE %(first)s || '%%') DESC, similarity(name, %(first)s) DESC,
                         households DESC NULLS LAST LIMIT 10""",
        {"toks": toks, "first": toks[0]},
    )
    return {"items": rows}


@app.get("/api/complexes/{cid}")
def complex_profile(cid: str):
    cur = current()
    cx = complex_or_404(cid)
    areas = q(
        """SELECT DISTINCT area_m2 FROM serving.fair_price WHERE version = %s AND base_date = %s AND complex_id = %s
                 ORDER BY area_m2""",
        (cur["version"], cur["base_date"], cid),
    )
    similar = q(
        """SELECT s.scope, s.rank, c.complex_id, c.name, c.gu, c.dong, c.households, c.built_year, c.tags
                   FROM serving.similar_complex s JOIN serving.complex c ON c.complex_id = s.similar_id
                   WHERE s.complex_id = %s ORDER BY s.scope, s.rank""",
        (cid,),
    )
    # 처음 보여 줄 면적 = 기준일 전 1년 해제 아닌 거래가 가장 많은 면적(같으면 최근 거래), 없으면 5년 전체 기준.
    # 2026-12-02 실측(면적 2개 이상 단지 5,474곳): 이 규칙이면 첫 화면 면적이 판정 가능한 단지 83.1% · 5년 기준 78.9% · 목록 가운데 67.6%
    top = q(
        """SELECT area_m2 FROM serving.trade
               WHERE complex_id = %(c)s AND NOT cancelled AND contract_date <= %(d)s AND area_m2 = ANY(%(areas)s)
               GROUP BY area_m2
               ORDER BY count(*) FILTER (WHERE contract_date > %(d)s::date - 365) DESC, count(*) DESC, max(contract_date) DESC LIMIT 1""",
        {"c": cid, "d": cur["base_date"], "areas": [a["area_m2"] for a in areas]},
        one=True,
    )
    count_event("complex_view", cid)
    return {
        **cur,
        "complex": cx,
        "areas": [float(a["area_m2"]) for a in areas],
        "default_area": float(top["area_m2"]) if top else (float(areas[0]["area_m2"]) if areas else None),
        "similar": {s: [r for r in similar if r["scope"] == s] for s in ("same_gu", "seoul")},
    }


def _area(area: float) -> Decimal:
    return Decimal(str(area)).quantize(Decimal("0.0001"))


@app.get("/api/complexes/{cid}/fair-price")
def fair_price(cid: str, area: float):
    cur = current()
    complex_or_404(cid)
    rows = q(
        """SELECT floor, fair_price, range_low, range_high, judgeable, reference_reason, segment_kind, segment_band, segment_flow,
                       last_price, last_days, last_floor, index_change, last_price_adjusted
                FROM serving.fair_price WHERE version = %s AND base_date = %s AND complex_id = %s AND area_m2 = %s ORDER BY floor""",
        (cur["version"], cur["base_date"], cid, _area(area)),
    )
    if not rows:
        raise HTTPException(404, "이 면적의 적정가가 없습니다 (5년간 거래된 면적만 제공)")
    return {**cur, "area_m2": area, "floors": rows}


@app.get("/api/complexes/{cid}/trades")
def trades(cid: str, area: float, limit: int = Query(5, ge=1, le=50)):
    cur = current()
    complex_or_404(cid)
    a = _area(area)
    rows = q(
        """SELECT contract_date, floor, building, price, trade_type, registered_date IS NOT NULL AS registered
                FROM serving.trade WHERE complex_id = %s AND area_m2 = %s AND NOT cancelled
                ORDER BY contract_date DESC, floor DESC LIMIT %s""",
        (cid, a, limit),
    )
    cancelled = q("SELECT count(*) AS n FROM serving.trade WHERE complex_id = %s AND area_m2 = %s AND cancelled", (cid, a), one=True)["n"]
    for r in rows:  # 기준일 뒤 거래는 적정가에 아직 반영 전 (6-3: 다음 금요일 판)
        r["after_base_date"] = r["contract_date"] > cur["base_date"]
    return {**cur, "area_m2": area, "trades": rows, "cancelled_count": cancelled}


@app.get("/api/regions/{gu}/flow")
def region_flow(gu: str, weeks: int = Query(13, ge=1, le=60)):
    cur = current()
    # 판 기준일까지 공표된 주만 (금요일 판 = 목요일 공표분까지)
    rows = q(
        """SELECT week, published, sale_4w_pct, sale_13w_pct, jeonse_4w_pct, rank_4w, top_rising, region,
                       sale_supply_demand, jeonse_supply_demand
                FROM serving.region_flow_weekly WHERE gu = %s AND published <= %s ORDER BY week DESC LIMIT %s""",
        (gu, cur["base_date"], weeks),
    )
    if not rows:
        raise HTTPException(404, "구를 찾을 수 없습니다")
    # 정책 = 모델이 보는 기간과 같게: 정책 Feature의 가장 긴 창이 6개월(정책_순강도_6m 등) + 발표됐지만 아직 시행 전(시행대기_*).
    # 개수 제한 없이 모두 (구별 6개월 중앙 10건 · 최대 31건, 2022 ~ 2026 실측) — 화면은 접어서 건수만 먼저 보여 준다
    events = q(
        """SELECT event_id, announce_date, effective_date, end_date, category, name, direction, target_scope, target_gu, source_url, verified
                  FROM serving.policy_event
                  WHERE coalesce(announce_date, effective_date) <= %(d)s
                    AND (coalesce(announce_date, effective_date) > %(d)s::date - interval '6 months' OR effective_date > %(d)s)
                    AND (target_gu IS NULL OR target_gu = '전체' OR %(gu)s = ANY(string_to_array(target_gu, ';')))
                  ORDER BY coalesce(announce_date, effective_date) DESC""",
        {"d": cur["base_date"], "gu": gu},
    )
    return {**cur, "gu": gu, "weeks": rows, "policy_events": events}


def _bar(r: float, lo: float, hi: float) -> dict:
    a, b = 2 * lo, 2 * hi
    pos = lambda x: min(1.0, max(0.0, (x - a) / (b - a)))  # noqa: E731
    return {"range_start": pos(lo), "range_end": pos(hi), "mark": pos(r), "beyond": r < a or r > b}


class JudgmentIn(BaseModel):
    complex_id: str = Field(max_length=20)
    area: float = Field(gt=0, lt=400)
    floor: int = Field(ge=1, le=120)
    asking_price: int = Field(gt=0, lt=10_000_000, description="만원")
    session_id: str = Field(default_factory=lambda: secrets.token_hex(8), max_length=40)


@app.post("/api/judgments")
def judge(body: JudgmentIn):
    cur = current()
    row = q(
        """SELECT * FROM serving.fair_price WHERE version = %s AND base_date = %s AND complex_id = %s AND area_m2 = %s AND floor = %s""",
        (cur["version"], cur["base_date"], body.complex_id, _area(body.area), body.floor),
        one=True,
    )
    if row is None:
        raise HTTPException(404, "이 단지 · 면적 · 층의 적정가가 없습니다")
    r = math.log(body.asking_price / row["fair_price"])
    if row["judgeable"]:
        g = gr.grade([r], [row["log_lo"]], [row["log_hi"]], [row["segment_kind"]])[0]
        judgment = GRADE_CODE[g]
    else:
        judgment = "reference"
    out = {
        **cur,
        "complex_id": body.complex_id,
        "area_m2": body.area,
        "floor": body.floor,
        "asking_price": body.asking_price,
        "judgment": judgment,
        "reference_reason": row["reference_reason"],
        "fair_price": row["fair_price"],
        "range_low": row["range_low"],
        "range_high": row["range_high"],
        "diff_pct": (body.asking_price / row["fair_price"] - 1) * 100,
        # 범위 막대 (화면은 계산하지 않는다, 6-1): 판정 규칙과 같은 눈금 — log(가격/적정가) 축의 양 끝 = 범위에서 반폭만큼 더 나간 곳
        # (= '다소'와 한 단계 위의 경계, 11 등급 규칙). 막대 위 위치 0 ~ 1, 끝 밖은 끝에 붙인다
        "bar": _bar(r, row["log_lo"], row["log_hi"]),
        "explain": None,
    }
    # 설명 단계 (6-3) — 참고용이면 보여 주지 않음. 시세 보정값이 없으면(그 구 주간 지수 없음) ②를 만들 수 없어 생략
    if row["judgeable"] and row["last_price"] is not None and row["last_price_adjusted"] is not None:
        out["explain"] = {
            "last_price": row["last_price"],
            "last_floor": row["last_floor"],
            "last_contract_date": cur["base_date"] - timedelta(days=int(row["last_days"])),
            # index_change = 모델 입력 log(지수 비율) → %
            "index_change_pct": math.expm1(row["index_change"]) * 100,
            "adjusted_price": row["last_price_adjusted"],
            "model_adjust_pct": (row["fair_price"] / row["last_price_adjusted"] - 1) * 100,
        }
    hour = datetime.now(timezone.utc).replace(minute=0, second=0, microsecond=0)
    with pool.connection() as conn:
        conn.execute(
            """INSERT INTO serving.judgment_events (hour, session_id, complex_id, area_m2, floor, asking_price, fair_price, range_low,
                        range_high, judgment, reference_reason, version, base_date) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)""",
            (
                hour,
                body.session_id,
                body.complex_id,
                _area(body.area),
                body.floor,
                body.asking_price,
                row["fair_price"],
                row["range_low"],
                row["range_high"],
                judgment,
                row["reference_reason"],
                cur["version"],
                cur["base_date"],
            ),
        )
    count_event("judgment", body.complex_id)
    count_event(f"judgment_{judgment}", body.complex_id)
    return out
