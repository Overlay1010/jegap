"""analysis API (설계 3-3). 서빙 표(Postgres `serving`)를 읽기만 한다 — 모델 없음 (3-1).

모든 응답에 version · base_date · confirmed_month (6-1 "모든 숫자에 기준일"). 호가는 POST 본문으로만 받고 로그에 남기지 않는다 (3-3).
판정 규칙은 apt_core.models.grade 그대로 (화면 · 판정 · AI가 같은 규칙). 판정 코드는 중립 영문 — 화면 문구는 프런트 문구 파일 (6-3 · 6-8).
"""

from __future__ import annotations

import gzip
import json
import math
import os
import secrets
import threading
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path

import numpy as np
import psycopg
from apt_core.models import grade as gr
from dotenv import load_dotenv
from fastapi import FastAPI, Header, HTTPException, Query, Response
from fastapi.encoders import jsonable_encoder
from fastapi.middleware.gzip import GZipMiddleware
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool
from pydantic import BaseModel, Field

from app import alert

# 접속 정보: JEGAP_API_DB(접속 문자열) 또는 로컬 compose DB + .env의 API 계정 비밀번호 (5-3: 비밀값은 환경 변수로만, 배포는 Secret)
load_dotenv(Path(__file__).resolve().parents[3] / ".env")
DB = os.environ.get("JEGAP_API_DB") or f"host=127.0.0.1 port=5432 dbname=jegap user=jegap_api password={os.environ['JEGAP_API_DB_PASSWORD']}"
PYEONG_M2 = 3.3058  # 3.3㎡당 (화면 '3.3㎡당 예상 거래가', glossary)


def _per_pyeong(total: int, area: float) -> float:
    """3.3㎡당 만원, 0.1만원 단위 (지도 응답 크기 — 8천 행 gzip 377KB → 줄임, 2026-12-06). 지도 · 예상 거래가 API가 같은 함수"""
    return round(total / area * PYEONG_M2, 1)


GRADE_CODE = {"적정": "in_range", "다소 고평가": "slightly_high", "고평가": "high", "다소 저평가": "slightly_low", "저평가": "low"}
pool = ConnectionPool(DB, kwargs={"row_factory": dict_row}, open=False)


@asynccontextmanager
async def lifespan(_app):
    pool.open()
    yield
    pool.close()


app = FastAPI(title="JeGap analysis", lifespan=lifespan)
alert.install(app, "analysis")
# 지도 응답 909KB → gzip 261KB (2026-12-06 측정). 휴대폰 4G에서 첫 말풍선이 압축 없이 6.5초 걸려서
app.add_middleware(GZipMiddleware, minimum_size=1000)


def q(sql: str, params=(), one=False):
    with pool.connection() as conn:
        try:
            cur = conn.execute(sql, params)
        except psycopg.errors.FeatureNotSupported:  # 배포 때 칸이 늘면 준비해 둔 SELECT *가 연결마다 한 번 실패한다 (2026-12-23)
            conn.rollback()
            cur = conn.execute(sql, params, prepare=False)
        return cur.fetchone() if one else cur.fetchall()


KINDS = {"apartment": "서울 아파트", "officetel": "서울 오피스텔"}  # 유형마다 판이 하나씩 (serving_current)


def current(kind: str = "apartment") -> dict:
    if kind not in KINDS:
        raise HTTPException(400, "모르는 주택 유형입니다")
    row = q(
        """SELECT c.version, c.base_date, v.confirmed_month FROM serving.serving_current c
               JOIN serving.model_version v USING (version) WHERE c.kind = %s""",
        (kind,),
        one=True,
    )
    if row is None:
        raise HTTPException(503, "공개된 판이 없습니다")
    return row


def current_of(cid: str) -> tuple[dict, dict]:
    """(그 건물의 유형의 지금 판, 건물). 건물이 없으면 404."""
    cx = complex_or_404(cid)
    return current(cx["kind"]), cx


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
def meta(kind: str = "apartment"):
    return {**current(kind), "kind": kind, "scope": KINDS.get(kind)}


@app.get("/api/complexes")
def search(q_: str = Query("", alias="q", max_length=50)):
    text = q_.strip()
    if len(text) < 1:
        return {"items": []}
    # 단어마다 이름 · 구 · 동 · 주소 어딘가에 있어야 한다 ("현대 대치동"). 2026-12-02 실측(단지 7,871곳을 이름 + 동으로 검색):
    # 1위 99.7% · 10위 안 100% (이전 방식 87.3% · 99.2% — 같은 이름 단지가 최대 29곳). 같은 순위 안에서는 세대수 큰 순 (추정: 큰 단지를 더 많이 찾는다,
    # 6-7 '많이 본 단지' 기록이 쌓이면 그것으로 바꾼다)
    toks = text.split()[:5]
    cur = current()
    rows = q(
        """SELECT complex_id, name, gu, dong, address_road, households, built_year, kind FROM serving.complex
                WHERE kind = ANY(%(kinds)s)  -- 화면이 준비된 유형만 (경기 · 인천 판은 DB에 먼저 들어온다)
                  AND (SELECT bool_and(concat_ws(' ', name, gu, dong, address_jibun, address_road) ILIKE '%%' || t || '%%')
                       FROM unnest(%(toks)s::text[]) t)
                  -- 지금 판에 예상 거래가가 있는 단지만 (단지 표는 보관 중인 옛 판을 위해 지우지 않는다 — 12월 판 기준 옛 판에만 있는 단지 5곳)
                  AND EXISTS (SELECT 1 FROM serving.fair_price f JOIN serving.serving_current s USING (version, base_date)
                              WHERE s.kind = complex.kind AND f.complex_id = complex.complex_id)
                ORDER BY (name = %(first)s) DESC, (name ILIKE %(first)s || '%%') DESC, similarity(name, %(first)s) DESC,
                         households DESC NULLS LAST LIMIT 10""",
        {"toks": toks, "first": toks[0], "kinds": list(KINDS)},
    )
    # 지역 · 학교 (웹 설계 4-2): 첫 단어가 구 · 동 이름이나 학교 이름에 들어가면. 지금 아파트 판에 단지가 있는 구 · 동만
    regions = q(
        """SELECT gu, dong FROM (
               SELECT DISTINCT c.gu, NULL::text AS dong FROM serving.complex c WHERE c.gu ILIKE '%%' || %(t)s || '%%'
               UNION SELECT DISTINCT c.gu, c.dong FROM serving.complex c WHERE c.dong ILIKE '%%' || %(t)s || '%%') r
           WHERE EXISTS (SELECT 1 FROM serving.area_version a JOIN serving.complex c2 USING (complex_id)
                         WHERE a.version = %(v)s AND a.base_date = %(d)s AND c2.gu = r.gu AND (r.dong IS NULL OR c2.dong = r.dong))
           ORDER BY dong NULLS FIRST, gu, dong LIMIT 5""",
        {"t": toks[0], "v": cur["version"], "d": cur["base_date"]},
    )
    schools = q("SELECT name, lat, lon FROM serving.school WHERE name ILIKE '%%' || %s || '%%' ORDER BY name LIMIT 5", (toks[0],))
    return {"items": rows, "regions": regions, "schools": schools}


def _key(area) -> int:
    """평형 = 전용면적 반올림 ㎡ — 모델의 '같은 면적'과 같은 규칙(apt_core last_trade: pandas round(0), 반올림 동률은 짝수 쪽).
    파이썬 round도 같은 규칙이다. 84.94 ~ 84.99㎡처럼 동마다 소수점만 다른 면적을 한 평형으로 보여 준다 (2026-12-04 사용자 결정)"""
    return round(float(area))


def _areas(cur: dict, cid: str) -> dict[int, dict]:
    """평형 → 대표 면적 · 묶인 면적 · 최근 1년 거래 수 · 층별 예상 거래가 가운데 값 · 첫 평형 여부.
    판마다 남긴 serving.area_version만 읽는다 — 요청마다 거래 표로 계산하면 판을 되돌렸을 때 지도 값과 어긋난다 (웹 설계 5-1, 2026-12-06).
    규칙(대표 = 기준일 전 1년 해제 아닌 거래가 가장 많은 면적, 첫 평형 = 그런 평형)은 jegap_pipeline.areas. 같은 층이면 묶음 안 면적끼리
    예상 거래가 차이가 작다 (헬리오시티 85㎡ 12층: 6개 면적 28억 2,660 ~ 28억 2,832, 0.06%)."""
    rows = q(
        """SELECT pyeong, area_exact, members, n1, total, judgeable, is_default, supply_m2 FROM serving.area_version
           WHERE version = %s AND base_date = %s AND complex_id = %s""",
        (cur["version"], cur["base_date"], cid),
    )
    return {r["pyeong"]: r for r in rows}


def _group_or_404(cur: dict, cid: str, area: float) -> dict:
    g = _areas(cur, cid).get(_key(area))
    if g is None:
        raise HTTPException(404, "이 면적의 예상 거래가가 없습니다 (5년간 거래된 면적만 제공)")
    return g


@app.get("/api/complexes/{cid}")
def complex_profile(cid: str, record: bool = True):
    cur, cx = current_of(cid)
    groups = _areas(cur, cid)
    similar = q(
        """SELECT s.scope, s.rank, c.complex_id, c.name, c.gu, c.dong, c.households, c.built_year, c.tags
                   FROM serving.similar_complex s JOIN serving.complex c ON c.complex_id = s.similar_id
                   WHERE s.complex_id = %s ORDER BY s.scope, s.rank""",
        (cid,),
    )
    # 처음 보여 줄 평형 = 기준일 전 1년 해제 아닌 거래가 가장 많은 평형(같으면 5년 거래 수 · 최근 거래), 거래가 없으면 가장 작은 평형 (area_version).
    # 2026-12-02 실측은 평형으로 묶기 전(소수점 면적 단위) 값: 첫 화면 면적이 판정 가능한 단지 83.1% · 5년 기준 78.9% · 목록 가운데 67.6%
    default = next((k for k, g in groups.items() if g["is_default"]), None)
    if record:  # ai-service는 false로 불러 조회 수가 부풀지 않게 (ai-design 5장)
        count_event("complex_view", cid)
    return {
        **cur,
        "complex": cx,
        "areas": sorted(groups),
        "supply": {k: g["supply_m2"] for k, g in groups.items() if g["supply_m2"] is not None},  # 공급면적 ㎡ — 아는 평형만 (facts.supply)
        "default_area": default,
        "similar": {s: [r for r in similar if r["scope"] == s] for s in ("same_gu", "seoul")},
    }


def _area(area: float) -> Decimal:
    return Decimal(str(area)).quantize(Decimal("0.0001"))


@app.get("/api/complexes/{cid}/fair-price")
def fair_price(cid: str, area: float):
    """area = 평형(반올림 ㎡). 소수점 면적을 줘도 그 평형으로 본다. 값은 평형의 대표 면적 행 (area_version).
    total = 대표 면적 층별 예상 거래가 가운데 값, value = 3.3㎡당 — 지도 · 목록과 같은 열이라 같은 값 (화면은 계산하지 않는다)."""
    cur, _ = current_of(cid)
    g = _group_or_404(cur, cid, area)
    rows = q(
        """SELECT floor, fair_price, range_low, range_high, judgeable, reference_reason, segment_kind, segment_band, segment_flow,
                       last_price, last_days, last_floor, index_change, last_price_adjusted
                FROM serving.fair_price WHERE version = %s AND base_date = %s AND complex_id = %s AND area_m2 = %s ORDER BY floor""",
        (cur["version"], cur["base_date"], cid, g["area_exact"]),
    )
    exact = float(g["area_exact"])
    return {**cur, "area_m2": _key(area), "area_exact": exact, "total": g["total"], "value": _per_pyeong(g["total"], exact), "floors": rows}


@app.get("/api/complexes/{cid}/trades")
def trades(cid: str, area: float, limit: int = Query(5, ge=1, le=50)):
    """area = 평형. 같은 평형(반올림 ㎡)의 모든 면적 거래 — 설명 단계 ①의 '기준으로 삼은 거래'가 이 목록에 있다 (모델과 같은 묶음)."""
    cur, cx = current_of(cid)
    key = _key(area)
    g = _areas(cur, cid).get(key)
    members = g["members"] if g else []
    rows = q(
        """SELECT contract_date, floor, building, price, trade_type, registered_date IS NOT NULL AS registered
                FROM serving.trade WHERE complex_id = %s AND area_m2 = ANY(%s) AND NOT cancelled
                ORDER BY contract_date DESC, floor DESC LIMIT %s""",
        (cid, members, limit),
    )
    cancelled = q("SELECT count(*) AS n FROM serving.trade WHERE complex_id = %s AND area_m2 = ANY(%s) AND cancelled", (cid, members), one=True)["n"]
    for r in rows:
        # 판은 기준일 전에 계약된 중개거래까지 쓴다 (최근 거래 보정 B, 2026-12-19). 기준일부터의 거래는 다음 금요일 판에,
        # 직거래는 쓰지 않는다 → 화면이 "아직 계산에 안 들어간 최근 거래"로 표시 (오래된 직거래는 '직거래' 표시만)
        r["after_base_date"] = r["contract_date"] > cur["base_date"]
        recent = r["contract_date"] > cur["base_date"] - timedelta(days=30)
        r["not_in_model"] = r["contract_date"] >= cur["base_date"] or (recent and r["trade_type"] != "중개거래")
        if cx["kind"] == "officetel":  # 오피스텔 판은 30일 전까지의 거래만, 직거래는 언제든 쓰지 않는다 (apt_core.officetel)
            r["not_in_model"] = recent or r["trade_type"] == "직거래"
    return {**cur, "area_m2": key, "trades": rows, "cancelled_count": cancelled}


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
    record: bool = True  # false = 판정 기록 · 집계를 남기지 않는 조회 (ai-service, ai-design 5장)


@app.post("/api/judgments")
def judge(body: JudgmentIn):
    cur, _ = current_of(body.complex_id)
    g = _areas(cur, body.complex_id).get(_key(body.area))
    exact = g["area_exact"] if g else _area(body.area)
    row = q(
        """SELECT * FROM serving.fair_price WHERE version = %s AND base_date = %s AND complex_id = %s AND area_m2 = %s AND floor = %s""",
        (cur["version"], cur["base_date"], body.complex_id, exact, body.floor),
        one=True,
    )
    if row is None:
        raise HTTPException(404, "이 단지 · 면적 · 층의 예상 거래가가 없습니다")
    r = math.log(body.asking_price / row["fair_price"])
    if row["judgeable"]:
        g = gr.grade([r], [row["log_lo"]], [row["log_hi"]], [row["segment_kind"]])[0]
        judgment = GRADE_CODE[g]
    else:
        judgment = "reference"
    out = {
        **cur,
        "complex_id": body.complex_id,
        "area_m2": _key(body.area),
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
            # index_change = 모델 입력 log(지수 비율) → %. 오피스텔은 지수로 보정하지 않아 없다 (화면은 그 줄을 뺀다)
            "index_change_pct": None if row["index_change"] is None else math.expm1(row["index_change"]) * 100,
            "adjusted_price": row["last_price_adjusted"],
            "model_adjust_pct": (row["fair_price"] / row["last_price_adjusted"] - 1) * 100,
        }
    if not body.record:
        return out
    hour = datetime.now(timezone.utc).replace(minute=0, second=0, microsecond=0)
    with pool.connection() as conn:
        conn.execute(
            """INSERT INTO serving.judgment_events (hour, session_id, complex_id, area_m2, floor, asking_price, fair_price, range_low,
                        range_high, judgment, reference_reason, version, base_date) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)""",
            (
                hour,
                body.session_id,
                body.complex_id,
                exact,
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


# ---- 지도 · 학교 (웹 설계 docs/web-design.md 5-1, 2026-12-06) ----
_map_cache: dict[tuple, tuple[bytes, bytes]] = {}
_map_lock = threading.Lock()


def _median(v: list[float]) -> float:
    return float(np.median(v))


def _breaks(v: list[float]) -> list[float]:
    return [float(x) for x in np.quantile(v, [0.2, 0.4, 0.6, 0.8])]


def _published(cur: dict) -> str:
    """같은 (판, 기준일)을 다시 쓰면 publish가 published_at을 갱신한다 → 지도 캐시 · ETag에 넣어 옛 지도가 남지 않게 (최종 검토 2026-12-06)"""
    return str(q("SELECT published_at FROM serving.model_version WHERE version = %s", (cur["version"],), one=True)["published_at"].timestamp())


def _map_body(kind: str, cur: dict, published: str) -> tuple[bytes, bytes]:
    """(그대로, gzip). 판마다 한 번만 만들고 압축한다 — 요청마다 하면 135ms (부하 시험 2026-12-15). 유형마다 하나씩 담아 둔다"""
    key = (cur["version"], cur["base_date"], published)
    if key in _map_cache:
        return _map_cache[key]
    rows = q(
        """SELECT c.complex_id, c.name, c.gu, c.dong, c.dong_code, c.lat, c.lon, c.households, c.built_year, a.area_exact, a.total, a.judgeable
           FROM serving.area_version a JOIN serving.complex c USING (complex_id)
           WHERE a.version = %s AND a.base_date = %s AND a.is_default ORDER BY c.complex_id""",
        key[:2],
    )
    out, by_gu, by_dong = [], {}, {}
    for r in rows:
        area = float(r["area_exact"])
        value = _per_pyeong(r["total"], area)
        pos = [round(r["lat"], 6), round(r["lon"], 6)]
        out.append([r["complex_id"], r["name"], r["gu"], r["dong"], *pos, r["households"], r["built_year"], area, r["total"], value, r["judgeable"]])
        by_gu.setdefault(r["gu"], []).append(value)  # 비교하기 어려운 단지도 넣는다 (예상 거래가는 있다, 설계 5-1)
        if r["dong_code"]:
            by_dong.setdefault((r["dong_code"], r["gu"], r["dong"]), []).append(value)
    flow = {
        f["gu"]: f["sale_4w_pct"]
        for f in q(
            """SELECT DISTINCT ON (gu) gu, sale_4w_pct FROM serving.region_flow_weekly WHERE published <= %s ORDER BY gu, week DESC""",
            (cur["base_date"],),
        )
    }
    gu = [{"gu": g, "value": _median(v), "n": len(v), "sale_4w_pct": flow.get(g)} for g, v in sorted(by_gu.items())]
    dong = [{"code": c, "gu": g, "dong": d, "value": _median(v), "n": len(v)} for (c, g, d), v in sorted(by_dong.items())]
    body = {
        **cur,
        "kind": kind,
        "breaks": {"gu": _breaks([x["value"] for x in gu]), "dong": _breaks([x["value"] for x in dong]), "complex": _breaks([o[10] for o in out])},
        "gu": gu,
        "dong": dong,
        "complexes": out,
    }
    for old in [k for k in _map_cache if k[0] == cur["version"]]:
        del _map_cache[old]  # 같은 판의 옛 값만 지운다 (판 이름에 유형이 들어 있다)
    raw = json.dumps(jsonable_encoder(body), ensure_ascii=False, allow_nan=False, separators=(",", ":")).encode()
    _map_cache[key] = raw, gzip.compress(raw)
    return _map_cache[key]


@app.get("/api/map")
def map_data(kind: str = "apartment", if_none_match: str | None = Header(None), accept_encoding: str = Header("")):
    cur = current(kind)
    published = _published(cur)
    tag = f'"{kind}-{cur["version"]}-{cur["base_date"]}-{published}"'
    if if_none_match == tag:
        return Response(status_code=304, headers={"ETag": tag})
    with _map_lock:  # 막 뜬 직후 함께 온 요청이 저마다 만들지 않게
        raw, zipped = _map_body(kind, cur, published)
    headers = {"ETag": tag}
    if "gzip" in accept_encoding.lower():
        raw, headers = zipped, headers | {"Content-Encoding": "gzip", "Vary": "Accept-Encoding"}
    return Response(raw, media_type="application/json", headers=headers)


@app.get("/api/schools/{name}/complexes")
def school_complexes(name: str):
    """이 학교가 배정 학교인 단지 (학구도, 공동통학구역이면 두 학교 모두에). 단지 값은 /api/map에서 찾는다."""
    cur = current()
    school = q("SELECT name, lat, lon FROM serving.school WHERE name = %s", (name,), one=True)
    if school is None:
        raise HTTPException(404, "학교를 찾을 수 없습니다")
    rows = q(
        """SELECT c.complex_id, c.school_zone_date FROM serving.complex c
           WHERE %(n)s = ANY(string_to_array(c.assigned_school, ' · '))
             AND EXISTS (SELECT 1 FROM serving.area_version a WHERE a.version = %(v)s AND a.base_date = %(d)s AND a.complex_id = c.complex_id)
           ORDER BY c.complex_id""",
        {"n": name, "v": cur["version"], "d": cur["base_date"]},
    )
    zone = max((r["school_zone_date"] for r in rows if r["school_zone_date"]), default=None)
    return {**cur, "school": school, "zone_date": zone, "complex_ids": [r["complex_id"] for r in rows]}
