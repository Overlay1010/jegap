"""경기 · 인천 자료 받기 (v4-design 5-10, 2026-12-23). 아래 네 자료는 지금 상태만 줘서 지나간 달은 다시 받을 수 없다.

    uv run python -m jegap_pipeline.collect.capital title --month 2026-12     # title · recap · permit · kapt
    uv run python -m jegap_pipeline.collect.capital apt_trade --month 2026-12 # apt_trade · apt_rent · offi_trade · offi_rent

- 건축물대장 표제부 · 총괄표제부, 주택인허가 = 법정동(읍 · 면 · 리 포함)마다 파일 하나, K-apt = 단지마다 파일 하나
- data/snapshots/capital/<월>/<자료>/ (gitignore). 있는 파일은 건너뛰므로 끊기면 같은 명령을 다시 돌린다
- 하루 한도에 걸리면 한 시간, 서버 오류면 10분 뒤 이어서 받는다. 건수가 맞지 않는 동은 저장하지 않는다
- 동 목록 = data.go.kr 15123287 국토교통부_법정동코드에서 지금 쓰는 코드
- 인허가만 폐지된 코드도 묻는다: 부천 옛 구(41195 등)에 새 코드에는 없는 2015년까지의 인허가가 남아 있다 (2026-12-23)
- 실거래 = 시군구 × 월마다 파일 하나, --month의 직전 달까지. 시작 달은 서울과 같다. 값은 받은 글자 그대로
  (옛 시군구 코드에는 거래가 없고 지금 코드에 지난 거래까지 들어 있다 — 네 자료를 옛 코드로 물어 확인, 2026-12-23)
"""

from __future__ import annotations

import argparse
import json
import time
import xml.etree.ElementTree as ET
from pathlib import Path

import pandas as pd
import requests

from jegap_pipeline.collect import ROOT, datago, key, mask

BASE = "https://apis.data.go.kr/1613000/"
SNAPSHOTS = ROOT / "data" / "snapshots"
TOWN_APIS = {
    "title": "BldRgstHubService/getBrTitleInfo",
    "recap": "BldRgstHubService/getBrRecapTitleInfo",
    "permit": "HsPmsHubService/getHpBasisOulnInfo",
}
KAPT_LIST = "AptListService4/getSigunguAptList4"
KAPT_INFO = {"basic": "AptBasisInfoServiceV5/getAphusBassInfoV5", "detail": "AptBasisInfoServiceV5/getAphusDtlInfoV5"}
DEALS = {  # 자료: (API, 시작 달)
    "apt_trade": ("RTMSDataSvcAptTradeDev/getRTMSDataSvcAptTradeDev", "2020-01"),  # 2020-01 ~ 2021-06은 시장 지표 준비용
    "apt_rent": ("RTMSDataSvcAptRent/getRTMSDataSvcAptRent", "2021-01"),
    "offi_trade": ("RTMSDataSvcOffiTrade/getRTMSDataSvcOffiTrade", "2016-01"),
    "offi_rent": ("RTMSDataSvcOffiRent/getRTMSDataSvcOffiRent", "2021-01"),
}
PAUSE = 0.4  # 초당 한도


class DailyLimit(RuntimeError):
    pass


def _json(r: requests.Response) -> tuple[str, dict]:
    res = r.json()["response"]
    return res["header"]["resultCode"], res.get("body") or {}


def _xml(r: requests.Response) -> tuple[str, dict]:
    """실거래: JSON은 0012 같은 지번 글자를 숫자로 바꿀 수 있어 XML로 받는다. 빈 칸은 None."""
    root = ET.fromstring(r.content)
    rows = [{c.tag: (c.text or "").strip() or None for c in it} for it in root.findall(".//item")]
    return root.findtext(".//resultCode") or "", {"totalCount": root.findtext(".//totalCount"), "items": rows}


def ask(api: str, params: dict, xml: bool = False) -> dict:
    """응답 body. 정상 응답이 아니면 다시 묻고, 끝내 안 되면 RuntimeError (빈 결과로 넘기지 않는다)."""
    last = ""
    for i in range(6):
        time.sleep(PAUSE if i == 0 else 2**i)
        try:
            r = requests.get(BASE + api, {"serviceKey": key("DATA_GO_KR_API_KEY"), **({} if xml else {"_type": "json"}), **params}, timeout=60)
            if "LIMITED_NUMBER_OF_SERVICE_REQUESTS_EXCEEDS" in r.text:
                raise DailyLimit
            code, body = (_xml if xml else _json)(r)
            if code in ("00", "000"):
                return body
            last = f"resultCode {code} {r.text[:200]}"
        except (requests.RequestException, ValueError, KeyError, ET.ParseError) as e:
            last = f"{type(e).__name__} {str(e)[:100]}"
    raise RuntimeError(mask(f"{api} {params}: {last}"))


def items(body: dict) -> list[dict]:
    x = body.get("items") or []
    x = x.get("item") or [] if isinstance(x, dict) else x
    return x if isinstance(x, list) else [x]


def towns(codes: pd.DataFrame, closed: bool = False, sido: tuple[str, ...] = ("28", "41")) -> list[str]:
    """경기 · 인천(sido로 바꿈) 법정동 코드. closed면 폐지된 코드도."""
    c = codes.loc[codes["폐지여부"].eq("존재") | closed, "법정동코드"]
    return sorted(c[c.str[:2].isin(sido) & c.str[5:].ne("00000")])


def lawd_codes(folder: Path = SNAPSHOTS / "lawd") -> pd.DataFrame:
    folder.mkdir(parents=True, exist_ok=True)
    d = datago.Dataset("15123287")
    return pd.read_csv(d.download(d.versions()[0], folder), encoding="cp949", dtype=str)


def save(path: Path, d: pd.DataFrame) -> None:
    part = path.with_suffix(".part")
    d.to_parquet(part, index=False)
    part.replace(path)  # 다 쓴 뒤에만 이름을 바꾼다


def pages(api: str, params: dict, size: int, xml: bool = False) -> list[dict]:
    first = ask(api, {**params, "numOfRows": size, "pageNo": 1}, xml)
    total, rows = int(first.get("totalCount") or 0), items(first)
    for page in range(2, -(-total // size) + 1):
        rows += items(ask(api, {**params, "numOfRows": size, "pageNo": page}, xml))
    if len(rows) != total:
        raise RuntimeError(f"{api} {params}: {total}건 중 {len(rows)}건만 받음")
    return rows


def town(kind: str, code: str, folder: Path) -> int:
    path = folder / f"{code}.parquet"
    if path.exists():
        return 0
    params = {"sigunguCd": code[:5], "bjdongCd": code[5:]}
    try:
        rows = pages(TOWN_APIS[kind], params, 100)
    except RuntimeError as e:
        if isinstance(e, DailyLimit):
            raise
        rows = pages(TOWN_APIS[kind], params, 20)  # 큰 쪽에서 시간 초과가 되풀이되는 동이 있다
    save(path, pd.DataFrame(rows).astype(str))
    return len(rows)


def deal_jobs(kind: str, codes: list[str], month: str) -> list[str]:
    months = pd.period_range(DEALS[kind][1], pd.Period(month) - 1, freq="M").strftime("%Y%m")
    return [f"{gu}_{ym}" for gu in sorted({c[:5] for c in codes}) for ym in months]


def deals(kind: str, job: str, folder: Path) -> int:
    path = folder / f"{job}.parquet"
    if path.exists():
        return 0
    gu, ym = job.split("_")
    rows = pages(DEALS[kind][0], {"LAWD_CD": gu, "DEAL_YMD": ym}, 1000, xml=True)
    save(path, pd.DataFrame(rows, dtype="string"))
    return len(rows)


def complexes(codes: list[str], folder: Path) -> tuple[list[str], list[str]]:
    """K-apt 단지 코드와 목록을 못 받은 시군구 (시군구마다 목록 파일)."""
    out: list[str] = []
    failed: list[str] = []
    for gu in sorted({c[:5] for c in codes}):
        path = folder / f"list_{gu}.parquet"
        if not path.exists():
            try:
                save(path, pd.DataFrame(pages(KAPT_LIST, {"sigunguCode": gu}, 1000)).astype(str))
            except DailyLimit:
                raise
            except RuntimeError as e:
                print(f"  건너뜀 {e}", flush=True)
                failed.append(gu)
                continue
        t = pd.read_parquet(path)
        out += t["kaptCode"].tolist() if len(t) else []
    return sorted(set(out)), failed


def kapt(code: str, folder: Path) -> None:
    path = folder / f"{code}.json"
    if path.exists():
        return
    got = {k: ask(api, {"kaptCode": code}).get("item") or {} for k, api in KAPT_INFO.items()}
    part = path.with_suffix(".part")
    part.write_text(json.dumps(got, ensure_ascii=False), encoding="utf-8")
    part.replace(path)


def sweep(kind: str, codes: list[str], folder: Path) -> list[str]:
    """한 바퀴 → 못 받은 것."""
    jobs, failed = complexes(codes, folder) if kind == "kapt" else (codes, [])
    for i, code in enumerate(jobs, 1):
        try:
            if kind == "kapt":
                kapt(code, folder)
            elif kind in DEALS:
                deals(kind, code, folder)
            else:
                town(kind, code, folder)
        except DailyLimit:
            raise
        except RuntimeError as e:
            failed.append(code)
            print(f"  건너뜀 {e}", flush=True)
            if len(failed) >= 20:
                raise RuntimeError("오류가 20번 — 서버 상태가 나쁨") from e
        if i % 100 == 0:
            print(f"  {kind} {i:,}/{len(jobs):,}", flush=True)
    return failed


def finish(kind: str, codes: list[str], folder: Path, tries: int | None = None) -> None:
    """다 받을 때까지 쉬었다 이어 받는다. tries바퀴를 돌아도 남으면 RuntimeError."""
    n = 0
    while True:
        wait = 10
        try:
            failed = sweep(kind, codes, folder)
            if not failed:
                return
            why = f"못 받은 것 {len(failed)}개"
        except DailyLimit:
            why, wait = "하루 한도", 60
        except RuntimeError as e:
            why = str(e)
        n += 1
        if n == tries:
            raise RuntimeError(f"{kind}: {why}")
        print(f"{pd.Timestamp.now():%m-%d %H:%M} {why} — {wait}분 뒤 이어서", flush=True)
        time.sleep(wait * 60)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("kind", choices=[*TOWN_APIS, "kapt", *DEALS])
    ap.add_argument("--month", required=True, help="YYYY-MM: 저장 폴더 (이어 받을 때도 같은 값)")
    a = ap.parse_args()
    folder = SNAPSHOTS / "capital" / a.month / a.kind
    folder.mkdir(parents=True, exist_ok=True)
    codes = towns(lawd_codes(), closed=a.kind == "permit")
    if a.kind in DEALS:
        codes = deal_jobs(a.kind, codes, a.month)
    print(f"{a.kind}: {'시군구 × 월' if a.kind in DEALS else '법정동'} {len(codes):,}개, 이미 있는 파일 {len(list(folder.iterdir())):,}개", flush=True)
    finish(a.kind, codes, folder)
    print(f"{a.kind} 끝: 파일 {len(list(folder.iterdir())):,}개", flush=True)


if __name__ == "__main__":
    main()
