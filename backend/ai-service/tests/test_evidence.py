import pytest
from fake_analysis import Fake
from jegap_ai.analysis import Analysis, Unavailable
from jegap_ai.evidence import asking_sentence, change_text, newlywed, newlywed_text, space_sentence, why_price

HELIO, REF = "11710-8865", "11710-13243"


def _a(fake: Fake) -> Analysis:
    return Analysis("http://analysis", transport=fake.transport())


def test_why_price_text():
    fake = Fake()
    r = why_price(_a(fake), HELIO, 85, 18, None)
    assert r["text"] == (
        "기준으로 삼은 거래는 2026년 10월 31일 29층, 28억 4,000만입니다. 그 뒤 송파구 집값은 1.4% 내려갔습니다. "
        "층과 단지 특성, 최근 거래를 반영해 1.8%를 더했습니다. 그래서 예상 거래가는 28억 4,939만입니다. "
        "비슷한 집 10건 중 8건은 25억 8,721만에서 29억 7,179만 사이에 거래됐습니다. "
        "비교해 볼 만한 잠실엘스(85㎡)는 3.3㎡(평)당 예상 거래가 1억 2,688만, 2008년 준공, 5,678세대이고, "
        "이 단지(85㎡)는 1억 1,084만, 2018년 준공, 9,510세대입니다."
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


def _newlywed(area=85, **complex_):
    """헬리오시티 근거에서 단지 값만 바꿔 본다."""
    a = _a(Fake())
    prof = a.profile(HELIO)
    prof["complex"] |= complex_
    a.profile = lambda *_: prof
    fair = a.fair_price(HELIO, 85) | {"area_m2": area}
    a.fair_price = lambda *_: fair
    return newlywed(a, HELIO, area, None)


def test_newlywed_good_points():
    ev = _newlywed()
    assert ev.question == "newlywed" and ev.facts == {
        "complex": {"name": "헬리오시티", "gu": "송파구", "dong": "가락동"},
        "good": [
            "역 출입구가 496m로 가깝습니다",
            "아이가 생기면 배정되는 서울가락초등학교가 293m로 가깝습니다",
            "2018년에 지은 준신축 단지입니다",
        ],
        "check": [],
        "distance": [],
        "space": "전용 85㎡는 정부 최저주거기준에서 부부와 자녀 2명에게 필요한 최소 면적(43㎡)을 넘습니다",
        "unknown": ["대규모 점포까지 거리", "학원 수", "유치원", "어린이집", "소아과"],
    }
    assert [(c["label"], c["value"], c["target"]) for c in ev.chips] == [("배정 초등학교", "서울가락초등학교", "school"), ("평형", "전용 85㎡", "fair")]


def test_newlywed_check_points():
    f = _newlywed(
        42, station_exit_m=620.4, assigned_school_m=468.0, built_year=1994, households=120, tags="소규모 단지 · 재건축 연한 도달 · 재건축 추진 중"
    ).facts
    assert f["good"] == []
    assert f["check"] == [
        "1994년에 지어 재건축 연한이 된 단지라 집 안 상태를 직접 확인하는 것이 좋습니다",
        "재건축이 추진 중이라 지금 어느 단계인지 확인하는 것이 좋습니다",
        "120세대로, 관리사무소 같은 전문 관리를 의무로 두는 규모(150세대 이상)가 아니라서 관리를 어떻게 하는지 확인하는 것이 좋습니다",
    ]
    # 멀다고 단점으로 말하지 않는다 (사용자 결정 2026-12-16): 거리만
    assert f["distance"] == ["역 출입구까지 620m", "아이가 생기면 배정되는 서울가락초등학교까지 468m"]


@pytest.mark.parametrize("m,near", [(500.0, True), (500.4, False)])
def test_newlywed_station_boundary(m, near):
    f = _newlywed(station_exit_m=m).facts
    assert any("역 출입구" in x for x in f["good"]) is near and any("역 출입구" in x for x in f["distance"]) is not near


@pytest.mark.parametrize(
    "area,tail",
    [
        (18, "부부 두 사람에게 필요한 최소 면적(26㎡)에 못 미칩니다"),
        (26, "부부 두 사람에게 필요한 최소 면적(26㎡)과 비슷합니다"),
        (30, "부부 두 사람에게 필요한 최소 면적(26㎡)은 넘고, 부부와 자녀 1명의 최소 면적(36㎡)에는 못 미칩니다"),
        (36, "부부와 자녀 1명에게 필요한 최소 면적(36㎡)과 비슷합니다"),
        (42, "부부와 자녀 1명에게 필요한 최소 면적(36㎡)은 넘고, 부부와 자녀 2명의 최소 면적(43㎡)에는 못 미칩니다"),
        (43, "부부와 자녀 2명에게 필요한 최소 면적(43㎡)과 비슷합니다"),
        (44, "부부와 자녀 2명에게 필요한 최소 면적(43㎡)을 넘습니다"),
    ],
)
def test_space_sentence(area, tail):
    assert space_sentence(area) == f"전용 {area}㎡는 정부 최저주거기준에서 {tail}"


def test_newlywed_text():
    assert newlywed_text(_newlywed().facts) == (
        "신혼부부라면 이런 점이 맞습니다. 역 출입구가 496m로 가깝습니다. 아이가 생기면 배정되는 서울가락초등학교가 293m로 가깝습니다. "
        "2018년에 지은 준신축 단지입니다.\n\n"
        "전용 85㎡는 정부 최저주거기준에서 부부와 자녀 2명에게 필요한 최소 면적(43㎡)을 넘습니다.\n\n"
        "대규모 점포까지 거리, 학원 수, 유치원, 어린이집, 소아과는 자료가 없습니다."
    )


def test_newlywed_text_without_good_points():
    f = _newlywed(42, station_exit_m=1150.4, assigned_school_m=468.0, households=2174, built_year=1994, tags="대단지 · 재건축 연한 도달").facts
    assert newlywed_text(f) == (
        "지금 있는 자료에서는 신혼부부에게 맞는 점으로 꼽을 것이 없습니다.\n\n"
        "계약 전에 확인해 보세요. 1994년에 지어 재건축 연한이 된 단지라 집 안 상태를 직접 확인하는 것이 좋습니다.\n\n"
        "전용 42㎡는 정부 최저주거기준에서 부부와 자녀 1명에게 필요한 최소 면적(36㎡)은 넘고, 부부와 자녀 2명의 최소 면적(43㎡)에는 못 미칩니다. "
        "거리는 역 출입구까지 1,150m, 아이가 생기면 배정되는 서울가락초등학교까지 468m입니다.\n\n"
        "대규모 점포까지 거리, 학원 수, 유치원, 어린이집, 소아과는 자료가 없습니다."
    )


def test_newlywed_missing_values():
    f = _newlywed(assigned_school=None, assigned_school_m=None, station_exit_m=None, households=None, built_year=None, tags="").facts
    assert (f["good"], f["check"], f["distance"]) == ([], [], []) and f["unknown"][:2] == ["역 출입구까지 거리", "배정 초등학교"]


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
    assert change_text("강동구", 0.04, -0.04) == ("그 뒤 강동구 집값은 거의 변하지 않았습니다", "층과 단지 특성, 최근 거래로 더하거나 뺀 것은 거의 없습니다")
    assert change_text("구로구", 0.8, -3.4) == ("그 뒤 구로구 집값은 0.8% 올랐습니다", "층과 단지 특성, 최근 거래를 반영해 3.4%를 뺐습니다")


def _two(**change):
    """비교 단지 앞 두 곳: 값을 바꿔 건너뛰는지 본다."""
    a = _a(Fake())
    profile, fair = a.profile, a.fair_price
    a.profile = lambda cid: profile(cid) | change.get("profile", {}).get(cid, {})
    a.fair_price = lambda cid, area: fair(cid, area) | change.get("fair", {}).get(cid, {})
    return a


def test_compare_skips_uncertain_complex_and_missing_fields():
    first, me = "11710-6346", HELIO
    a = _two()
    off = [f | {"judgeable": False} for f in a.fair_price(first, 85)["floors"]]
    # 첫 단지가 비교하기 어려운 집이면 다음 단지로
    assert "비교해 볼 만한 송파시그니처롯데캐슬(85㎡)는" in why_price(_two(fair={first: {"floors": off}}), me, 85, 18, None)["text"]
    # 한쪽이라도 세대수가 없으면 두 단지 모두 뺀다
    cx = a.profile(me)["complex"] | {"households": None}
    assert why_price(_two(profile={me: {"complex": cx}}), me, 85, 18, None)["text"].endswith("2008년 준공이고, 이 단지(85㎡)는 1억 1,084만, 2018년 준공입니다.")
    # 비교할 단지가 없으면 문장도 없다
    none = why_price(_two(profile={me: {"similar": {"same_gu": [], "seoul": []}}}), me, 85, 18, None)
    assert none["text"].endswith("사이에 거래됐습니다.")


def test_compare_uses_closest_area():
    a = _two(profile={"11710-6346": {"areas": [33, 85, 120]}})
    asked = []
    fair = a.fair_price
    a.fair_price = lambda cid, area: asked.append((cid, area)) or fair(cid, 85)
    why_price(a, HELIO, 85, 18, None)
    assert ("11710-6346", 85) in asked


def test_compare_failure_does_not_block_answer():
    a = _two()
    profile = a.profile

    def broken(cid):
        if cid != HELIO:
            raise Unavailable("비교 단지 없음")
        return profile(cid)

    a.profile = broken
    assert why_price(a, HELIO, 85, 18, None)["text"].endswith("사이에 거래됐습니다.")


def test_why_price_names_the_floor_when_none_was_chosen():
    # 화면의 예상 거래가는 층별 가운데 값이라, 말없이 한 층 값을 쓰면 화면과 다른 숫자로 보인다 (2026-12-16)
    a = Analysis("http://a", transport=Fake().transport())
    floors = a.fair_price(HELIO, 85)["floors"]
    mid = floors[len(floors) // 2]["floor"]
    assert why_price(a, HELIO, 85, None, None)["text"].startswith(f"층을 고르지 않으셔서 {mid}층을 기준으로 말씀드릴게요. ")
    assert "고르지 않으셔서" not in why_price(a, HELIO, 85, 18, None)["text"]


def test_index_region_is_named_in_the_explanation():
    a = _a(Fake(complex_={"gu": "양평군", "area": "gyeonggi", "index_region": "경기"}))
    r = why_price(a, HELIO, 85, 18, None)
    assert "그 뒤 경기 집값은" in r["text"] and "양평군 집값" not in r["text"]
    assert "지역 집값 변화" in [c["label"] for c in r["chips"]]  # 시 · 군도 있어 '구'라고 하지 않는다
