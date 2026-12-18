"""data.go.kr 파일 데이터의 과거 버전 목록 읽기 (네트워크 없음, 페이지 조각은 2026-12-18 응답 모양)."""

from jegap_pipeline.collect import datago

HIST = """<li><a href="#" data-public-pk="uddi:aaa" data-public-detail-sn="3">
   국세청_상업용건물 오피스텔 기준시가_20250101 </a></li>
<li><a href="#" data-public-pk="uddi:bbb" data-public-detail-sn="1">국세청_상업용건물/오피스텔 기준시가 (2017년1월1일 기준)</a></li>"""
DETAIL = """<a onclick="fn_fileDataDown('3036455', 'uddi:aaa', 'FILE_000000003000001', '2'); return false;">다운로드</a>"""


def test_history_lists_every_past_version():
    assert datago.history(HIST) == [
        ("uddi:aaa", "3", "국세청_상업용건물 오피스텔 기준시가_20250101"),
        ("uddi:bbb", "1", "국세청_상업용건물/오피스텔 기준시가 (2017년1월1일 기준)"),
    ]


def test_download_arguments_come_from_the_detail_page():
    assert datago.down_args(DETAIL) == ("FILE_000000003000001", "2")


def test_notice_day_is_the_date_at_the_end_of_the_name():
    assert datago.notice_day("국세청_상업용건물 오피스텔 기준시가_20260101") == "20260101"
    assert datago.notice_day("국세청_상업용건물/오피스텔 기준시가 (2017년1월1일 기준)") is None
