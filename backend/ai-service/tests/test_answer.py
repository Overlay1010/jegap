import dataclasses
import json
from datetime import date, timedelta

import pytest
from fake_analysis import Fake
from fake_claude import FakeClaude
from fastapi.testclient import TestClient
from jegap_ai import config
from jegap_ai.analysis import Analysis
from jegap_ai.guard import allowed_numbers, unmatched_numbers
from jegap_ai.main import app

HELIO = "11710-8865"
TODAY = date(2026, 12, 14)
BODY = {"complex_id": HELIO, "area": 85, "floor": 18, "question": "newlywed"}
WHY = {**BODY, "question": "why_price"}


@pytest.fixture
def svc(store):
    with TestClient(app) as c:
        app.state.store = store
        app.state.analysis = Analysis("http://analysis", transport=Fake().transport())
        app.state.client = FakeClaude("ok")
        app.state.tracer = None
        app.state.today = lambda: TODAY
        app.state.cfg = dataclasses.replace(app.state.cfg, newlywed_by_ai=True)  # 지금은 꺼 둔 AI 길 — 자유 질문에서 다시 쓴다
        yield c


def _ask(c, body=None, ip="1.1.1.1"):
    # with 없이 만든 TestClient는 lifespan을 다시 돌리지 않아 svc가 끼운 가짜(분석 API · Claude)가 그대로 쓰인다
    r = TestClient(app, client=(ip, 5000)).post("/api/ai/answer", json=body or BODY)
    assert r.status_code == 200, r.text
    return r.json()


def test_answer_ok(svc, store):
    r = _ask(svc)
    assert r["cached"] is False and r["text"].startswith("신혼부부라면") and r["chips"] and r["answer_id"]
    assert (r["version"], r["base_date"]) == ("2026-12", "2026-12-04") and len(r["prompt_version"]) == 12
    assert [c["outcome"] for c in store.calls()] == ["ok"]
    day, month = store.spent(TODAY)
    assert day > 0 and day == month
    assert sum(store.count(TODAY, k) for k in _ip_keys(store)) == 1


def _ip_keys(store):
    with store.pool.connection() as c:
        return [r["key"] for r in c.execute("SELECT key FROM ai.usage_daily WHERE key LIKE 'ip:%%'").fetchall()]


def test_recorded_ok_answer_passes_guard():
    # 녹화한 정상 답은 헬리오시티 근거로 숫자 검사를 통과해야 한다 (녹화본이 맞는지)
    from jegap_ai.evidence import newlywed

    ev = newlywed(Analysis("http://a", transport=Fake().transport()), HELIO, 85, 18)
    text = FakeClaude("ok")._create().content[0].text
    assert unmatched_numbers(text, allowed_numbers(ev.facts)) == []


def test_request_shape(svc):
    _ask(svc)
    kw = app.state.client.calls[0]
    assert "temperature" not in kw and "thinking" not in kw and "top_p" not in kw
    assert kw["output_config"] == {"effort": "low"} and kw["model"] == "claude-haiku-5-5" and kw["max_tokens"] == 4000
    assert kw["system"][0]["cache_control"] == {"type": "ephemeral"}
    content = kw["messages"][0]["content"]
    blob = content.split("<evidence>\n", 1)[1].split("\n</evidence>")[0]
    assert blob == json.dumps(json.loads(blob), ensure_ascii=False, sort_keys=True)


def test_second_request_is_cached(svc, store):
    a, b = _ask(svc), _ask(svc)
    assert len(app.state.client.calls) == 1 and b["cached"] is True and b["answer_id"] == a["answer_id"] and b["text"] == a["text"]
    assert [c["outcome"] for c in store.calls()] == ["ok", "cached"]
    assert store.spent(TODAY)[0] == pytest.approx(store.spent(TODAY)[1])
    assert store.count(TODAY, "cost") == 1


def test_why_price_is_server_text(svc, store):
    """가격 설명은 서버 문장 — AI를 부르지 않고 비용 상한에도 막히지 않는다 (2026-12-15: AI가 계산 순서 · 가격대 안팎을 틀림)."""
    store.add_cost(TODAY, 0.19)
    a, b = _ask(svc, {**WHY, "asking_price": 300000}), _ask(svc, {**WHY, "asking_price": 301000})
    assert a["text"].startswith("기준으로 삼은 거래는") and "30억은" in a["text"] and "30억 1,000만은" in b["text"]
    assert app.state.client.calls == [] and "answer_id" not in a
    assert [(c["question"], c["outcome"], float(c["cost_usd"])) for c in store.calls()] == [("why_price", "ok", 0.0)] * 2
    with store.pool.connection() as c:
        assert c.execute("SELECT count(*) AS n FROM ai.answer").fetchone()["n"] == 0


@pytest.mark.parametrize("name,outcome", [("number_mismatch", "number_mismatch"), ("banned", "banned")])
def test_check_failure_falls_back(svc, store, name, outcome):
    app.state.client = FakeClaude(name)
    assert _ask(svc) == {"fallback": "check_failed"}
    assert [c["outcome"] for c in store.calls()] == [outcome]
    assert store.spent(TODAY)[0] > 0  # 돈은 썼다
    with store.pool.connection() as c:
        assert c.execute("SELECT count(*) AS n FROM ai.answer").fetchone()["n"] == 0


def test_refusal_falls_back(svc, store):
    app.state.client = FakeClaude("refusal")
    assert _ask(svc) == {"fallback": "error"}
    assert [c["outcome"] for c in store.calls()] == ["refusal"]


def test_sdk_error_falls_back(svc, store):
    app.state.client = FakeClaude(error=TimeoutError("시간 초과"))
    assert _ask(svc) == {"fallback": "error"}
    assert [c["outcome"] for c in store.calls()] == ["error"]


def test_daily_cap_blocks_call(svc, store):
    store.add_cost(TODAY, 0.19)
    assert _ask(svc) == {"fallback": "limit"}
    assert app.state.client.calls == [] and store.calls()[-1]["outcome"] == "limit"


def test_monthly_cap_blocks_call(svc, store):
    store.add_cost(TODAY.replace(day=1), 5.7)
    assert _ask(svc) == {"fallback": "limit"} and app.state.client.calls == []


def test_ip_cap_blocks_call(svc):
    app.state.client = FakeClaude("plain")  # 층마다 근거 숫자가 달라 숫자 없는 녹화 답으로
    app.state.cfg = dataclasses.replace(app.state.cfg, ip_daily=3)  # 실제 값(ai_config.toml)은 실측으로 바뀐다 — 동작만 본다
    for floor in range(1, 4):
        assert "text" in _ask(svc, {**BODY, "floor": floor}, ip="9.9.9.9")
    assert _ask(svc, {**BODY, "floor": 4}, ip="9.9.9.9") == {"fallback": "limit"}
    assert "text" in _ask(svc, {**BODY, "floor": 4}, ip="8.8.8.8")


def test_cap_resets_next_day(svc, store):
    store.add_cost(TODAY, 0.19)
    assert _ask(svc) == {"fallback": "limit"}
    app.state.today = lambda: TODAY + timedelta(days=1)
    assert "text" in _ask(svc)


@pytest.mark.parametrize("fail", ["500", "connect"])
def test_analysis_error_falls_back(svc, store, fail):
    app.state.analysis = Analysis("http://analysis", transport=Fake(fail).transport())
    assert _ask(svc) == {"fallback": "error"} and app.state.client.calls == []


def test_why_price_analysis_error(svc, store):
    app.state.analysis = Analysis("http://analysis", transport=Fake("500").transport())
    assert _ask(svc, WHY) == {"fallback": "error"} and [c["outcome"] for c in store.calls()] == ["error"]


def test_newlywed_is_server_text_by_default(svc, store):
    """AI가 없는 장점을 덧붙여(평가 90개 중 4개) 서버 문장으로 — 사용자 결정 2026-12-16."""
    app.state.cfg = config.load()
    store.add_cost(TODAY, 0.19)  # AI 비용 상한에도 막히지 않는다
    r = _ask(svc)
    assert r["text"].startswith("신혼부부라면 이런 점이 맞습니다.") and [c["target"] for c in r["chips"]] == ["school", "fair"]
    assert (r["version"], r["base_date"], r["cached"]) == ("2026-12", "2026-12-04", False) and "answer_id" not in r
    assert app.state.client.calls == []
    assert [(c["question"], c["model"], c["outcome"], float(c["cost_usd"])) for c in store.calls()] == [("newlywed", "server", "ok", 0.0)]


def test_bad_question_422(svc):
    assert svc.post("/api/ai/answer", json={**BODY, "question": "weather"}).status_code == 422


def test_no_real_client_in_tests():
    # 다시 떠도 진짜 Claude 클라이언트가 생기지 않는다 (conftest가 키를 비움)
    with TestClient(app):
        assert app.state.client is None


def test_site_address_is_removed(svc, store):
    """링크는 화면이 답 아래에 따로 보여 준다 — 글 속 괄호 주소만 지우고, 지운 글을 저장한다."""
    reply = app.state.client._create()
    ok = reply.content[0].text
    reply.content[0].text = ok + " 주택도시기금(https://nhuf.molit.go.kr/)과 청약홈 (www.applyhome.co.kr)에서 전자타운한신(A)를 확인해 주세요."
    app.state.client.messages.create = lambda **kw: reply
    want = ok + " 주택도시기금과 청약홈에서 전자타운한신(A)를 확인해 주세요."
    assert _ask(svc)["text"] == want
    again = _ask(svc)
    assert again["cached"] is True and again["text"] == want


@pytest.mark.parametrize("by_ai", [False, True])
@pytest.mark.parametrize("question", ["why_price", "newlywed"])
def test_server_sentences_work_in_every_area(svc, question, by_ai):
    app.state.cfg = dataclasses.replace(app.state.cfg, newlywed_by_ai=by_ai)
    app.state.analysis = Analysis("http://analysis", transport=Fake(complex_={"area": "gyeonggi", "gu": "과천시", "tags": ""}).transport())
    r = _ask(svc, {**BODY, "question": question})
    assert len(r["text"]) > 50 and app.state.client.calls == []  # AI 글을 켜도 평가하지 않은 지역은 서버 문장


@pytest.mark.parametrize("question", ["why_price", "newlywed"])
def test_officetel_has_no_answer(svc, question):
    app.state.analysis = Analysis("http://analysis", transport=Fake(complex_={"kind": "officetel"}).transport())
    assert _ask(svc, {**BODY, "question": question}) == {"fallback": "error"} and app.state.client.calls == []


@pytest.mark.parametrize(
    "built, stage, said, unsaid",
    [
        (2022, "", "2022년에 지은 신축 단지", "맞는 점으로 꼽을 것이 없습니다"),
        (2017, "", "2017년에 지은 준신축 단지", "재건축"),
        (1996, "조합설립", "재건축이 추진 중", "신축 단지"),
        (1996, "", "1996년에 지어 재건축 연한이 된", "재건축이 추진 중"),
        (1997, "", "신혼부부라면", "재건축"),
    ],
)
def test_newlywed_reads_year_and_stage_without_tags(svc, built, stage, said, unsaid):
    """경기 · 인천은 규칙 태그가 비어 있다: 새 아파트에 '맞는 점이 없다'고 하거나 재건축을 빠뜨리지 않는다."""
    cx = {"area": "gyeonggi", "gu": "과천시", "tags": "", "built_year": built, "rebuild_stage": stage, "station_exit_m": 100.0}
    app.state.analysis = Analysis("http://analysis", transport=Fake(complex_=cx).transport())
    text = _ask(svc, {**BODY, "question": "newlywed"})["text"]
    assert said in text and unsaid not in text


@pytest.mark.parametrize("stage", ["이주", "착공"])
def test_newlywed_says_a_house_being_rebuilt_may_be_empty(svc, stage):
    """이미 비웠거나 헐고 있는 단지에 '집 안 상태를 확인하라'고 하지 않는다 (서울도 같다)."""
    app.state.cfg = dataclasses.replace(app.state.cfg, newlywed_by_ai=False)
    for cx in ({"area": "gyeonggi", "tags": ""}, {"tags": "재건축 연한 도달 · 재건축 추진 중"}):
        app.state.analysis = Analysis("http://analysis", transport=Fake(complex_=cx | {"built_year": 1985, "rebuild_stage": stage}).transport())
        text = _ask(svc, {**BODY, "question": "newlywed"})["text"]
        assert f"재건축 {stage} 단계" in text and "지금 들어가 살 수 있는지" in text and "집 안 상태" not in text


def test_newlywed_knows_the_school_without_distance(svc):
    app.state.cfg = dataclasses.replace(app.state.cfg, newlywed_by_ai=False)
    app.state.analysis = Analysis("http://analysis", transport=Fake(complex_={"assigned_school": "가나초등학교", "assigned_school_m": None}).transport())
    text = _ask(svc, {**BODY, "question": "newlywed"})["text"]
    assert "배정되는 가나초등학교까지 거리" in text
