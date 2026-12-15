import pytest
from fake_analysis import Fake
from jegap_ai.analysis import Analysis, Unavailable
from jegap_ai.evidence import newlywed, why_price

HELIO, REF = "11710-8865", "11710-13243"


def _a(fake: Fake) -> Analysis:
    return Analysis("http://analysis", transport=fake.transport())


def test_why_price_basic():
    fake = Fake()
    ev = why_price(_a(fake), HELIO, 85, 18, None)
    f = ev.facts
    e = f["explain"]
    assert (e["last_price"], e["last_contract_date"], e["last_floor"], e["fair_price"]) == (284000, "2026-10-31", 29, 284939)
    assert e["index_change_pct"] == -1.4 and e["model_adjust_pct"] == 1.8
    # 중간 금액은 AI에 보내지 않는다 — 층 · 단지 특성 반영 뒤 금액으로 잘못 말한다 (2026-12-15 평가: 36개 중 21개)
    assert not [k for k in e if k.startswith("adjusted")]
    assert e["last_price_text"] == "28억 4,000만" and e["fair_price_text"] == "28억 4,939만"
    assert len(f["trades"]) == 5 and f["cancelled_count"] == 30
    assert (f["range"]["low"], f["range"]["high"]) == (258721, 297179) and "10건 중 8건" in f["range"]["meaning"]
    assert [s["name"] for s in f["similar"]] == ["잠실엘스", "송파시그니처롯데캐슬", "트리지움"]
    assert {"value_per_3_3m2", "built_year", "households", "station_exit_m", "assigned_school", "rebuild_stage"} <= set(f["similar"][0])
    assert ev.stage == "none" and ev.question == "why_price" and (ev.version, ev.base_date, ev.floor) == ("2026-12", "2026-12-04", 18)
    assert not any(p == "/api/judgments" for _, p, _, _ in fake.seen)
    assert {c["target"] for c in ev.chips} <= {"fair", "trades", "flow", "similar", "school"} and ev.chips


def test_why_price_with_asking():
    fake = Fake()
    ev = why_price(_a(fake), HELIO, 85, 18, 300000)
    judges = [b for _, p, _, b in fake.seen if p == "/api/judgments"]
    assert len(judges) == 1 and judges[0]["record"] is False and judges[0]["asking_price"] == 300000
    want = {"asking_price": 300000, "asking_price_text": "30억", "judgment": "slightly_high", "diff_pct": 5.3}
    assert ev.stage == "slightly_high" and ev.facts["asking"] == want


def test_why_price_reference_home():
    ev = why_price(_a(Fake()), REF, 18, None, None)
    assert ev.facts["reference_reason"] == "이 평형은 최근 1년 거래가 없어 예상 거래가가 덜 정확해요"
    assert "explain" not in ev.facts and "similar" not in ev.facts and "fair_price" not in str(ev.facts)


def test_floor_defaults_to_middle():
    assert why_price(_a(Fake()), HELIO, 85, None, None).floor == 18  # 35개 층의 가운데 (floors[35 // 2])


def test_newlywed_facts_and_unknown():
    ev = newlywed(_a(Fake()), HELIO, 85, None)
    f = ev.facts
    assert (f["assigned_school"], f["assigned_school_m"]) == ("서울가락초등학교", 293) and f["station_exit_m"] == 496
    assert "대단지" in f["tags"] and 85 in f["areas"] and f["gu_sale_4w_pct"] == -1.4
    assert f["unknown"] == ["대규모 점포까지 거리", "학원 수", "유치원", "어린이집", "소아과"]
    assert [x["name"] for x in f["links"]] == ["주택도시기금", "청약홈"]
    assert not any(k in str(f) for k in ("직장", "commute", "place"))
    assert ev.question == "newlywed" and ev.stage == "none"


def test_all_calls_record_false():
    fake = Fake()
    why_price(_a(fake), HELIO, 85, 18, 300000)
    newlywed(_a(fake), HELIO, 85, None)
    profiles = [q for _, p, q, _ in fake.seen if p.count("/") == 3]
    judges = [b for _, p, _, b in fake.seen if p == "/api/judgments"]
    assert profiles and all(q.get("record") == ["false"] for q in profiles)
    assert judges and all(b["record"] is False for b in judges)


@pytest.mark.parametrize("fail", ["500", "connect"])
def test_unavailable_on_500_and_connect_error(fail):
    with pytest.raises(Unavailable):
        why_price(_a(Fake(fail)), HELIO, 85, 18, None)
