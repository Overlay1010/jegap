"""ai-service (docs/ai-design.md 5장). 버튼 답 · 통근 카드 · 피드백. 숫자는 분석 API에서만 받는다.

배포에서는 인그레스 뒤라 uvicorn --proxy-headers로 실제 클라이언트 IP를 받는다 (배포 단계 몫).
"""

from __future__ import annotations

import os
import time
from contextlib import asynccontextmanager
from datetime import date, datetime, timedelta, timezone
from types import SimpleNamespace
from typing import Literal

from fastapi import FastAPI, HTTPException, Request
from pydantic import BaseModel, Field

from . import alert, ask, commute, config, evidence, llm, tracing
from .analysis import Analysis, Closed, Unavailable
from .guard import SITE, allowed_numbers, banned_words, unmatched_numbers
from .store import Store, ip_key

KST = timezone(timedelta(hours=9))  # 한국은 서머타임이 없다


def seoul_today() -> date:
    return datetime.now(KST).date()


@asynccontextmanager
async def lifespan(app: FastAPI):
    if not os.environ.get("JEGAP_AI_IP_SALT"):
        raise RuntimeError("JEGAP_AI_IP_SALT가 없습니다 (.env 또는 Secret) — IP를 원문으로 셀 수 없어 서비스를 띄우지 않는다")
    app.state.cfg = config.load()
    own = app.state.store = Store()  # 테스트가 바꿔 끼워도 lifespan이 만든 것을 닫는다
    app.state.analysis = Analysis()
    app.state.today = seoul_today
    app.state.tracer = tracing.make()
    app.state.client = None
    app.state.commute = commute.Commute()
    if os.environ.get("ANTHROPIC_API_KEY"):
        import anthropic

        app.state.client = anthropic.Anthropic(max_retries=app.state.cfg.max_retries, timeout=app.state.cfg.timeout_s)
    yield
    own.close()


app = FastAPI(title="JeGap ai-service", lifespan=lifespan)
alert.install(app, "ai")
NO_ANSWER = ("AI 답 대신 안내 문구", "a notice instead of the AI answer")


class AnswerIn(BaseModel):
    complex_id: str = Field(max_length=20)
    area: float = Field(gt=0, lt=400)
    floor: int | None = Field(default=None, ge=1, le=120)
    asking_price: int | None = Field(default=None, gt=0, lt=10_000_000)
    question: Literal["why_price", "newlywed"]


def _trace(st, **kw) -> str | None:
    """추적 실패는 답을 막지 않는다 (ai-design 7장 — 기록은 ai.call에 그대로 남는다)."""
    try:
        return st.tracer.record(**kw) if st.tracer else None
    except Exception:
        return None


@app.post("/api/ai/answer")
def answer(body: AnswerIn, request: Request):
    st = request.app.state
    cfg, store, today = st.cfg, st.store, st.today()
    if body.question == "why_price":  # 서버 문장 — AI · 한도 · 답 저장 없음 (ai-design 4-2)
        try:
            r = evidence.why_price(st.analysis, body.complex_id, body.area, body.floor, body.asking_price)
        except Unavailable:
            r = {"fallback": "error"}
        store.log_call(body.question, "", "server", "error" if "fallback" in r else "ok")
        return r
    pv = config.prompt_version(body.question)
    # ① 근거 묶음
    try:
        ev = evidence.newlywed(st.analysis, body.complex_id, body.area, body.floor)
    except Unavailable:
        store.log_call(body.question, pv, cfg.model, "error")
        return {"fallback": "error"}
    if not cfg.newlywed_by_ai or ev.area not in cfg.areas:
        store.log_call(body.question, "", "server", "ok")
        return {"text": evidence.newlywed_text(ev.facts), "chips": ev.chips, "cached": False, "version": ev.version, "base_date": ev.base_date}
    meta = {"prompt_version": pv, "version": ev.version, "base_date": ev.base_date}
    # ② 저장된 답 (한도 · 비용 없음)
    key = f"{ev.version}|{ev.base_date}|{body.complex_id}|{ev.pyeong}|{ev.floor}|{body.question}|{pv}|{cfg.model}"
    if hit := store.get_answer(key):
        store.log_call(body.question, pv, cfg.model, "cached")
        return {"answer_id": hit["answer_id"], "text": hit["text"], "chips": hit["chips"], "cached": True, **meta}
    # ③ 한도
    store.drop_old_ip(today)
    ipk = ip_key(request.client.host if request.client else "", today, os.environ["JEGAP_AI_IP_SALT"])
    spent_day, spent_month = store.spent(today)
    if spent_day >= cfg.daily_usd or spent_month >= cfg.monthly_usd or store.count(today, ipk) >= cfg.ip_daily or st.client is None:
        store.log_call(body.question, pv, cfg.model, "limit")
        return {"fallback": "limit"}
    # ④ Claude
    try:
        reply = llm.generate(st.client, cfg, body.question, ev.facts)
    except Exception as e:  # SDK 오류 · 시간 초과 — 재시도는 SDK 기본만 (ai-design 6장)
        alert.tell("ai", "POST /api/ai/answer", e, NO_ANSWER)
        store.log_call(body.question, pv, cfg.model, "error")
        return {"fallback": "error"}
    # ⑤ 돈은 썼으므로 검사 전에 더한다
    cost = config.cost_usd(reply.usage, cfg.prices[cfg.model])
    store.add_cost(today, cost)
    store.bump(today, ipk)
    log = dict(cost_usd=cost, latency_ms=reply.latency_ms, usage=reply.usage)
    trace = dict(question=body.question, prompt_version=pv, model=cfg.model, facts=ev.facts, text=reply.text, usage=reply.usage, cost_usd=cost)
    if reply.stop_reason != "end_turn":
        outcome = "refusal" if reply.stop_reason == "refusal" else "error"
        if outcome == "refusal":
            _trace(st, **trace, latency_ms=reply.latency_ms, outcome=outcome)
        store.log_call(body.question, pv, cfg.model, outcome, **log)
        return {"fallback": "error"}
    # ⑥ 검사 (100%)
    outcome = "ok"
    if unmatched_numbers(reply.text, allowed_numbers(ev.facts)):
        outcome = "number_mismatch"
    elif banned_words(reply.text):
        outcome = "banned"
    trace_id = _trace(st, **trace, latency_ms=reply.latency_ms, outcome=outcome)
    store.log_call(body.question, pv, cfg.model, outcome, **log)
    if outcome != "ok":
        return {"fallback": "check_failed"}
    # ⑦ 저장
    text = SITE.sub("", reply.text)
    aid = store.put_answer(key, body.question, text, ev.chips, pv, cfg.model, trace_id)
    return {"answer_id": aid, "text": text, "chips": ev.chips, "cached": False, **meta}


class CommuteIn(BaseModel):
    complex_id: str = Field(max_length=20)
    place: str = Field(min_length=1, max_length=60)


@app.post("/api/ai/commute")
def commute_card(body: CommuteIn, request: Request):
    """AI 없음 · 비용 0. 입력한 장소 · 좌표는 응답을 만든 뒤 버린다 (로그 · DB · 추적 없음, ai-design 8장)."""
    st = request.app.state
    today = st.today()
    try:
        cx = st.analysis.apartment(body.complex_id)["complex"]
        start = (float(cx["lon"]), float(cx["lat"]))
    except (Unavailable, KeyError, TypeError, ValueError):
        return {"fallback": "error"}
    # 한도는 카카오 · ODsay를 부르기 전에 (리뷰 I2): ODsay 하루 900, IP별 하루는 답과 같은 수를 따로 센다 ("ip:c:" — 하루 지나면 지움)
    st.store.drop_old_ip(today)
    ipk = "ip:c:" + ip_key(request.client.host if request.client else "", today, os.environ["JEGAP_AI_IP_SALT"])[3:]
    if st.store.count(today, "odsay") >= st.cfg.odsay_daily or st.store.count(today, ipk) >= st.cfg.ip_daily:
        return {"fallback": "limit"}
    st.store.bump(today, ipk)
    try:
        place = st.commute.find_place(body.place)
    except commute.NotFound:
        return {"fallback": "not_found"}
    except commute.Failed:
        return {"fallback": "error"}
    st.store.bump(today, "odsay")  # 무료 하루 1,000건 — 우리 쪽은 900에서 멈춘다 (ai-design 4-4)
    try:
        r = st.commute.route(*start, place["x"], place["y"])
    except commute.NoRoute as e:
        return {"fallback": "no_route", "message": e.message}
    except commute.Failed:
        return {"fallback": "error"}
    return {"place_name": place["name"], "address": place["address"], **r}


class Turn(BaseModel):
    q: str = Field(max_length=300)
    a: str = Field(max_length=2000)


class AskIn(BaseModel):
    complex_id: str = Field(max_length=20)
    area: float = Field(gt=0, lt=400)
    floor: int | None = Field(default=None, ge=1, le=120)
    session_id: str = Field(min_length=1, max_length=40)
    history: list[Turn] = Field(default=[], max_length=2)
    question: str = Field(min_length=1, max_length=300)


@app.post("/api/ai/ask")
def ask_free(body: AskIn, request: Request):
    """자유 질문 (ai-design 4-5). 질문 · 답 글은 저장 · 추적하지 않는다: 남기는 것은 횟수 · 비용 · 결과뿐."""
    st = request.app.state
    cfg, store, today, salt = st.cfg, st.store, st.today(), os.environ["JEGAP_AI_IP_SALT"]
    pv = ask.prompt_version()
    store.drop_old_ip(today)
    # 둘 다 "ip:"로 시작해 하루 뒤 같이 지워진다
    ses = "ip:s:" + ip_key(body.session_id, today, salt)[3:]
    ipk = "ip:q:" + ip_key(request.client.host if request.client else "", today, salt)[3:]
    left = cfg.ask_session - store.count(today, ses)
    if left <= 0:
        return {"fallback": "session_limit", "left": 0}
    spent_day, spent_month = store.spent(today)
    if spent_day >= cfg.daily_usd or spent_month >= cfg.monthly_usd or store.count(today, ipk) >= cfg.ask_ip_daily or st.client is None:
        store.log_call("ask", pv, cfg.model, "limit")
        return {"fallback": "limit", "left": left}
    used = SimpleNamespace(input_tokens=0, output_tokens=0, cache_read_input_tokens=0, cache_creation_input_tokens=0)
    cost, t = 0.0, time.perf_counter()

    def on_usage(u):
        nonlocal cost
        for k in vars(used):
            setattr(used, k, getattr(used, k) + (getattr(u, k) or 0))
        c = config.cost_usd(u, cfg.prices[cfg.model])
        cost += c
        store.add_cost(today, c)

    text = ""
    try:
        ctx = ask.context(st.analysis, body.complex_id, body.area, body.floor)
        if ctx.region not in cfg.areas:
            raise Closed(ctx.region)
        store.bump(today, ses)
        store.bump(today, ipk)
        left -= 1
        outcome, text, tries = ask.answer(st.client, cfg, st.analysis, ctx, [(h.q, h.a) for h in body.history], body.question, on_usage)
        if len(tries) > 1:  # 버린 첫 답도 결과 이름은 남긴다. 비용은 아래 마지막 줄에 합쳐서
            store.log_call("ask", pv, cfg.model, tries[0][0])
    except Closed:
        outcome = "closed"
    except Exception as e:  # 분석 API · SDK 오류 · 시간 초과. 오류 글에 질문이 섞일 수 있어 로그로 남기지 않는다
        alert.tell("ai", "POST /api/ai/ask", e, NO_ANSWER)
        outcome = "error"
    store.log_call("ask", pv, cfg.model, outcome, cost_usd=cost, latency_ms=int((time.perf_counter() - t) * 1000), usage=used)
    if outcome not in ("ok", "off_topic"):
        return {"fallback": "error" if outcome in ("error", "refusal", "closed") else "check_failed", "left": left}
    return {"text": text, "left": left, "version": ctx.version, "base_date": ctx.base_date}


class FeedbackIn(BaseModel):
    answer_id: int
    vote: Literal[1, -1]


@app.post("/api/ai/feedback")
def feedback(body: FeedbackIn, request: Request):
    st = request.app.state
    found, trace_id = st.store.answer_trace(body.answer_id)
    if not found:
        raise HTTPException(404, "답을 찾을 수 없습니다")
    st.store.put_feedback(body.answer_id, body.vote)
    if trace_id and st.tracer:
        try:
            st.tracer.score(trace_id, body.vote)
        except Exception:
            pass  # 점수 전송 실패는 저장을 막지 않는다
    return {"ok": True}
