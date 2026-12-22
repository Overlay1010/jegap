import dataclasses
import os

import pytest
from fake_analysis import Fake
from fake_claude import FakeClaude
from fastapi.testclient import TestClient
from jegap_ai import tracing
from jegap_ai.analysis import Analysis
from jegap_ai.main import app
from test_answer import BODY, TODAY


class FakeTracer:
    def __init__(self, fail=False):
        self.records, self.scores, self.fail = [], [], fail

    def record(self, *args, **kw):
        if self.fail:
            raise RuntimeError("Langfuse 오류")
        self.records.append((args, kw))
        return "trace-1"

    def score(self, trace_id, vote):
        self.scores.append((trace_id, vote))


@pytest.fixture
def svc(store):
    with TestClient(app) as c:
        app.state.store = store
        app.state.analysis = Analysis("http://analysis", transport=Fake().transport())
        app.state.client = FakeClaude("ok")
        app.state.tracer = FakeTracer()
        app.state.today = lambda: TODAY
        app.state.cfg = dataclasses.replace(app.state.cfg, newlywed_by_ai=True)
        yield c


def test_feedback_saved_and_scored(svc, store):
    aid = svc.post("/api/ai/answer", json=BODY).json()["answer_id"]
    assert svc.post("/api/ai/feedback", json={"answer_id": aid, "vote": -1}).json() == {"ok": True}
    assert app.state.tracer.scores == [("trace-1", -1)]
    with store.pool.connection() as c:
        assert c.execute("SELECT answer_id, vote FROM ai.feedback").fetchall() == [{"answer_id": aid, "vote": -1}]


def test_feedback_unknown_answer_404(svc):
    assert svc.post("/api/ai/feedback", json={"answer_id": 999999, "vote": 1}).status_code == 404
    assert svc.post("/api/ai/feedback", json={"answer_id": 1, "vote": 0}).status_code == 422


def test_trace_has_no_session_or_ip(svc):
    TestClient(app, client=("203.0.113.7", 5000)).post("/api/ai/answer", json=BODY)
    ((args, kw),) = app.state.tracer.records
    blob = repr((args, kw))
    assert "203.0.113.7" not in blob and "session" not in blob and "ip:" not in blob


def test_check_failed_and_refusal_are_traced(svc):
    app.state.client = FakeClaude("banned")
    svc.post("/api/ai/answer", json=BODY)
    app.state.client = FakeClaude("refusal")
    svc.post("/api/ai/answer", json={**BODY, "floor": 17})
    outcomes = [kw.get("outcome", a[-1] if a else None) for a, kw in app.state.tracer.records]
    assert outcomes == ["banned", "refusal"]


def test_tracer_failure_does_not_block_answer(svc, store):
    app.state.tracer = FakeTracer(fail=True)
    r = svc.post("/api/ai/answer", json=BODY).json()
    assert "text" in r and [c["outcome"] for c in store.calls()] == ["ok"]


def test_noop_tracer_without_keys(monkeypatch):
    monkeypatch.setenv("LANGFUSE_PUBLIC_KEY", "")
    assert isinstance(tracing.make(), tracing.NoopTracer)
    monkeypatch.setenv("LANGFUSE_PUBLIC_KEY", "pk-x")
    monkeypatch.setenv("JEGAP_AI_TRACING", "0")
    assert isinstance(tracing.make(), tracing.NoopTracer)
    assert tracing.NoopTracer().record("q", "v", "m", {}, "t", None, 0, 0, "ok") is None
    assert os.environ["LANGFUSE_SECRET_KEY"] == ""  # conftest가 비움 — 테스트에서 진짜 Langfuse로 보내지 않는다


def test_tracer_exports_only_own_spans():
    # 실측 2026-12-14: anthropic SDK가 스스로 만든 span(anthropic.messages.create)도 Langfuse에 올라가 단위 · 비용이 두 번 셈
    from types import SimpleNamespace

    from jegap_ai import tracing

    def span(scope):
        return SimpleNamespace(instrumentation_scope=SimpleNamespace(name=scope))

    assert tracing.own_span(span("langfuse-sdk"))
    assert not tracing.own_span(span("com.anthropic.sdk.python"))
