import pytest
from fake_analysis import Fake
from jegap_ai.analysis import Analysis, Unavailable
from jegap_ai.evidence import asking_sentence, change_text, newlywed, why_price

HELIO, REF = "11710-8865", "11710-13243"


def _a(fake: Fake) -> Analysis:
    return Analysis("http://analysis", transport=fake.transport())


def test_why_price_text():
    fake = Fake()
    r = why_price(_a(fake), HELIO, 85, 18, None)
    assert r["text"] == (
        "계산에 쓴 마지막 거래는 2026년 10월 31일 29층, 28억 4,000만입니다. 그 뒤 송파구 집값은 1.4% 내려갔습니다. "
        "층과 단지 특성을 반영해 1.8%를 더했습니다. 그래서 예상 거래가는 28억 4,939만입니다. "
        "비슷한 집 10건 중 8건은 25억 8,721만에서 29억 7,179만 사이에 거래됐습니다."
    )
    assert (r["version"], r["base_date"]) == ("2026-12", "2026-12-04") and "answer_id" not in r
    assert [(c["label"], c["value"], c["target"]) for c in r["chips"]] == [
        ("예상 거래가", "28억 4,939만", "fair"),
        ("같은 평형 최근 거래", "5건", "trades"),
        ("구 집값 변화", "-1.4%", "flow"),
        ("비교해 볼 만한 단지", "3곳", "similar"),
    ]
    assert not any(p == "/api/judgments" for _, p, _, _ in fake.seen)


def test_why_price_with_asking():
    fake = Fake()
    plain = why_price(_a(Fake()), HELIO, 85, 18, None)["text"]
    r = why_price(_a(fake), HELIO, 85, 18, 300000)
    judges = [b for _, p, _, b in fake.seen if p == "/api/judgments"]
    assert len(judges) == 1 and judges[0]["record"] is False and judges[0]["asking_price"] == 300000
    assert r["text"] == plain + " 입력하신 매물 가격 30억은 예상 가격대보다 조금 높고, 예상 거래가보다 5.3% 높습니다."


def test_why_price_reference_home():
    r = why_price(_a(Fake()), REF, 18, None, 50000)
    assert r["text"] == "이 집은 비교하기 어려운 집이라 가격의 이유를 설명하기 어려워요. 이 평형은 최근 1년 거래가 없어 예상 거래가가 덜 정확해요."
    assert [c["target"] for c in r["chips"]] == ["fair"]


def test_why_price_without_steps():
    # 그 구 주간 지수가 없으면 계산 단계를 만들 수 없다 (분석 API judge의 explain = None과 같은 조건)
    a = _a(Fake())
    fair = a.fair_price(HELIO, 85)
    fair["floors"] = [f | {"last_price_adjusted": None} for f in fair["floors"]]
    a.fair_price = lambda *_: fair
    r = why_price(a, HELIO, 85, 18, None)
    assert r["text"].startswith("예상 거래가는 28억 4,939만입니다. 계산 과정을 나눠 보여 드릴 자료가 없습니다. 비슷한 집")
    assert "flow" not in [c["target"] for c in r["chips"]]


def test_floor_defaults_to_middle():
    assert newlywed(_a(Fake()), HELIO, 85, None).floor == 18  # 35개 층의 가운데 (floors[35 // 2])


def test_newlywed_facts_and_unknown():
    ev = newlywed(_a(Fake()), HELIO, 85, None)
    f = ev.facts
    assert (f["assigned_school"], f["assigned_school_m"]) == ("서울가락초등학교", 293) and f["station_exit_m"] == 496
    assert "대단지" in f["tags"] and 85 in f["areas"] and f["gu_sale_4w_pct"] == -1.4
    assert f["unknown"] == ["대규모 점포까지 거리", "학원 수", "유치원", "어린이집", "소아과"]
    assert [x["name"] for x in f["links"]] == ["주택도시기금", "청약홈"]
    assert not any(k in str(f) for k in ("직장", "commute", "place"))
    assert ev.question == "newlywed"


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


@pytest.mark.parametrize(
    "judgment,diff,tail",
    [
        ("in_range", 0.04, "예상 가격대 안에 있고, 예상 거래가와 거의 같습니다."),
        ("in_range", -3.21, "예상 가격대 안에 있고, 예상 거래가보다 3.2% 낮습니다."),
        ("high", 20.0, "예상 가격대보다 높고, 예상 거래가보다 20.0% 높습니다."),
        ("slightly_low", -9.0, "예상 가격대보다 조금 낮고, 예상 거래가보다 9.0% 낮습니다."),
        ("low", -25.0, "예상 가격대보다 낮고, 예상 거래가보다 25.0% 낮습니다."),
    ],
)
def test_asking_sentence(judgment, diff, tail):
    assert asking_sentence(89500, judgment, diff) == "입력하신 매물 가격 8억 9,500만은 " + tail


def test_change_text_zero_has_no_number():
    assert change_text("강동구", 0.04, -0.04) == ("그 뒤 강동구 집값은 거의 변하지 않았습니다", "층과 단지 특성으로 더하거나 뺀 것은 거의 없습니다")
    assert change_text("구로구", 0.8, -3.4) == ("그 뒤 구로구 집값은 0.8% 올랐습니다", "층과 단지 특성을 반영해 3.4%를 뺐습니다")
