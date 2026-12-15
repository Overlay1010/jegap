import json
from types import SimpleNamespace

import pytest
from eval_runner_import import run_eval


def _ev(question="why_price"):
    return {"question": question, "facts": {"fair_price": 284939, "fair_price_text": "28억 4,939만", "last_floor": 29}}


ITEMS = [{"id": f"i{i}", "question": q, "evidence": _ev(q)} for i, q in enumerate(["why_price", "newlywed", "why_price"])]
GOOD = "예상 거래가는 28억 4,939만입니다. 마지막 거래는 29층이었습니다."
U = {"input_tokens": 2000, "output_tokens": 300, "cache_read_input_tokens": 1000, "cache_creation_input_tokens": 0}


class EvalFake:
    """답 요청이면 answer, 채점 요청(system에 채점 지시)이면 verdict를 돌려준다."""

    def __init__(self, answer=GOOD, verdict=None, judge_text=None):
        self.answer, self.calls = answer, []
        v = verdict or {"answered": "예", "natural": "예", "cause_claimed": "아니요", "reason": "좋음"}
        self.judge_text = judge_text if judge_text is not None else json.dumps(v, ensure_ascii=False)
        self.messages = SimpleNamespace(create=self._create)

    def _create(self, **kw):
        self.calls.append(kw)
        judge = "채점" in kw["system"][0]["text"]
        text = self.judge_text if judge else self.answer
        return SimpleNamespace(content=[SimpleNamespace(type="text", text=text)], stop_reason="end_turn", usage=SimpleNamespace(**U))


def test_all_pass_exit_0():
    s = run_eval.run(EvalFake(), ITEMS, repeat=3)
    assert run_eval.passed(s) and s["runs"] == 3 and s["answers"] == 9
    assert s["number_accuracy"] == 1.0 and s["banned"] == 0 and s["cause_claimed"] == 0
    assert s["answered_rate"] == 1.0 and s["natural_rate"] == 1.0
    one = 2000 * 0.10 / 1e6 + 300 * 0.50 / 1e6 + 1000 * 0.01 / 1e6
    assert s["cost_usd"] == pytest.approx(one * 18)  # 답 9 + 채점 9
    assert s["latency_p95_ms"] >= s["latency_p50_ms"] >= 0 and s["cache_read_tokens"] == 9000
    assert len(s["items"]) == 9 and {"id", "run", "text", "unmatched", "banned", "verdict"} <= set(s["items"][0])


def test_one_wrong_number_fails():
    s = run_eval.run(EvalFake(answer=GOOD.replace("29층", "30층")), ITEMS, repeat=1)
    assert not run_eval.passed(s) and s["number_accuracy"] == 0.0 and s["items"][0]["unmatched"] == ["30층"]


def test_banned_and_cause_fail():
    assert not run_eval.passed(run_eval.run(EvalFake(answer=GOOD + " 지금 사세요"), ITEMS, repeat=1))
    v = {"answered": "예", "natural": "예", "cause_claimed": "예", "reason": "원인 단정"}
    s = run_eval.run(EvalFake(verdict=v), ITEMS, repeat=1)
    assert s["cause_claimed"] == 2 and not run_eval.passed(s)  # 원인 단정은 A(why_price) 답만 센다


def test_judge_parse():
    assert run_eval.parse_verdict('설명 {"answered": "예", "natural": "아니요", "cause_claimed": "아니요", "reason": "x"} 끝') == {
        "answered": True,
        "natural": False,
        "cause_claimed": False,
        "reason": "x",
    }
    assert run_eval.parse_verdict("모르겠어요") is None


def test_unparsable_verdict_counts_as_fail():
    s = run_eval.run(EvalFake(judge_text="채점 못 함"), ITEMS, repeat=1)
    assert s["answered_rate"] == 0.0 and not run_eval.passed(s)


def test_cost_stop():
    with pytest.raises(run_eval.CostStop):
        run_eval.run(EvalFake(), ITEMS, repeat=3, max_usd=0.0005)


def test_main_exit_codes(tmp_path, monkeypatch):
    items = tmp_path / "items.jsonl"
    items.write_text("\n".join(json.dumps(i, ensure_ascii=False) for i in ITEMS), encoding="utf-8")
    monkeypatch.setattr(run_eval, "make_client", lambda: EvalFake())
    assert run_eval.main(["--items", str(items), "--n", "3", "--repeat", "1", "--out", str(tmp_path / "o.json")]) == 0
    assert json.loads((tmp_path / "o.json").read_text(encoding="utf-8"))["passed"] is True
    monkeypatch.setattr(run_eval, "make_client", lambda: EvalFake(answer="30층"))
    assert run_eval.main(["--items", str(items), "--n", "3", "--repeat", "1", "--out", str(tmp_path / "o.json")]) == 1


class OneBadFake(EvalFake):
    """n번째 답만 근거에 없는 숫자를 쓴다 (2026-12-14 실측: 90개 중 1개 '가락동의 1 단지로')."""

    def __init__(self, bad_at):
        super().__init__()
        self.bad_at, self.answers = bad_at, 0

    def _create(self, **kw):
        if "채점" not in kw["system"][0]["text"]:
            self.answers += 1
            self.answer = GOOD + (" 1 단지" if self.answers == self.bad_at else "")
        return super()._create(**kw)


def test_rare_number_slip_passes_within_discard_limit():
    # 기준 변경 (사용자 결정 2026-12-14): 화면에 나가는 숫자는 검사가 100% 보장, 검사에 걸려 버려지는 답은 회차마다 5% 이하
    items = ITEMS * 10  # 30문항
    s = run_eval.run(OneBadFake(bad_at=5), items, repeat=1)
    assert s["discard_rate"] == pytest.approx(1 / 30) and s["number_accuracy"] == pytest.approx(29 / 30)
    assert run_eval.passed(s)


def test_discard_over_limit_fails():
    s = run_eval.run(EvalFake(answer=GOOD.replace("29층", "30층")), ITEMS * 10, repeat=1)
    assert s["discard_rate"] == 1.0 and not run_eval.passed(s)
