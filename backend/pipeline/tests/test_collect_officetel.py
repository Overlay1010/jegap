"""오피스텔 수집: 받은 구 × 월 CSV → 원본 표(노트북 officetel/01과 같은지) · 새 건물 좌표. 네트워크 없이."""

import pandas as pd
import pytest
from jegap_pipeline.collect import ROOT, officetel

REPO = ROOT / "data" / "officetel_seoul"


def test_assemble_matches_repo():
    """저장소의 구 × 월 CSV를 합치면 커밋된 매매 원본과 같다."""
    got = officetel.assemble(REPO / "raw" / "trade", "trade", pd.Period("2026-11"))
    pd.testing.assert_frame_equal(got, pd.read_parquet(REPO / "processed" / "officetel_trade_raw.parquet"))


def _rows(n, **kw):
    r = {"sggCd": "11500", "sggNm": "강서구", "umdNm": "등촌동", "jibun": "1", "offiNm": "가", "excluUseAr": "20.1", "dealYear": "2026", "dealMonth": "12",
         "dealDay": "3", "dealAmount": "12,000", "floor": "3", "buildYear": "2015", "cdealType": None}  # fmt: skip
    return [r | kw] * n


def test_empty_month_is_kept_and_missing_month_fails(tmp_path, monkeypatch):
    """거래가 없는 달도 '받음'으로 남는다. 못 받은 달이 있으면 합치지 않는다 (거래가 줄어든 판이 나가지 않게)."""
    monkeypatch.setattr(officetel, "START", "2026-11")
    monkeypatch.setattr(officetel, "key", lambda name: "k")
    asked = []

    def fetch(url, k, lawd, ym):
        asked.append((lawd, ym))
        if (lawd, ym) == ("11740", "202612") and len(asked) < 60:
            raise RuntimeError("끊김")
        return _rows(2) if (lawd, ym) == ("11500", "202612") else []

    monkeypatch.setattr(officetel.molit, "fetch_month", fetch)
    raw, end = tmp_path / "raw", pd.Period("2026-12")
    assert [(g, m) for g, m, _ in officetel.fetch(raw, "trade", end, sleep=0)] == [("강동구", "202612")]
    with pytest.raises(FileNotFoundError, match="11740_202612"):
        officetel.assemble(raw, "trade", end)
    asked.extend([None] * 60)
    n = len(asked)
    assert officetel.fetch(raw, "trade", end, sleep=0) == []
    assert asked[n:] == [("11740", "202612")]  # 받은 것은 건너뛴다
    d = officetel.assemble(raw, "trade", end)
    assert d["거래금액"].tolist() == [12000, 12000] and d["계약일"].tolist() == [pd.Timestamp("2026-12-03")] * 2


def test_only_new_buildings_are_geocoded(tmp_path, monkeypatch):
    """이름으로 찾은 좌표는 그 법정동 안일 때만 쓴다 (다른 동의 같은 이름 건물을 집지 않게)."""
    folder = tmp_path / officetel.DATA
    for d in ("raw", "processed"):
        (folder / d).mkdir(parents=True)
    known = {"sggCd": "11500", "sggNm": "강서구", "umdNm": "등촌동", "jibun": "1", "offiNm": "가", "위도": "37.55", "경도": "126.86", "찾은방법": "주소"}
    pd.DataFrame([known]).to_csv(folder / "raw/geocode.csv", index=False, encoding="utf-8-sig")
    trades = _rows(1) + _rows(1, jibun="2", offiNm="나") + _rows(1, jibun="3", offiNm="다") + _rows(1, jibun="4", offiNm="라")
    pd.DataFrame(trades).to_parquet(folder / "processed/officetel_trade_raw.parquet")
    inside, outside, asked = (37.559248, 126.857530), (37.4979, 127.0276), []

    def kakao(endpoint, q):
        asked.append(q)
        return {"서울특별시 강서구 등촌동 2": inside, "서울 강서구 다": inside, "서울 강서구 라": outside}.get(q, (None, None))

    monkeypatch.setattr(officetel, "_kakao", kakao)
    officetel.geocode(tmp_path)
    g = pd.read_csv(folder / "raw/geocode.csv", dtype=str).set_index("offiNm")
    assert g["찾은방법"].to_dict() == {"가": "주소", "나": "주소", "다": "이름", "라": "실패"} and pd.isna(g.loc["라", "위도"])
    assert not any("등촌동 1" in q for q in asked)
    n = len(asked)
    officetel.geocode(tmp_path)
    assert len(asked) == n  # 실패한 곳도 매주 다시 묻지 않는다
