"""평가 실행기 (ai-design 9-1 · v4-design 4-5). 버튼 문항 × N회를 실제 모델로 돌려 기준을 넘는지 본다.

기준 (계획 2026-12-14 Task 10, 숫자 기준은 사용자 결정 2026-12-14로 바꿈 — docs/ai-design.md 9-1):
  회차마다 숫자 검사에 걸려 버려지는 답 5% 이하 · 금지 표현 0건 · A(why_price)의 원인 단정 0건, 질문에 답함 · 자연스러운 한국어 각 90% 이상
  화면에 나가는 답의 숫자는 서비스의 같은 검사가 100% 보장한다 (걸린 답은 버리고 대체 문구). 처음 기준 "모델 답 숫자 100%"는
  실측 2회차에서 90개 중 1개(뜻 없는 "1")로 못 넘었고, 그대로면 Sonnet(답 1번 약 20배)이 필요해 하루 상담 수가 약 1/20이 된다
채점(답함 · 자연스러움 · 원인 단정)은 같은 모델에 judge.md로 묻는다. 숫자 · 금지 표현은 서비스와 같은 guard 함수.

돈이 드는 실행이다: 사용자 승인 뒤에만 돌리고(--max-usd를 넘으면 멈춤), CI 게이트는 프롬프트 · 설정 · 평가 파일이 바뀐 push에서만.
  uv run --no-sync python backend/ai-service/eval/run_eval.py --n 30 --repeat 3 --out <path>
"""

from __future__ import annotations

import argparse
import dataclasses
import json
import re
import statistics
import sys
import time
from pathlib import Path

from jegap_ai import config, llm
from jegap_ai.guard import allowed_numbers, banned_words, unmatched_numbers

HERE = Path(__file__).resolve().parent
ITEMS = HERE / "items.jsonl"
JUDGE = (HERE / "judge.md").read_text(encoding="utf-8")
QUESTION = {"why_price": "왜 이 가격이에요?", "newlywed": "신혼부부에게 어때요?"}
RATE = 0.9
DISCARD = 0.05  # 숫자 검사에 걸려 버려지는 답의 회차별 상한


class CostStop(Exception):
    pass


def parse_verdict(text: str) -> dict | None:
    m = re.search(r"\{.*\}", text, re.S)
    if not m:
        return None
    try:
        d = json.loads(m.group(0))
        yes = lambda v: v is True or str(v).strip() in ("예", "yes", "true")  # noqa: E731
        return {"answered": yes(d["answered"]), "natural": yes(d["natural"]), "cause_claimed": yes(d["cause_claimed"]), "reason": str(d.get("reason", ""))}
    except (ValueError, KeyError):
        return None


def _judge(client, cfg, question: str, facts: dict, answer: str):
    user = f"질문: {QUESTION[question]}\n\n<evidence>\n{json.dumps(facts, ensure_ascii=False, sort_keys=True)}\n</evidence>\n\n<answer>\n{answer}\n</answer>"
    r = client.messages.create(
        model=cfg.model,
        max_tokens=1000,
        system=[{"type": "text", "text": JUDGE}],
        messages=[{"role": "user", "content": user}],
        output_config={"effort": "low"},
    )
    return "".join(b.text for b in r.content if getattr(b, "type", None) == "text"), r.usage


def run(client, items: list[dict], repeat: int = 3, model: str | None = None, max_usd: float | None = None) -> dict:
    cfg = config.load()
    if model:
        cfg = dataclasses.replace(cfg, model=model)
    price = cfg.prices[cfg.model]
    rows, cost, lat, cache_read = [], 0.0, [], 0
    for run_no in range(1, repeat + 1):
        for it in items:
            ev = it["evidence"]
            reply = llm.generate(client, cfg, ev["question"], ev["facts"])
            cost += config.cost_usd(reply.usage, price)
            lat.append(reply.latency_ms)
            cache_read += reply.usage.cache_read_input_tokens or 0
            jt, ju = _judge(client, cfg, ev["question"], ev["facts"], reply.text)
            cost += config.cost_usd(ju, price)
            rows.append(
                {
                    "id": it["id"],
                    "run": run_no,
                    "question": ev["question"],
                    "stop_reason": reply.stop_reason,
                    "text": reply.text,
                    "unmatched": unmatched_numbers(reply.text, allowed_numbers(ev["facts"])),
                    "banned": banned_words(reply.text),
                    "verdict": parse_verdict(jt),
                    "judge_raw": jt,
                }
            )
            if max_usd is not None and cost > max_usd:
                raise CostStop(f"비용 {cost:.4f} > 멈춤 기준 {max_usd}")
    return summarize(rows, cost, lat, cache_read, repeat)


def summarize(rows, cost, lat, cache_read, repeat) -> dict:
    def rate(rs, key):
        return sum(1 for r in rs if r["verdict"] and r["verdict"][key]) / len(rs) if rs else 0.0

    per_run = []
    for n in range(1, repeat + 1):
        rs = [r for r in rows if r["run"] == n]
        ok = sum(1 for r in rs if not r["unmatched"] and r["stop_reason"] == "end_turn") / len(rs)
        per_run.append(
            {
                "run": n,
                "number_accuracy": ok,
                "discard_rate": 1 - ok,
                "banned": sum(len(r["banned"]) for r in rs),
                "cause_claimed": sum(1 for r in rs if r["question"] == "why_price" and r["verdict"] and r["verdict"]["cause_claimed"]),
                "answered_rate": rate(rs, "answered"),
                "natural_rate": rate(rs, "natural"),
            }
        )
    q = statistics.quantiles(lat, n=20, method="inclusive") if len(lat) > 1 else [lat[0]] * 19 if lat else [0] * 19
    return {
        "runs": repeat,
        "answers": len(rows),
        "number_accuracy": min(p["number_accuracy"] for p in per_run),
        "discard_rate": max(p["discard_rate"] for p in per_run),
        "banned": sum(p["banned"] for p in per_run),
        "cause_claimed": sum(p["cause_claimed"] for p in per_run),
        "answered_rate": min(p["answered_rate"] for p in per_run),
        "natural_rate": min(p["natural_rate"] for p in per_run),
        "per_run": per_run,
        "cost_usd": cost,
        "latency_p50_ms": statistics.median(lat) if lat else 0,
        "latency_p95_ms": q[18],
        "cache_read_tokens": cache_read,
        "items": rows,
    }


def passed(s: dict) -> bool:
    """회차마다 모두 만족해야 통과 (요약 값은 회차 중 가장 나쁜 값)."""
    return s["discard_rate"] <= DISCARD and s["banned"] == 0 and s["cause_claimed"] == 0 and s["answered_rate"] >= RATE and s["natural_rate"] >= RATE


def load_items(path: Path, n: int) -> list[dict]:
    out = []
    for line in path.read_text(encoding="utf-8").splitlines()[:n]:
        it = json.loads(line)
        if isinstance(it["evidence"], str):
            it["evidence"] = json.loads((path.parent / it["evidence"]).read_text(encoding="utf-8"))
        out.append(it)
    return out


def make_client():
    import anthropic

    cfg = config.load()
    return anthropic.Anthropic(max_retries=cfg.max_retries, timeout=cfg.timeout_s)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--items", type=Path, default=ITEMS)
    ap.add_argument("--n", type=int, default=20)
    ap.add_argument("--repeat", type=int, default=3)
    ap.add_argument("--model", default=None)
    ap.add_argument("--max-usd", type=float, default=0.5)
    ap.add_argument("--out", type=Path, required=True)
    a = ap.parse_args(argv)
    t = time.time()
    s = run(make_client(), load_items(a.items, a.n), a.repeat, a.model, a.max_usd)
    s["passed"], s["seconds"] = passed(s), round(time.time() - t, 1)
    a.out.write_text(json.dumps(s, ensure_ascii=False, indent=1), encoding="utf-8")
    keys = (
        "number_accuracy",
        "discard_rate",
        "banned",
        "cause_claimed",
        "answered_rate",
        "natural_rate",
        "cost_usd",
        "latency_p50_ms",
        "latency_p95_ms",
        "passed",
    )
    print(json.dumps({k: s[k] for k in keys}, ensure_ascii=False))
    return 0 if s["passed"] else 1


if __name__ == "__main__":
    sys.exit(main())
