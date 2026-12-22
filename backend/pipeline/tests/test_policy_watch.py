"""정책 발표 알림: 놓친 발표를 '없음'으로 말하지 않는다. 제목과 글 모양은 실제 게시판(2026-12-23)에서."""

import datetime as dt

import pytest
from jegap_pipeline import policy_watch as pw

MOLIT = """<tr><td class="bd_num">1</td><td class="bd_title"><a href="dtl.jsp?lcmspage=1&amp;id=95092762" class="">
 [참고] 수도권 내 규제지역 유지 및 토지거래허가구역 6개월 연장 <i><img alt="새글" /></i></a></td>
 <td class="bd_field">주택토지</td><td class="bd_date">2026-12-18</td></tr>"""
FSC = """<div class="count">15559</div><div class="cont"><div class="subject">
 <a href="/no010101/88450?srchCtgry=&curPage=" title="제6차 「협의체」 개최" >제6차 「협의체」 개최</a></div>
 <div class="day">2026-12-22</div>"""
MOIS = """<item><title><![CDATA[지방세 개편]]></title>
 <link><![CDATA[https://www.mois.go.kr/a?b=1&nttId=2]]></link><pubDate>화, 22 12월 2026 16:00:00 KST</pubDate></item>"""


@pytest.mark.parametrize(
    "title",
    [
        "[참고] 수도권 내 규제지역 유지 및 토지거래허가구역 6개월 연장",
        "[참고] ’27년 부동산 공시가격 시세반영률은 전년 수준 유지",
        "[참고] 국토부는 재건축부담금 부과 제척기간 만료일에 대한 지자체 안내를 진행하였습니다.",
        "주택공급 통합지원센터 개소·민간정비현장 밀착지원으로 사업 전 주기 맞춤 지원",
        "서울 가격상승폭 둔화·매물 증가…수도권 내년 1분기까지 4만 호 이상 입주",
        "2026년 11월 가계대출 동향(잠정) 및 ｢가계부채 점검회의｣ 개최",
    ],
)
def test_policy_titles_are_kept(title):
    assert pw.wanted(title)


@pytest.mark.parametrize(
    "title",
    [
        "[설명] 수도권 토지거래허가구역 연장여부 및 기간 등은 확정된 바 없습니다.",
        "[해명] 부동산 공시가격 현실화율 연 1.5%p 조정은 검토하고 있지 않습니다.",
        "[장관동정] 홍지선 장관, 공공주택 현장 점검",
        "전세사기피해자등 472건 추가 결정",
        "행정안전부 장관, 서울 서대문구 주택 화재 관련 긴급 지시",
        "택시 노사와 상생협약 맺고 자율주행차 3천대 달린다",
    ],
)
def test_other_titles_are_dropped(title):
    assert not pw.wanted(title)


def test_boards_and_feeds_are_read():
    assert pw.molit(MOLIT, "m_72") == [
        ("2026-12-18", "[참고] 수도권 내 규제지역 유지 및 토지거래허가구역 6개월 연장", "https://www.molit.go.kr/USR/NEWS/m_72/dtl.jsp?id=95092762")
    ]
    assert pw.fsc(FSC) == [("2026-12-22", "제6차 「협의체」 개최", "https://www.fsc.go.kr/no010101/88450")]
    assert pw.rss(MOIS) == [("2026-12-22", "지방세 개편", "https://www.mois.go.kr/a?b=1&nttId=2")]
    assert pw.day("TUE, 02 DEC 2026 16:00:00 KST") == "2026-12-02"
    assert pw.day("2026-12-22 17:02:53.0") == "2026-12-22"


def test_pages_are_read_until_the_start_day():
    asked = []

    def page(n):
        asked.append(n)
        return [(f"2026-12-{22 - 3 * n:02d}", f"주택 {n}", "u")]

    assert [t for _, t, _ in pw.since(page, dt.date(2026, 12, 15))] == ["주택 1", "주택 2"]
    assert asked == [1, 2, 3]


def test_empty_board_is_an_error():
    with pytest.raises(RuntimeError):
        pw.since(lambda n: [], dt.date(2026, 12, 15))


def test_failed_source_is_told_and_others_still_reported():
    def broken(n):
        raise RuntimeError("503")

    ok = lambda n: [("2026-12-18", "토지거래허가구역 연장", "https://a"), ("2026-12-01", "옛 글", "https://b")]  # noqa: E731
    text, failed = pw.report({"국토부": ok, "금융위": broken}, dt.date(2026, 12, 15))
    assert "토지거래허가구역 연장" in text and "https://a" in text and "옛 글" not in text
    assert "금융위" in text and "못 읽" in text
    assert failed == ["금융위"]


def test_rules_taxes_and_loans_come_first():
    posts = [("2026-12-20", "공공주택 첫 삽", "https://a"), ("2026-12-18", "토지거래허가구역 연장", "https://b"), ("2026-12-01", "옛 글", "u")]
    text, _ = pw.report({"국토부": lambda n: posts}, dt.date(2026, 12, 15))
    assert text.index("토지거래허가구역 연장") < text.index("공공주택 첫 삽")
    assert "먼저 볼 것 1건" in text


def test_quiet_week_still_says_so():
    text, failed = pw.report({"국토부": lambda n: [("2026-12-18", "택시", "u"), ("2026-12-01", "옛 글", "u")]}, dt.date(2026, 12, 15))
    assert "0건" in text and not failed


def test_long_report_is_split_without_losing_lines():
    lines = [f"- 줄 {i} " + "가" * 90 for i in range(60)]
    parts = pw.parts("\n".join(lines))
    assert all(len(p) <= 1900 for p in parts)
    assert "\n".join(parts).split("\n") == lines
