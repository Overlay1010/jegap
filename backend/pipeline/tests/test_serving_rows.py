"""서빙 표 행 만들기 (설계 2-4 거래 행 키)."""

from datetime import date

import pandas as pd
from jegap_pipeline import monthly
from jegap_pipeline.serving import trade_rows


def _raw(**over):
    base = {
        "단지일련번호": "A",
        "전용면적": 84.9,
        "층": 7,
        "아파트동명": "nan",
        "계약년도": 2026,
        "계약월": 5,
        "계약일": 3,
        "거래금액": "120,000",
        "거래유형": "중개거래",
        "해제여부": "nan",
        "해제사유발생일": "nan",
        "등기일자": "nan",
    }
    return {**base, **over}


def test_trade_key_stable_when_mutable_columns_change():
    # 같은 거래가 나중에 해제 · 등기되면 행 키는 그대로, 완전히 같은 거래 두 건은 순번으로 갈린다
    before = trade_rows(pd.DataFrame([_raw(), _raw(), _raw(층=8)]), "2026-06-01")
    after = trade_rows(pd.DataFrame([_raw(해제여부="O", 해제사유발생일="26.06.20"), _raw(등기일자="26.07.01"), _raw(층=8)]), "2026-07-01")
    assert before["trade_key"].tolist() == after["trade_key"].tolist() and before["trade_key"].is_unique
    assert after["cancelled"].tolist() == [True, False, False] and str(after["cancel_date"][0]) == "2026-06-20"
    assert before["price"].tolist() == [120000] * 3 and before["trade_type"][0] == "중개거래"


def test_first_seen_keeps_repo_date_for_known_trades():
    # 저장소 원본에 있던 거래는 나중에 해제 · 등기돼도 처음 본 날짜 = 저장소 커밋일, 새로 받은 거래만 수집일 (2-4)
    repo = pd.DataFrame([_raw(), _raw(층=8)])
    new = pd.DataFrame([_raw(해제여부="O", 해제사유발생일="26.06.20"), _raw(층=8), _raw(층=9)])
    t = monthly.trade_rows(new, date(2026, 12, 3), repo_raw=repo)
    assert t["first_seen"].tolist() == [monthly.FIRST_SEEN_REPO, monthly.FIRST_SEEN_REPO, date(2026, 12, 3)]
