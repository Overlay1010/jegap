"""Langfuse 추적 (v4-design 7-6 · ai-design 2장). 넘기는 것 = 근거 JSON · 답 글 · 토큰 · 비용 · 버전 · 결과뿐.
세션 id · IP · 직장 위치는 넘기지 않는다 (ai-design 8장). 추적이 실패해도 답은 나간다(main이 예외를 삼킨다)."""

from __future__ import annotations

import os


def own_span(span) -> bool:
    """우리가 만든 generation만 올린다 — anthropic SDK가 스스로 만든 span까지 올리면 단위 · 비용이 두 번 잡힌다(실측 2026-12-14)."""
    return span.instrumentation_scope is not None and span.instrumentation_scope.name == "langfuse-sdk"


class NoopTracer:
    def record(self, *args, **kw) -> str | None:
        return None

    def score(self, trace_id: str, vote: int) -> None:
        return None


class Tracer:
    def __init__(self):
        from langfuse import Langfuse  # 키가 있을 때만 가져온다 (LANGFUSE_PUBLIC_KEY · SECRET_KEY · BASE_URL 환경 변수)

        self.lf = Langfuse(should_export_span=own_span)

    def record(self, question, prompt_version, model, facts, text, usage, cost_usd, latency_ms, outcome) -> str | None:
        u = {
            "input": usage.input_tokens or 0,
            "output": usage.output_tokens or 0,
            "cache_read_input_tokens": usage.cache_read_input_tokens or 0,
            "cache_creation_input_tokens": usage.cache_creation_input_tokens or 0,
        }
        with self.lf.start_as_current_observation(as_type="generation", name=question, model=model, input=facts) as g:
            g.update(
                output=text,
                usage_details=u,
                cost_details={"total": cost_usd},
                metadata={"prompt_version": prompt_version, "outcome": outcome, "latency_ms": latency_ms},
            )
            return self.lf.get_current_trace_id()

    def score(self, trace_id: str, vote: int) -> None:
        self.lf.create_score(name="user_feedback", value=vote, trace_id=trace_id, data_type="NUMERIC")


def make() -> NoopTracer | Tracer:
    if not os.environ.get("LANGFUSE_PUBLIC_KEY") or os.environ.get("JEGAP_AI_TRACING") == "0":
        return NoopTracer()
    return Tracer()
