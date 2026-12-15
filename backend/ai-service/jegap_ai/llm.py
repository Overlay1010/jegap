"""Claude 호출 한 번 (ai-design 6장: 버튼 답 = 호출 1번, 도구 없음). 샘플링 변수 · thinking은 보내지 않는다 (v4-design 7-4)."""

from __future__ import annotations

import json
import time
from dataclasses import dataclass

from .config import Config, prompt_text


@dataclass
class Reply:
    text: str
    stop_reason: str
    usage: object
    latency_ms: int


def request(cfg: Config, question: str, facts: dict) -> dict:
    """요청 인자. 앞(시스템 프롬프트)은 고정해 캐시, 바뀌는 근거 · 질문은 뒤 (v4-design 4-2)."""
    evidence = json.dumps(facts, ensure_ascii=False, sort_keys=True)
    ask = prompt_text(f"{question}.md")
    if "asking" in facts:  # 가격을 넣었을 때만 — 늘 보내면 안 넣은 사람에게도 "비교 자료가 없다"고 쓴다 (2026-12-15 평가)
        ask += "\n" + prompt_text(f"{question}_asking.md")
    return {
        "model": cfg.model,
        "max_tokens": cfg.max_tokens,
        "system": [{"type": "text", "text": prompt_text("system.md"), "cache_control": {"type": "ephemeral"}}],
        "messages": [{"role": "user", "content": ask + "\n\n<evidence>\n" + evidence + "\n</evidence>"}],
        "output_config": {"effort": cfg.effort},
    }


def generate(client, cfg: Config, question: str, facts: dict) -> Reply:
    t = time.perf_counter()
    r = client.messages.create(**request(cfg, question, facts))
    text = "".join(b.text for b in r.content if getattr(b, "type", None) == "text")
    return Reply(text, r.stop_reason, r.usage, int((time.perf_counter() - t) * 1000))
