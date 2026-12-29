"""경기 · 인천 나머지 재료 받기: 인구 · 지수 · 분양 · 점포 · 미분양과 실적 · 학원 · 공시가격 (v4-design 5-10, 2026-12-23).

    uv run python -m jegap_pipeline.collect.capital_inputs kosis --month 2026-12     # SOURCES의 이름

- data/snapshots/capital/<월>/<자료>/ (gitignore). 받은 값 그대로 두고, 모델에 맞게 바꾸는 일은 노트북에서 한다
- 미분양 · 인허가와 준공 실적의 지난 원본(전국 엑셀)은 data/external에 이미 있어 그 뒤의 달만 받는다
- 학원(상가정보) · 공시가격 · 오피스텔 기준시가(officetel)는 data.go.kr 파일(전국, 한 개 150 ~ 350MB)을 하나씩 받아 경기 · 인천만 남기고 원본은 지운다.
  끊기면 같은 명령을 다시 돌린다. 사람 확인(CAPTCHA)이 뜨면 멈춘다
- coords = 실거래 네 자료에 나온 단지 · 건물의 좌표 (카카오). 실거래를 다 받은 뒤에 돌린다. 다시 돌리면 없는 것과 실패한 것만 묻는다
- schools = 학교알리미 기본정보(이름 · 좌표)와 해마다의 학생 · 학급 수. EDSS 학교 통계에는 학교 이름이 없어, 두 자료의 학생 · 학급 수를 맞대 잇는 데 쓴다.
  school_coords = 그 학교 주소의 좌표 (카카오). schools 뒤에 돌린다
- 공시가격은 연립 · 다세대도 들어 있다 (원본에 유형 칸이 없다 → 아파트 고르기는 거래 · 대장과 맞대는 노트북에서)
"""

from __future__ import annotations

import argparse
import csv
import io
import re
import time
import zipfile
from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import openpyxl
import pandas as pd
import requests

from jegap_pipeline.collect import EXT, ROOT, datago, get, key, places, stats, supply
from jegap_pipeline.collect.capital import SNAPSHOTS, lawd_codes, save, towns

SIDO = ["인천광역시", "경기도"]
ROWS = 500_000


def capital_codes(m: pd.DataFrame) -> tuple[str, list[str]]:
    """KOSIS 분류 목록 → (행정구역 분류 ID, 인천 · 경기와 그 아래 시군구). 읍 · 면 · 동은 뺀다."""
    region = m[m["OBJ_ID"].ne("ITEM") & m["OBJ_NM"].str.contains("행정구역")]
    codes = []
    for name in SIDO:
        top = region.loc[region["ITM_NM"].eq(name), "ITM_ID"]
        if len(top) != 1:
            raise ValueError(f"KOSIS 분류에 {name} {len(top)}개")
        size = len(top.iloc[0])
        codes += region.loc[region["ITM_ID"].str.startswith(top.iloc[0]) & region["ITM_ID"].str.len().isin([size, size + 3, size + 4]), "ITM_ID"].tolist()
    return region["OBJ_ID"].iloc[0], codes


def kosis(folder: Path, end: pd.Period) -> None:
    for org, tbl, prd, start, e, items in stats.kosis_tables(end):
        d = stats._kosis_table(org, tbl, prd, start, e, items, pick=capital_codes)
        save(folder / f"{tbl}.parquet", d)
        print(f"  {tbl}: {len(d):,}행, 지역 {d['C1'].nunique()}곳, ~{d['PRD_DE'].max()}", flush=True)


def workers(folder: Path, end: pd.Period) -> None:
    """동별 사업체 · 종사자 수 (2020년 경제총조사 등록기반 11차): 서울 직장인구를 대신할 것. 읍 · 면 · 동까지 있는 전국 표는 5년에 한 번뿐이다."""
    org, tbl, rows = "101", "DT_2KI2011_11", []
    m = pd.DataFrame(stats.kosis_get("statisticsData.do", method="getMeta", type="ITM", orgId=org, tblId=tbl))
    codes = m.loc[m["OBJ_ID"].eq("B") & m["ITM_ID"].str[:2].isin(["23", "31"]), "ITM_ID"].tolist()
    for i in range(0, len(codes), 100):
        area = {"objL1": "+".join(codes[i : i + 100]), "objL2": "0"}  # 0 = 전산업
        rows += stats.kosis_get(
            "Param/statisticsParameterData.do", method="getList", orgId=org, tblId=tbl, itmId="T10+T20", prdSe="F", startPrdDe="2020", endPrdDe="2020", **area
        )
    save(folder / f"{tbl}.parquet", pd.DataFrame(rows))
    print(f"  종사자: {len(rows) // 2:,}개 지역 (목록 {len(codes):,}개)", flush=True)


def rone(folder: Path, end: pd.Period) -> None:
    monthly = {t: (n, "2020-12", "MM") for t, n in {**stats.RONE_SUPPLY, **stats.RONE_PRICE}.items()}
    weekly = {t: (n, stats.WEEKLY_START, "WK") for t, n in {**stats.WEEKLY_INDEX, **stats.WEEKLY_SD}.items()}
    for tbl, (name, start, cycle) in {**monthly, **weekly}.items():
        d = stats.rone_table(tbl, start, cycle, region="인천|경기|수도권")
        save(folder / f"{tbl}.parquet", d.assign(표=name, **{d.columns[1]: d.iloc[:, 1].astype(str)}))
        print(f"  {name}: 지역 {d['경로'].nunique()}곳, ~{d.iloc[:, 1].max()}", flush=True)


def applyhome(folder: Path, end: pd.Period) -> None:
    for area in ("인천", "경기"):
        d = pd.DataFrame(supply.announcements(area)).astype(str)
        save(folder / f"{area}.parquet", d)
        print(f"  청약홈 {area}: {len(d):,}건, 공고일 ~{d['RCRIT_PBLANC_DE'].max()}", flush=True)


def stores(folder: Path, end: pd.Period) -> None:
    d = places.store_table()
    save(folder / "large_scale_store.parquet", d)
    print(
        f"  대규모점포: 전국 {len(d):,}곳, 경기 · 인천 {int(d['지번주소'].fillna(d['도로명주소']).str.contains('경기도|인천광역시', na=False).sum()):,}곳",
        flush=True,
    )


def molit(folder: Path, end: pd.Period) -> None:
    """미분양 · 인허가와 준공 실적: data/external에 있는 마지막 달의 다음 달부터 공표된 달까지 전국 엑셀."""
    after = lambda d, pat: max(pd.Period(p.stem[-6:], "M") for p in (ROOT / EXT / d).glob(pat))  # noqa: E731
    jobs = [("unsold", after("unsold_raw", "unsold_20????.xlsx"), supply.UNSOLD_META, supply.unsold_file)]
    jobs += [(k, after("supply_official", f"molit_{k}_20????.xls"), meta, supply.month_file) for k, (_, meta) in supply.OFFICIAL_META.items()]
    for kind, last, meta, fetch in jobs:
        atts, got = supply._attachments(meta), last
        for ref in pd.period_range(last + 1, end, freq="M"):
            if (f := fetch(atts, ref, meta)) is None:
                break  # 아직 공표 전
            (folder / f"{kind}_{ref.strftime('%Y%m')}{f[0]}").write_bytes(f[1])
            got = ref
        print(f"  {kind}: {last} → {got}", flush=True)


GG = "https://www.gg.go.kr"


def gg_posts(html: str) -> list[tuple[str, str, str]]:
    """경기도 사전정보공개 목록 → [(글 번호, 분기 'YYYYqN', 올린 날)]."""
    rows = re.findall(r"selectBoardContent\('(\d+)','\d+'\).*?text-left\">\s*(.*?)</td>.*?<td>(\d{4}-\d\d-\d\d)</td>", html, flags=re.S)
    return [(i, f"{q[1]}q{q[2]}", day) for i, t, day in rows if (q := re.search(r"(\d{4})년 (\d)분기", t))]


def jeongbi(folder: Path, end: pd.Period) -> None:
    """경기도 정비사업 분기 엑셀 (2019년 4분기 ~). 파일 이름에 올린 날을 남긴다 — 거래 때 공개돼 있던 분기만 쓰기 위해."""
    agent, page = {"User-Agent": "Mozilla/5.0"}, 1
    while posts := gg_posts(get(f"{GG}/opendata/openDataBoard.do?boardIdx=wXB&pageNum={page}", headers=agent).text):
        for idx, quarter, day in posts:
            if quarter < "2019q4" or any(folder.glob(f"gyeonggi_{quarter}_*")):
                continue
            html = get(f"{GG}/opendata/openDataContent.do?gg_content_idx={idx}&decodeIdx=5318", headers=agent).text
            for n, (href, name) in enumerate(
                dict(re.findall(r'href="(/cmmn/download\.do\?idx=\d+)"[^>]*class="filename">(.*?)</a>', html, flags=re.S)).items()
            ):
                ext = Path(re.sub(r"<[^>]+>|&nbsp;", "", name).strip()).suffix.lower()
                (folder / f"gyeonggi_{quarter}_{day}_{n}{ext}").write_bytes(get(f"{GG}{href}", headers=agent).content)
            time.sleep(1)
        page += 1
    print(f"  경기 정비사업: {len({p.name[9:15] for p in folder.glob('gyeonggi_*')})}개 분기", flush=True)
    _incheon(folder)


INCHEON = "https://renewal.incheon.go.kr"


def incheon_posts(html: str) -> list[tuple[str, str]]:
    """인천 정비사업 새소식 목록 → [(글 번호, 기준월 'YYYYMM')]."""
    posts = [
        (i, re.search(r"정비사업\s*추진현황.*?(\d{4})\.\s*(\d{1,2})월", re.sub(r"<[^>]+>|\s+", " ", t)))
        for i, t in re.findall(r"ntt_id=(\d+)[^>]*>(.*?)</a>", html, flags=re.S)
    ]
    return [(i, f"{m[1]}{int(m[2]):02d}") for i, m in posts if m]


def _incheon(folder: Path) -> None:
    """인천 정비사업 월별 추진현황. 파일 이름의 날짜 = 글 올린 날."""
    agent, board = {"User-Agent": "Mozilla/5.0"}, f"{INCHEON}/ires/program/0000-0020-0037/program/board/"
    bbs, page, seen = "bbs_id=BBSMSTR_000000000001", 1, set()
    while True:
        html = get(f"{board}board.do?{bbs}&page={page}", headers=agent).text
        ids = set(re.findall(r"ntt_id=(\d+)", html))
        if not ids - seen:
            break  # 마지막 쪽 뒤에는 새 글이 없다
        seen |= ids
        for idx, month in incheon_posts(html):
            if any(folder.glob(f"incheon_{month}_*")):
                continue
            post = get(f"{board}board_inscr.do?ntt_id={idx}&{bbs}", headers=agent).text
            day = re.search(r"\d{4}[-.]\d\d[-.]\d\d", re.sub(r"<!--.*?-->", "", post[post.find("첨부파일") - 3000 :], flags=re.S))
            for file_id, sn, name in re.findall(r"fn_egov_downFile\('(\w+)','(\d+)'\)\"[^>]*>(.*?)</a>", post, flags=re.S):
                content = get(f"{INCHEON}/cmm/fms/FileDown.do?atchFileId={file_id}&fileSn={sn}", headers=agent).content
                (folder / f"incheon_{month}_{day[0].replace('.', '-') if day else '날짜모름'}_{sn}{Path(name.strip()).suffix.lower()}").write_bytes(content)
            time.sleep(1)
        page += 1
    print(f"  인천 정비사업: {len({p.name[8:14] for p in folder.glob('incheon_*')})}개 달", flush=True)


# ── data.go.kr 큰 파일 ────────────────────────────────────────────────────
def chunks(z: zipfile.ZipFile, member: zipfile.ZipInfo, cols: list[str]) -> Iterator[pd.DataFrame]:
    """전국 CSV를 나눠 읽는다. 해마다 글자 방식(UTF-8 · cp949)과 칸이 다르다 → 있는 칸만, 값은 글자 그대로."""
    with z.open(member) as f:
        head = f.read(1 << 16)
    try:
        head[: head.rfind(b"\n")].decode("utf-8")
        enc = "utf-8-sig"
    except UnicodeDecodeError:
        enc = "cp949"
    with z.open(member) as f:
        text = io.TextIOWrapper(f, encoding=enc, errors="replace", newline="")
        yield from pd.read_csv(text, dtype="string[pyarrow]", keep_default_na=False, chunksize=ROWS, usecols=lambda c: c.strip() in cols)


def _both(d: pd.DataFrame, col: str) -> pd.DataFrame:
    if missing := set(SIDO) - set(d[col].unique()):
        raise ValueError(f"파일에 {sorted(missing)} 행이 없음")
    return d.reset_index(drop=True)


STORE_COLS = [
    "상가업소번호", "상호명", "상권업종대분류코드", "상권업종중분류코드", "상권업종소분류코드", "상권업종소분류명",
    "시도명", "시군구코드", "시군구명", "법정동코드", "행정동명", "경도", "위도",
]  # fmt: skip


def education(path: Path) -> pd.DataFrame:
    """상가정보 한 분기 → 교육 업종(P1) 행 + 그 시도의 전체 업소 수 (서울 노트북 02c와 같은 고르기, 빠진 분기를 찾는 데 쓴다)."""
    out, total = [], dict.fromkeys(SIDO, 0)
    with zipfile.ZipFile(path, metadata_encoding="cp949") as z:
        csvs = [i for i in z.infolist() if i.filename.lower().endswith(".csv")]
        for i in [i for i in csvs if "경기" in i.filename or "인천" in i.filename] or csvs:
            for c in chunks(z, i, STORE_COLS):
                c = c[c["시도명"].isin(SIDO)]
                for s, n in c["시도명"].value_counts().items():
                    total[s] += int(n)
                out.append(c[c["상권업종대분류코드"].eq("P1")])
    d = _both(pd.concat(out), "시도명")
    return d.assign(시도업소수=d["시도명"].map(total).astype(int))


PRICE_COLS = [
    "기준연도", "기준월", "법정동코드", "도로명주소", "시도", "시군구", "읍면", "동리", "특수지코드", "본번", "부번", "특수지명", "단지명", "동명", "호명",
    "전용면적", "공시가격", "단지코드", "동코드", "호코드", "건축물대장PK", "(구)건축물대장PK",
]  # fmt: skip


def official_price(path: Path, year: int) -> pd.DataFrame:
    with zipfile.ZipFile(path, metadata_encoding="cp949") as z:
        csvs = [i for i in z.infolist() if i.filename.lower().endswith(".csv") and "샘플" not in i.filename]
        parts = [c[c["시도"].str.strip().isin(SIDO)] for c in chunks(z, max(csvs, key=lambda i: i.file_size), PRICE_COLS)]
    d = _both(pd.concat(parts), "시도")
    if (years := set(d["기준연도"].str.strip())) != {str(year)}:
        raise ValueError(f"기준연도 {sorted(years)} ≠ {year}")
    return d


def _patient(f: Callable, *a):
    """포털 접속이 끊기면 10분 쉬고 다시 (여섯 번까지)."""
    for i in range(6):
        try:
            return f(*a)
        except requests.RequestException as e:
            if i == 5:
                raise
            print(f"{pd.Timestamp.now():%m-%d %H:%M} {type(e).__name__} — 10분 뒤 이어서", flush=True)
            time.sleep(600)


def each_version(pk: str, folder: Path, name: Callable[[dict], str | None], take: Callable[[Path, dict], pd.DataFrame]) -> None:
    """버전마다 받기 → 고르기 → 저장 → 원본 지우기. name이 None인 버전은 받지 않는다."""
    d = datago.Dataset(pk)
    for v in _patient(d.versions):
        if (n := name(v)) is None or (out := folder / f"{n}.parquet").exists():
            continue
        path = _patient(d.download, v, folder)
        t = take(path, v)
        save(out, t)
        path.unlink()
        print(f"  {n}: {len(t):,}행", flush=True)
        time.sleep(3)


def academy(folder: Path, end: pd.Period) -> None:
    each_version("15083033", folder, lambda v: v["day"][:6] if (v["day"] or "") >= "20200101" else None, lambda p, v: education(p))


def _price_year(v: dict) -> str | None:
    """'…_20250626' · '…_10/29/2021' → 공시연도. 2019년 이전은 쓰지 않는다."""
    y = (v["day"] or v["name"].strip()[-4:])[:4]
    return y if y.isdigit() and 2020 <= int(y) <= 2100 else None


def price(folder: Path, end: pd.Period) -> None:
    each_version("3073746", folder, _price_year, lambda p, v: official_price(p, int(_price_year(v))))


OFFI_COLS = ["법정동코드", "번지", "호", "건물층구분코드", "상가건물층주소", "고시가격", "전용면적", "공유면적"]  # apt_core.officetel.read_price가 읽는 칸


def _tables(path: Path) -> Iterator[tuple[list[str], Iterator]]:
    """ZIP 안의 CSV · 엑셀 시트마다 (머리글, 줄). 2020년 판은 이름만 zip인 CSV 한 개다. 머리글의 '(원)' 같은 단위는 뗀다."""
    clean = lambda head: [re.sub(r"\(.*\)$", "", str(c).strip()).strip() for c in head]  # noqa: E731

    def text(raw: bytes):
        try:
            t = raw.decode("utf-8-sig")
        except UnicodeDecodeError:
            t = raw.decode("cp949")
        rows = csv.reader(io.StringIO(t))
        return clean(next(rows)), rows

    if not zipfile.is_zipfile(path):
        yield text(path.read_bytes())
        return
    with zipfile.ZipFile(path) as z:
        for name in z.namelist():
            if name.lower().endswith(".csv"):
                yield text(z.read(name))
            elif name.lower().endswith(".xlsx"):
                with z.open(name) as f:
                    for ws in openpyxl.load_workbook(f, read_only=True).worksheets:
                        rows = ws.iter_rows(values_only=True)
                        yield clean(next(rows)), rows


def officetel_price(path: Path, every_sido: bool = True) -> pd.DataFrame:
    """국세청 상업용건물 · 오피스텔 기준시가(전국 호별) → 경기 · 인천 오피스텔. 값은 글자 그대로."""
    out = []
    for head, rows in _tables(path):
        if "상가종류코드" not in head:  # 함께 든 코드표
            continue
        kind, dong, cols = head.index("상가종류코드"), head.index("법정동코드"), [head.index(c) for c in OFFI_COLS]
        out += [[str(r[c]) for c in cols] for r in rows if r and r[kind] == "오피스텔" and str(r[dong]).startswith(("28", "41"))]
    d = pd.DataFrame(out, columns=OFFI_COLS)
    if every_sido and (miss := [n for n, c in (("인천", "28"), ("경기", "41")) if not d["법정동코드"].str.startswith(c).any()]):
        raise ValueError(f"기준시가 파일에 {miss} 오피스텔이 없음")
    return d


def officetel(folder: Path, end: pd.Period) -> None:
    """2020년만 파일이 둘이다 (전국을 나눠 올림) → 둘째 파일은 '_2-1'로 따로 저장."""
    second = lambda v: "2-1" in v["original_file_name"]  # noqa: E731
    each_version(
        "3036455",
        folder,
        lambda v: v["day"] + ("_2-1" if second(v) else "") if (v["day"] or "") >= "20200101" else None,
        lambda p, v: officetel_price(p, every_sido=not second(v)),
    )


DEAL_COLS = {"aptSeq": "key", "aptNm": "name", "offiNm": "name", "roadNm": "road", "roadnm": "road", "roadNmBonbun": "no", "roadNmBubun": "sub"}


def road(d: pd.DataFrame) -> pd.Series:
    """도로명 + 건물 번호 (road · no · sub 칸)."""
    sub = d["sub"].astype("Int64")
    return d["road"] + " " + d["no"].astype("Int64").astype("string") + ("-" + sub.astype("string")).where(sub.gt(0), "")


def buildings(deals: Path) -> pd.DataFrame:
    """실거래에 나온 곳마다 한 줄 (가장 최근 거래의 이름 · 주소). 아파트 = 단지일련번호, 오피스텔은 번호가 없어 주소 + 이름."""
    out = []
    for kind in ("apt_rent", "apt_trade", "offi_rent", "offi_trade"):  # 뒤가 이긴다: 매매가 도로명 번호까지 나뉘어 있다
        files = sorted((deals / kind).glob("*.parquet"), key=lambda p: p.stem[-6:])
        d = pd.concat([x for p in files if len(x := pd.read_parquet(p))], ignore_index=True).rename(columns=DEAL_COLS)
        if "no" in d:
            d["road"] = road(d)
        if "key" not in d:
            d["key"] = d[["sggCd", "umdNm", "jibun", "name"]].fillna("").agg("|".join, axis=1)
        out.append(
            d.assign(kind=kind.split("_")[0]).reindex(columns=["key", "kind", "sggCd", "umdNm", "jibun", "name", "road"]).drop_duplicates("key", keep="last")
        )
    return pd.concat(out).drop_duplicates("key", keep="last").reset_index(drop=True)


def locate(b: dict) -> tuple[float | None, float | None, str]:
    """지번 → 도로명 → 이름. 거래와 같은 시군구 · 같은 동일 때만 쓴다 (이름이 같은 다른 동 건물이나 동 한가운데를 집지 않게).
    도로명은 건물 번호까지 맞으면 동이 달라도 쓴다."""
    lot = b["jibun"] if isinstance(b["jibun"], str) and re.fullmatch(r"산?\s?\d+(-\d+)?", b["jibun"]) else None
    for how, tail in (("지번", lot and f"{b['umdNm']} {lot}"), ("도로명", b["road"])):
        for x in places.kakao("address", f"{b['gu']} {tail}") if isinstance(tail, str) else []:
            a = x.get("address") or {}
            if x["address_type"] not in ("REGION_ADDR", "ROAD_ADDR") or a.get("b_code", "")[:5] != b["sggCd"]:
                continue
            if a["region_3depth_name"] == b["umdNm"]:
                return float(x["y"]), float(x["x"]), how
            if how == "도로명" and re.search(r" \d+(-\d+)?$", tail):  # 택지 개발로 동 경계가 바뀐 곳
                return float(x["y"]), float(x["x"]), "도로명(다른 동)"
    for x in places.kakao("keyword", f"{b['gu']} {b['umdNm']} {b['name']}") if isinstance(b["name"], str) else []:
        if f" {b['umdNm']}" in x["address_name"] and re.search("주거시설 > (아파트|오피스텔)", x["category_name"]):
            return float(x["y"]), float(x["x"]), "이름"
    return None, None, "실패"


def coords(folder: Path, end: pd.Period) -> None:
    path = folder / "coords.parquet"
    codes = lawd_codes()
    gu = codes[codes["법정동코드"].str.endswith("00000") & codes["폐지여부"].eq("존재")]
    b = buildings(folder.parent)
    b["gu"] = b["sggCd"].map(dict(zip(gu["법정동코드"].str[:5], gu["법정동명"], strict=True)))
    if b["gu"].isna().any():
        raise ValueError(f"이름을 모르는 시군구: {sorted(b.loc[b['gu'].isna(), 'sggCd'].unique())}")
    done = pd.read_parquet(path).query("how != '실패'") if path.exists() else pd.DataFrame(columns=["key"])
    rows, todo = done.to_dict("records"), b[~b["key"].isin(done["key"])].to_dict("records")
    print(f"  전체 {len(b):,}곳, 물을 곳 {len(todo):,}", flush=True)
    for i, x in enumerate(todo, 1):
        lat, lon, how = locate(x)
        rows.append({**x, "lat": lat, "lon": lon, "how": how})
        if i % 500 == 0 or i == len(todo):
            save(path, pd.DataFrame(rows))
            print(f"  {i:,}/{len(todo):,}", flush=True)
    print(f"  좌표: {pd.Series([r['how'] for r in rows]).value_counts().to_dict()}", flush=True)


def school_districts() -> list[str]:
    """지금 시군구와 없어진 시군구(옛 화성시 · 부천시 · 인천 서구)의 5자리 코드. 겹치는 학교는 schools가 하나로 줄인다."""
    codes = lawd_codes()
    return sorted({c[:5] for c in [*towns(codes), *towns(codes, closed=True)]})


def schools(folder: Path, end: pd.Period) -> None:
    def ask(kind: str, area: str, level: str, **year) -> list[dict]:
        params = {"apiKey": key("SCHOOLINFO_API_KEY"), "apiType": kind, "sidoCode": area[:2], "sggCode": area, "schulKndCode": level, **year}
        body = get("https://www.schoolinfo.go.kr/openApi.do", params).json()
        if body.get("resultCode") != "success" and "존재하지 않습니다" not in str(body.get("resultMsg")):
            raise RuntimeError(f"학교알리미 {area}: {body.get('resultMsg')}")
        time.sleep(0.1)
        return body.get("list") or []

    areas, levels = school_districts(), ["02", "03", "04"]  # 초 · 중 · 고
    basic = pd.DataFrame([r for a in areas for v in levels for r in ask("0", a, v)]).drop_duplicates("SCHUL_CODE")
    save(folder / "basic.parquet", basic)
    size = pd.concat(
        [pd.DataFrame([r for a in areas for v in levels for r in ask("09", a, v, pbanYr=str(y))]).assign(기준연도=y) for y in range(2024, end.year + 1)]
    )
    size = size.drop_duplicates(["기준연도", "SCHUL_CODE"]).reset_index(drop=True)
    save(folder / "size.parquet", size)
    print(f"  학교 {len(basic):,}곳, 해마다 학생 수 {size['기준연도'].value_counts().sort_index().to_dict()}", flush=True)


def school_coords(folder: Path, end: pd.Period) -> None:
    """학교 도로명주소 → 좌표. 학교알리미 좌표는 일부가 틀려(구리 인창중이 16km 밖, 향남 하길초의 경도 922) 주소로 다시 찾는다."""
    place = folder.parent / "schools"
    d = pd.read_parquet(place / "basic.parquet", columns=["SCHUL_CODE", "SCHUL_RDNMA"])
    full = d["SCHUL_RDNMA"].str.contains(r" \d+(?:-\d+)?$", na=False)
    with ThreadPoolExecutor(8) as pool:  # 하나씩 물으면 3천 곳에 10분이 넘는다
        found = list(pool.map(lambda a: places._kakao("address", a) if a else (None, None), d["SCHUL_RDNMA"].where(full, None)))
    save(place / "coords.parquet", d.assign(lat=[f[0] for f in found], lon=[f[1] for f in found]).astype({"lat": float, "lon": float}))
    print(f"  학교 좌표 {sum(f[0] is not None for f in found):,}/{len(d):,}", flush=True)


SOURCES = {
    "kosis": kosis,
    "workers": workers,
    "rone": rone,
    "applyhome": applyhome,
    "stores": stores,
    "molit": molit,
    "jeongbi": jeongbi,
    "academy": academy,
    "price": price,
    "officetel": officetel,
    "coords": coords,
    "schools": schools,
    "school_coords": school_coords,
}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("sources", nargs="+", choices=SOURCES)
    ap.add_argument("--month", required=True, help="YYYY-MM: 저장 폴더")
    a = ap.parse_args()
    for name in a.sources:
        folder = SNAPSHOTS / "capital" / a.month / name
        folder.mkdir(parents=True, exist_ok=True)
        SOURCES[name](folder, pd.Period(a.month) - 1)
        print(f"{name} 끝", flush=True)


if __name__ == "__main__":
    main()
