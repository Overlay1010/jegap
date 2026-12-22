import re
from pathlib import Path

import pytest
from jegap_ai.config import PROMPTS
from jegap_ai.guard import allowed_numbers, banned_words, unmatched_numbers

EVIDENCE = {
    "fair_price": 284939,
    "last_price": 284000,
    "diff_pct": 3.24,
    "station_exit_m": 352.0,
    "built_year": 2018,
    "households": 9510,
    "last_contract_date": "2026-10-31",
    "last_floor": 29,
    "trades": [{"price": 284000}, {"price": 281000}, {"price": 279500}, {"price": 276000}, {"price": 270000}],
}
ALLOWED = allowed_numbers(EVIDENCE)


@pytest.mark.parametrize(
    "text",
    ["28억 4,939만", "28억 4939만 원", "28억 4,000만", "약 28.5억", "3.2%", "352m", "약 0.4km", "2018년", "9,510세대", "10월 31일", "29층", "5건"],
)
def test_numbers_in_evidence_pass(text):
    assert unmatched_numbers(text, ALLOWED) == []


@pytest.mark.parametrize("text", ["28억", "3.5%", "500m", "2019년", "30층", "7건"])
def test_numbers_not_in_evidence_fail(text):
    assert unmatched_numbers(text, ALLOWED) == [text]


def test_sentence_reports_only_wrong_numbers():
    text = "마지막 거래는 28억 4,000만(10월 31일, 29층)이었고, 예상 거래가는 28억 4,939만입니다. 역 출입구까지 500m입니다."
    assert unmatched_numbers(text, ALLOWED) == ["500m"]


def test_negative_change_written_as_decrease():
    allowed = allowed_numbers({"index_change_pct": -1.53})
    assert unmatched_numbers("구 집값이 1.5% 내려간 뒤", allowed) == []


def test_unit_label_is_not_a_number():
    # '3.3㎡당'은 화면 단위 표기(glossary) — 숫자 대조 대상이 아니다
    assert unmatched_numbers("3.3㎡당 예상 거래가는 9,510만입니다", allowed_numbers({"value_per_3_3m2": 9510})) == []


def test_numbers_inside_evidence_strings_are_allowed():
    allowed = allowed_numbers({"reference_reason": "같은 면적 직전 거래가 1년 넘게 없어요"})
    assert unmatched_numbers("직전 거래가 1년 넘게 없어 설명하기 어렵습니다", allowed) == []


def test_banned_words_whole_list_words_only():
    assert banned_words("지금 사세요, 저평가입니다") == ["사세요", "저평가"]
    assert banned_words("비싸지 않은") == []
    assert banned_words("아이가 생기면 좁을 수 있어 추천하지 않습니다") == ["추천", "좁"]  # 근거 없이 크기를 판단하는 말 (2026-12-16)
    assert banned_words("예상 거래가 범위 안입니다") == []


def test_glossary_words_in_banned_list():
    line = next(x for x in (Path(__file__).resolve().parents[3] / "docs/glossary.md").read_text(encoding="utf-8").splitlines() if "쓰지 않는 말" in x)
    words = [w.strip() for w in line.split(":", 1)[1].split("·")]
    banned = set((PROMPTS / "banned.txt").read_text(encoding="utf-8").split())
    assert words and set(words) <= banned, set(words) - banned
    assert all(re.fullmatch(r"\S+", w) for w in words)


# 리뷰 지적 C2 (2026-12-14): 값만 보면 층 · 날짜 · 세대수 값으로 틀린 % · 연 · 거리가 통과했다 → 단위마다 맞는 칸의 값하고만 대조
@pytest.mark.parametrize(
    "text",
    ["호가가 예상 거래가보다 29% 높아요", "구 집값은 10% 올랐고", "31% 내려갔고", "3년 전 거래", "약 9.5km", "2,018세대", "352층"],
)
def test_number_must_match_a_field_of_its_unit(text):
    assert unmatched_numbers(text, ALLOWED) != []


@pytest.mark.parametrize("text", ["3.2% 높아요", "-1.5%", "1.5% 내려갔고", "1.5% 하락"])
def test_percent_direction_matches_sign(text):
    allowed = allowed_numbers({"diff_pct": 3.24, "index_change_pct": -1.53})
    assert unmatched_numbers(text, allowed) == []


@pytest.mark.parametrize("text", ["3.2% 내려갔고", "-3.2%", "1.5% 올랐고", "1.5% 높아요"])
def test_percent_wrong_direction_fails(text):
    allowed = allowed_numbers({"diff_pct": 3.24, "index_change_pct": -1.53})
    assert unmatched_numbers(text, allowed) != []


def test_weeks_in_field_name_and_dates_in_answer():
    # 실측 답 재판정 (2026-12-14): "최근 4주"의 4는 칸 이름(gu_sale_4w_pct)에만 있고, "2026-11-23 주간"은 날짜다
    allowed = allowed_numbers({"gu_sale_4w_pct": -1.4, "gu_week": "2026-11-23"})
    assert unmatched_numbers("송파구의 최근 4주 집값 변화는 2026-11-23 주간 기준 -1.4%입니다", allowed) == []
    assert unmatched_numbers("최근 5주 동안", allowed) == ["5주"]
    assert unmatched_numbers("2026-11-24 주간", allowed) == ["2026-11-24"]


@pytest.mark.parametrize("text,bad", [("역 출입구까지 약 ○○m 등", ["○○"]), ("○○구 집값은 그 뒤 ○% 올랐고", ["○○", "○"])])
def test_blank_placeholder_is_not_a_number_in_evidence(text, bad):
    # 실측 5판 답 90개 중 1개가 지시문의 빈칸 기호를 그대로 썼다 (2026-12-15)
    assert unmatched_numbers(text, ALLOWED) == bad


def test_prompts_have_no_blank_placeholder():
    # 지시문에 있으면 모델이 채우지 않고 옮겨 쓴다
    assert [p.name for p in PROMPTS.glob("*.md") if "○" in p.read_text(encoding="utf-8")] == []


def test_field_name_is_rejected():
    """근거의 칸 이름을 그대로 쓴 답 (첫 CI 평가 2026-12-15, 90개 중 1개)."""
    al = allowed_numbers({"area_m2": 183})
    assert unmatched_numbers("질문하신 area_m2 기준으로는 183㎡입니다.", al) == ["area_m2"]
    assert unmatched_numbers("e편한세상 183㎡, 주택도시기금(nhuf.molit.go.kr)", al) == []


def test_minutes_are_not_matched_with_counts():
    # 첫 자유 질문 평가 (2026-12-16): "도보 5분 안팎"을 지어냈다. 거래 5건이 근거에 있어도 5분은 근거가 아니다
    al = allowed_numbers("최근 실거래 5건, 최근 4주")
    assert unmatched_numbers("거래 5건이 있고 걸어서 5분, 차로 4시간", al) == ["5분", "4시간"]
    assert unmatched_numbers("직장까지 35분", allowed_numbers("직장까지 35분")) == []


def test_percent_moving_from_one_level_to_another():
    # 2차 자유 질문 평가 (2026-12-16): "80%에서 70%로 낮아지는"은 맞는 말인데, 70%를 "70% 하락"으로 읽어 버렸다
    al = allowed_numbers("전세대출 보증비율 80%→70%")
    assert unmatched_numbers("보증비율이 80%에서 70%로 낮아집니다", al) == []
    # 방향이 거꾸로이거나, 변화량으로 쓴 70%는 그대로 잡는다
    assert unmatched_numbers("보증비율이 80%에서 70%로 높아집니다", al) == ["70%"]
    assert unmatched_numbers("보증비율이 70%에서 80%로 낮아집니다", al) == ["80%"]
    assert unmatched_numbers("보증비율이 70% 낮아집니다", al) == ["70%"]


def test_short_policy_notation_lends_its_unit():
    # 정책 이름의 줄임 표기: "90→80%"의 90, "2027~2028"에는 단위가 없어 풀어 쓴 맞는 말이 버려졌다 (3차 평가 전 점검 2026-12-16)
    al = allowed_numbers("전세대출 보증비율 80%→70%(기타 90→80%), 양도세 중과 한시 완화(2027~2028), 특례 3→2년")
    assert unmatched_numbers("그 밖은 90%에서 80%로 낮아집니다. 2027년부터 2028년까지이고 3년에서 2년으로 줄었습니다", al) == []
    assert unmatched_numbers("90년, 2029년, 60%", al) == ["90년", "2029년", "60%"]


def test_billion_bucket_is_true_only_for_that_bucket():
    # 2 · 3차 평가: 28억 4,939만을 "28억대"라고 한 맞는 말이 세 번 버려졌다
    al = allowed_numbers("예상 거래가 28억 4,939만, 과세기준 14억")
    assert unmatched_numbers("28억대 아파트이고 28억 원대입니다", al) == []
    assert unmatched_numbers("27억대, 29억대, 20억대, 28억입니다", al) == ["27억", "29억", "20억", "28억"]
