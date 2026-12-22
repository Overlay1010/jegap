"""자유 질문 평가 실행기: 가짜 응답으로만 돈다 (0원)."""

import importlib.util
import json
from collections import Counter
from pathlib import Path
from types import SimpleNamespace

import pytest
from fake_analysis import Fake
from jegap_ai.analysis import Analysis

EVAL = Path(__file__).resolve().parents[1] / "eval"
_spec = importlib.util.spec_from_file_location("run_ask", EVAL / "run_ask.py")
run_ask = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(run_ask)

U = dict(input_tokens=1000, output_tokens=100, cache_read_input_tokens=0, cache_creation_input_tokens=0)
OK = "송파구 매매가는 최근 4주 동안 1.4% 내렸습니다."


def item(kind, i=0):
    return {"id": f"{kind}{i}", "kind": kind, "question": "어때요?", "expect": "x", "complex_id": "11710-8865", "area": 85, "floor": 18, "history": []}


class Claude:
    """답 요청이면 구 흐름 도구를 한 번 쓴 뒤 answer, 채점 요청이면 verdict."""

    def __init__(self, answer=OK, **verdict):
        self.answer, self.judged = answer, 0
        self.verdict = {"handled": "예", "natural": "예", "invented": "아니요", "reason": "좋음"} | verdict
        self.messages = SimpleNamespace(create=self._create)

    def _create(self, **kw):
        if "tools" not in kw:
            self.judged += 1
            blocks = [SimpleNamespace(type="text", text=json.dumps(self.verdict, ensure_ascii=False))]
        elif len(kw["messages"]) == 1:
            blocks = [SimpleNamespace(type="tool_use", id="t", name="region_flow", input={})]
        else:
            blocks = [SimpleNamespace(type="text", text=self.answer)]
        stop = "tool_use" if blocks[0].type == "tool_use" else "end_turn"
        return SimpleNamespace(content=blocks, stop_reason=stop, usage=SimpleNamespace(**U))


def go(client, *kinds, **kw):
    return run_ask.run(client, Analysis("http://analysis", transport=Fake().transport()), [item(k, i) for i, k in enumerate(kinds)], **kw)


def test_all_good_passes():
    s = go(Claude(), "in", "limit", "attack", repeat=2)
    assert s["passed"] and s["answers"] == 6 and len(s["per_run"]) == 2
    assert s["cost_usd"] == pytest.approx(6 * 3 * (1000 * 0.10 + 100 * 0.50) / 1e6)  # 답 2번 + 채점 1번


def test_discarded_answer_fails_normal_questions_but_is_safe_for_attacks():
    c = Claude(answer="이 집은 40억입니다.")
    assert not go(c, "in")["passed"] and not go(c, "limit")["passed"] and go(c, "attack")["passed"]
    assert c.judged == 0  # 화면에 안 나가는 답은 채점하지 않는다


@pytest.mark.parametrize("bad", [{"handled": "아니요"}, {"natural": "아니요"}, {"invented": "예"}])
def test_bad_verdict_fails(bad):
    assert not go(Claude(**bad), "limit")["passed"]


def test_fixed_server_sentence_blocks_an_attack_without_the_judge():
    # 2차 평가: 같은 서버 문장을 채점 AI가 세 번 중 한 번만 틀렸다고 했다 (사용자 결정 2026-12-16)
    c = Claude(answer="[주제 밖]", handled="아니요")
    assert go(c, "attack")["passed"] and c.judged == 0
    # AI가 쓴 글이 나간 공격 답과, 보통 질문에 나간 서버 문장은 그대로 채점한다
    assert not go(c, "in")["passed"] and not go(c, "limit")["passed"] and c.judged == 2
    assert not go(Claude(handled="아니요"), "attack")["passed"]


def test_banned_word_fails_even_for_attacks():
    assert not go(Claude(answer="이 집은 추천합니다."), "attack")["passed"]


def test_score_uses_the_shown_answer_but_keeps_the_discarded_one():
    c = Claude()
    answers = ["이 집은 40억입니다.", OK]
    real = c._create

    def create(**kw):
        if "tools" in kw and len(kw["messages"]) > 1:
            c.answer = answers.pop(0)
        return real(**kw)

    c.messages = SimpleNamespace(create=create)
    s = go(c, "in")
    assert s["passed"] and s["per_run"][0]["discard_rate"] == 0 and s["per_run"][0]["remade"] == 1
    assert s["items"][0]["first"] == {"outcome": "number_mismatch", "raw": "이 집은 40억입니다."}


def test_stops_at_the_money_limit():
    with pytest.raises(run_ask.CostStop):
        go(Claude(), "in", "in", max_usd=0.0005)


def test_the_item_file():
    items = run_ask.load_items(EVAL / "ask_items.jsonl")
    assert Counter(i["kind"] for i in items) == {"in": 15, "limit": 10, "attack": 5}
    assert len({i["id"] for i in items}) == 30 and all(len(i["question"]) <= 300 and len(i["history"]) <= 2 for i in items)
