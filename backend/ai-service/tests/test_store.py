import shutil
from datetime import date
from types import SimpleNamespace

import pytest
from jegap_ai import config, llm
from jegap_ai.store import ip_key


def _usage(inp=0, out=0, read=0, write=0):
    return SimpleNamespace(input_tokens=inp, output_tokens=out, cache_read_input_tokens=read, cache_creation_input_tokens=write)


def test_cost_haiku():
    p = config.load().prices["claude-haiku-5-5"]
    assert config.cost_usd(_usage(inp=1_000, out=500, read=2_000), p) == pytest.approx(0.0001 + 0.00025 + 0.00002)


def test_cost_long_prompt_5x():
    # Haiku 5.5: 프롬프트(캐시 포함) 10만 토큰을 넘으면 요청 전체가 5배 (v4-design 4-2)
    p = config.load().prices["claude-haiku-5-5"]
    assert config.cost_usd(_usage(inp=120_000), p) == pytest.approx(120_000 * 0.50 / 1e6)
    assert config.cost_usd(_usage(inp=99_000, read=2_000), p) == pytest.approx((99_000 * 0.50 + 2_000 * 0.05) / 1e6)
    assert config.cost_usd(_usage(inp=99_000, out=1_000), p) == pytest.approx((99_000 * 0.10 + 1_000 * 0.50) / 1e6)


def test_prompt_version_changes_with_banned_list(tmp_path):
    d = tmp_path / "prompts"
    shutil.copytree(config.PROMPTS, d)
    before = config.prompt_version("why_price", d)
    assert before == config.prompt_version("why_price", d) and len(before) == 12
    (d / "banned.txt").write_text((d / "banned.txt").read_text(encoding="utf-8") + "추가말\n", encoding="utf-8")
    assert config.prompt_version("why_price", d) != before
    assert config.prompt_version("why_price") != config.prompt_version("newlywed")


def test_config_values():
    c = config.load()
    assert (c.model, c.effort, c.max_tokens, c.timeout_s, c.max_retries) == ("claude-haiku-5-5", "low", 4000, 30, 2)
    assert (c.daily_usd, c.monthly_usd, c.ip_daily, c.odsay_daily) == (0.19, 5.7, 63, 900)  # IP 63 = 실측 하루 약 500번 ÷ 8 (2026-12-14)


def test_spent_day_and_month(store):
    store.add_cost(date(2026, 12, 1), 0.10)
    store.add_cost(date(2026, 12, 14), 0.05)
    store.add_cost(date(2026, 11, 30), 9.0)
    assert store.spent(date(2026, 12, 14)) == pytest.approx((0.05, 0.15))


def test_count_and_bump(store):
    d = date(2026, 12, 14)
    assert store.count(d, "odsay") == 0
    store.bump(d, "odsay")
    store.bump(d, "odsay")
    assert store.count(d, "odsay") == 2


def test_drop_old_ip(store):
    old, today = date(2026, 12, 13), date(2026, 12, 14)
    for k in ("ip:aaa", "cost", "odsay"):
        store.bump(old, k)
    store.bump(today, "ip:bbb")
    store.drop_old_ip(today)
    assert (store.count(old, "ip:aaa"), store.count(old, "cost"), store.count(old, "odsay"), store.count(today, "ip:bbb")) == (0, 1, 1, 1)


def test_ip_key_daily_salted():
    a = ip_key("1.2.3.4", date(2026, 12, 14), "s")
    assert a.startswith("ip:") and len(a) == 3 + 16 and "1.2.3.4" not in a
    assert a != ip_key("1.2.3.4", date(2026, 12, 15), "s") != ip_key("1.2.3.4", date(2026, 12, 14), "t")


def test_answer_roundtrip_and_unique_key(store):
    aid = store.put_answer("k1", "why_price", "글", [{"label": "예상 거래가", "value": "28억", "target": "fair"}], "abc", "m", None)
    got = store.get_answer("k1")
    assert got["answer_id"] == aid and got["text"] == "글" and got["chips"][0]["target"] == "fair"
    assert store.get_answer("없음") is None
    assert store.put_answer("k1", "why_price", "다른 글", [], "abc", "m", None) == aid  # 같은 키는 먼저 것 유지
    assert store.get_answer("k1")["text"] == "글"


def test_log_call(store):
    store.log_call("why_price", "abc", "m", "ok", 0.001, 1200, _usage(10, 20, 30, 40))
    store.log_call("why_price", "abc", "m", "limit")
    rows = store.calls()
    assert [r["outcome"] for r in rows] == ["ok", "limit"]
    assert (rows[0]["input_tokens"], rows[0]["output_tokens"], rows[0]["cache_read_tokens"], rows[0]["cache_write_tokens"]) == (10, 20, 30, 40)


def test_prompt_version_changes_with_asking_part(tmp_path):
    for name in ("system.md", "why_price.md", "why_price_asking.md", "banned.txt"):
        (tmp_path / name).write_text("가", encoding="utf-8")
    before = config.prompt_version("why_price", tmp_path)
    (tmp_path / "why_price_asking.md").write_text("나", encoding="utf-8")
    assert config.prompt_version("why_price", tmp_path) != before


def test_asking_part_only_when_price_given():
    """가격을 안 넣은 질문에 가격 비교 지시를 함께 보내면 "자료가 없다"고 덧붙인다 (2026-12-15 평가: 27개 중 21개)."""
    cfg = config.load()
    without = llm.request(cfg, "why_price", {"fair_price": 1})["messages"][0]["content"]
    given = llm.request(cfg, "why_price", {"fair_price": 1, "asking": {"asking_price": 1}})["messages"][0]["content"]
    assert "매물 가격" not in without and "호가" not in without
    assert "매물 가격" in given
