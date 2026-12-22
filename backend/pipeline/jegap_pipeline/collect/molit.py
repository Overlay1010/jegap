"""국토부 아파트 매매 · 전월세 실거래 (data.go.kr, 서울 25개 구 × 월).

노트북(01_data_collection · backup/01_2_rent_collection)과 같은 결과를 만든다:
- 매매: PublicDataReader 1.1.1 `TransactionPrice('아파트', '매매')`와 같은 열 · 형 변환 · 한글 이름 → 구 × 월 CSV → 합쳐 parquet
- 전월세: API 응답 그대로(문자열) + 수집_자치구 · 수집_시군구코드 · 수집_거래연월 → 구 × 월 CSV → parquet
- 노트북과 다른 점: ① 기간 시작을 지금 원본 시작으로 고정하고 끝만 늘린다(노트북은 '최근 60개월'이라 다시 돌리면 앞이 잘림)
  ② 수집 폴더마다 처음부터 다시 받는다(노트북은 이미 받은 달을 건너뛰어 나중에 들어온 해제 · 지연 신고가 반영되지 않음).
  같은 수집 폴더 안에서는 받은 (구, 월) CSV를 건너뛴다 (중간에 끊겨도 이어 받기).
"""

from __future__ import annotations

import time
import xml.etree.ElementTree as ET
from pathlib import Path

import pandas as pd
from apt_core.features.base import SEOUL_GU

from jegap_pipeline.collect import PROC, get, key

TRADE_URL = "https://apis.data.go.kr/1613000/RTMSDataSvcAptTradeDev/getRTMSDataSvcAptTradeDev"
RENT_URL = "https://apis.data.go.kr/1613000/RTMSDataSvcAptRent/getRTMSDataSvcAptRent"
TRADE_START, RENT_START = "2021-07", "2021-01"  # 지금 원본 시작 (매매 이전 기간은 워밍업 원본, 전월세는 6개월 앞 지표용)

# PublicDataReader 1.1.1 molit.py: 열 순서 · 정수/실수 열 · 한글 이름
TRADE_KO = {
    "sggCd": "법정동시군구코드", "umdCd": "법정동읍면동코드", "landCd": "법정동지번코드", "bonbun": "법정동본번코드", "bubun": "법정동부번코드",
    "roadNm": "도로명", "roadNmSggCd": "도로명시군구코드", "roadNmCd": "도로명코드", "roadNmSeq": "도로명일련번호코드", "roadNmbCd": "도로명지상지하코드",
    "roadNmBonbun": "도로명건물본번호코드", "roadNmBubun": "도로명건물부번호코드", "umdNm": "법정동", "aptNm": "단지명", "jibun": "지번",
    "excluUseAr": "전용면적", "dealYear": "계약년도", "dealMonth": "계약월", "dealDay": "계약일", "dealAmount": "거래금액", "floor": "층",
    "buildYear": "건축년도", "aptSeq": "단지일련번호", "cdealType": "해제여부", "cdealDay": "해제사유발생일", "dealingGbn": "거래유형",
    "estateAgentSggNm": "중개사소재지", "rgstDate": "등기일자", "aptDong": "아파트동명", "slerGbn": "매도자", "buyerGbn": "매수자",
    "landLeaseholdGbn": "토지임대부아파트여부",
}  # fmt: skip
TRADE_INT, TRADE_FLOAT = ["dealYear", "dealMonth", "dealDay", "floor", "buildYear", "dealAmount"], ["excluUseAr"]
RENT_COLUMNS = [
    "aptNm", "aptSeq", "buildYear", "contractTerm", "contractType", "dealDay", "dealMonth", "dealYear", "deposit", "excluUseAr", "floor",
    "jibun", "monthlyRent", "preDeposit", "preMonthlyRent", "roadnm", "roadnmbcd", "roadnmbonbun", "roadnmbubun", "roadnmcd", "roadnmseq",
    "roadnmsggcd", "sggCd", "umdNm", "useRRRight",
]  # fmt: skip


def fetch_month(url: str, service_key: str, lawd: str, ym: str) -> list[dict]:
    """(구, 월) 전체 행. 값은 앞뒤 공백을 지운 문자열, 빈 칸은 None (PublicDataReader의 xmltodict와 같음)."""
    rows, page = [], 1
    while True:
        r = get(url, {"serviceKey": service_key, "LAWD_CD": lawd, "DEAL_YMD": ym, "pageNo": page, "numOfRows": 1000})
        root = ET.fromstring(r.content)
        if (code := root.findtext(".//resultCode")) not in ("000", "00"):
            raise RuntimeError(f"API 오류 {lawd} {ym}: {code} {root.findtext('.//resultMsg')}")
        items = [{c.tag: (c.text.strip() or None) if c.text else None for c in it} for it in root.findall(".//item")]
        rows += items
        if not items or len(rows) >= int(root.findtext(".//totalCount") or 0):
            return rows
        page += 1


def trade_frame(rows: list[dict]) -> pd.DataFrame:
    """PublicDataReader get_data(translate=True)와 같은 표: 문자열화 → 정수(Int64) · 실수 → 한글 열 이름."""
    df = pd.DataFrame(rows).reindex(columns=list(TRADE_KO)).astype(str)
    for c in TRADE_INT:
        df[c] = pd.to_numeric(df[c].str.strip().str.replace(",", ""), errors="coerce").astype("Int64")
    for c in TRADE_FLOAT:
        df[c] = pd.to_numeric(df[c], errors="coerce")
    return df.rename(columns=TRADE_KO)


def _months(start: str, end: pd.Period) -> list[str]:
    return [p.strftime("%Y%m") for p in pd.period_range(start, end, freq="M")]


def collect(snap: Path, kind: str, end: pd.Period, sleep: float = 0.1) -> list[tuple[str, str, str]]:
    """kind = trade | rent. (구, 월) CSV를 raw/<kind>/에 받는다 (있으면 건너뜀). 반환: 실패 (구, 월, 오류)."""
    url, start, env = (TRADE_URL, TRADE_START, "DATA_GO_KR_API_KEY") if kind == "trade" else (RENT_URL, RENT_START, "MOLIT_RENT_API_KEY")
    service_key, out = key(env), snap / "raw" / kind
    out.mkdir(parents=True, exist_ok=True)
    failed, months = [], _months(start, end)
    for lawd, gu in SEOUL_GU.items():
        for ym in months:
            path = out / (f"{lawd}_{ym}.csv" if kind == "trade" else f"rent_{lawd}_{ym}.csv")
            if path.exists():
                continue
            try:
                rows = fetch_month(url, service_key, lawd, ym)
            except RuntimeError as e:
                failed.append((gu, ym, str(e)))
                continue
            if kind == "trade":
                df = trade_frame(rows)
            else:
                df = pd.DataFrame(rows).reindex(columns=RENT_COLUMNS).assign(수집_자치구=gu, 수집_시군구코드=lawd, 수집_거래연월=ym)
            df.to_csv(path, index=False, encoding="utf-8-sig")  # 거래 0건 달도 머리글만 있는 파일로 남겨 '받음'을 표시
            time.sleep(sleep)
        print(f"  {kind} {gu}: {len(months)}개월", flush=True)
    return failed


def assemble(snap: Path, kind: str, end: pd.Period) -> pd.DataFrame:
    """구 × 월 CSV → 원본 parquet (노트북 저장 단계와 같은 형). 빠진 (구, 월)이 있으면 실패."""
    raw, start = snap / "raw" / kind, TRADE_START if kind == "trade" else RENT_START
    names = [f"{lawd}_{ym}.csv" if kind == "trade" else f"rent_{lawd}_{ym}.csv" for lawd in SEOUL_GU for ym in _months(start, end)]
    if missing := [n for n in names if not (raw / n).exists()]:
        raise FileNotFoundError(f"{kind} 빠진 (구, 월) {len(missing)}개: {missing[:5]}")
    if kind == "trade":
        frames = [pd.read_csv(raw / n, dtype={"법정동시군구코드": str}) for n in names]
        df = pd.concat([f for f in frames if len(f)], ignore_index=True)  # 0건 달의 빈 파일은 빼야 열 형이 노트북과 같다
        df["거래연월"] = df["계약년도"].astype(int).astype(str) + df["계약월"].astype(int).astype(str).str.zfill(2)
        for c in df.select_dtypes(include="object").columns:
            df[c] = df[c].astype(str)
        path = snap / PROC / "apt_trade_raw.parquet"
    else:
        df = pd.concat([f for f in (pd.read_csv(raw / n, dtype=str) for n in names) if len(f)], ignore_index=True)
        path = snap / PROC / "apt_rent_raw.parquet"
    df.to_parquet(path, index=False)
    return df
