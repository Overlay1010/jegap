"""오피스텔 매매 · 전월세 실거래(국토부, 서울 25개 구 × 월)와 새 건물 좌표(카카오). 노트북 officetel/01과 같은 결과.

기준시가(국세청 호별)는 여기서 받지 않는다 — 1년에 한 번 2 ~ 3월에 올라오고 내려받기에 사람 확인이 필요할 수 있어, 노트북 01로 받아
data/officetel_seoul/processed/officetel_base_price_seoul_*.parquet를 커밋한다. 그 전에는 전년도 값으로 계산한다 (v4-design 1-6).
"""

from __future__ import annotations

import time
from pathlib import Path

import pandas as pd
from apt_core.features.base import SEOUL_GU
from apt_core.officetel import KEYS, dong_table

from jegap_pipeline.collect import key, molit
from jegap_pipeline.collect.places import _kakao

DATA = Path("data/officetel_seoul")  # 수집 폴더 안 상대 경로 (= 저장소 구조)
URL = {
    "trade": "https://apis.data.go.kr/1613000/RTMSDataSvcOffiTrade/getRTMSDataSvcOffiTrade",
    "rent": "https://apis.data.go.kr/1613000/RTMSDataSvcOffiRent/getRTMSDataSvcOffiRent",
}
START = "2021-01"


def _months(end: pd.Period) -> list[str]:
    return [p.strftime("%Y%m") for p in pd.period_range(START, end, freq="M")]


def fetch(raw: Path, kind: str, end: pd.Period, sleep: float = 0.05) -> list[tuple[str, str, str]]:
    """구 × 월 CSV를 받는다 (있으면 건너뜀). 거래 0건 달도 빈 파일로 남겨 '받음'을 표시한다. 반환: 실패 (구, 월, 오류)."""
    raw.mkdir(parents=True, exist_ok=True)
    k, failed = key("DATA_GO_KR_API_KEY"), []
    for lawd, gu in SEOUL_GU.items():
        for ym in _months(end):
            path = raw / f"{lawd}_{ym}.csv"
            if path.exists():
                continue
            try:
                pd.DataFrame(molit.fetch_month(URL[kind], k, lawd, ym)).to_csv(path, index=False, encoding="utf-8-sig")
            except RuntimeError as e:
                failed.append((gu, ym, str(e)))
            time.sleep(sleep)
    return failed


def assemble(raw: Path, kind: str, end: pd.Period) -> pd.DataFrame:
    """구 × 월 CSV → 원본 표 (값은 글자 그대로 + 계약일 · 금액). 빠진 (구, 월)이 있으면 실패."""
    files = sorted(raw / f"{lawd}_{ym}.csv" for lawd in SEOUL_GU for ym in _months(end))
    if missing := [f.name for f in files if not f.exists()]:
        raise FileNotFoundError(f"오피스텔 {kind} 빠진 (구, 월) {len(missing)}개: {missing[:5]}")
    d = pd.concat([pd.read_csv(f, dtype=str) for f in files if f.stat().st_size > 10], ignore_index=True)
    d["계약일"] = pd.to_datetime(dict(year=d["dealYear"].astype(int), month=d["dealMonth"].astype(int), day=d["dealDay"].astype(int)))
    number = lambda c: pd.to_numeric(d[c].str.replace(",", ""))  # noqa: E731
    if kind == "trade":
        return d.assign(거래금액=number("dealAmount"))
    return d.assign(deposit=number("deposit"), monthlyRent=number("monthlyRent"))


def collect(snap: Path, kind: str, end: pd.Period) -> None:
    raw = snap / "raw" / f"officetel_{kind}"
    if failed := fetch(raw, kind, end):
        raise RuntimeError(f"오피스텔 {kind} 실패 {len(failed)}건 (다시 실행하면 이어 받음): {failed[:3]}")
    d = assemble(raw, kind, end)
    path = snap / DATA / "processed" / f"officetel_{kind}_raw.parquet"
    path.parent.mkdir(parents=True, exist_ok=True)
    d.to_parquet(path, index=False)
    print(f"  오피스텔 {kind}: {len(d):,}행", flush=True)


def geocode(snap: Path) -> None:
    """매매에 새로 나온 건물의 좌표. 지번 주소로 찾고, 안 되면 이름으로 — 이름은 다른 동의 같은 이름 건물을 집을 수 있어 그 법정동 안일 때만 쓴다.
    못 찾은 건물은 '실패'로 남겨 지도에서 빠지고, 다시 묻지 않는다."""
    from jegap_pipeline.complexes import DONG_GEOJSON, dong_codes

    codes = dong_table(DONG_GEOJSON)
    path = snap / DATA / "raw" / "geocode.csv"
    geo = pd.read_csv(path, dtype=str)
    cols = [*KEYS, "sggNm"]
    trades = pd.read_parquet(snap / DATA / "processed" / "officetel_trade_raw.parquet", columns=cols).drop_duplicates(KEYS)
    new = trades[~pd.MultiIndex.from_frame(trades[KEYS]).isin(pd.MultiIndex.from_frame(geo[KEYS]))]
    rows = []
    for b in new.to_dict("records"):
        how, (lat, lon) = "주소", _kakao("address", f"서울특별시 {b['sggNm']} {b['umdNm']} {b['jibun']}")
        if lat is None:
            how, (lat, lon) = "이름", _kakao("keyword", f"서울 {b['sggNm']} {b['offiNm']}")
            if lat is not None and dong_codes(pd.DataFrame({"lat": [lat], "lon": [lon]}))[0] != codes[(b["sggCd"], b["umdNm"])]:
                lat = lon = None
        rows.append({**b, "위도": lat, "경도": lon, "찾은방법": how if lat is not None else "실패"})
    if rows:
        pd.concat([geo, pd.DataFrame(rows)], ignore_index=True).to_csv(path, index=False, encoding="utf-8-sig")
    print(f"  오피스텔 좌표: 새 건물 {len(rows)}곳 {pd.Series([r['찾은방법'] for r in rows], dtype=object).value_counts().to_dict()}", flush=True)
