"""공급: 국토부 미분양 · 주택건설 인허가 / 준공 실적(통계누리 첨부 엑셀), 청약홈 분양공고(data.go.kr).

- 미분양 · 실적은 노트북 04b · 04c를 옮긴 것. 지금 표에 없는 달만 받아 덧붙인다 (지난 달은 그때 공표값 그대로 — 2-1 '그때 공표된 값').
  미분양 파싱은 apt_core.features.supply.parse_unsold (원본 대조 기록 R13이 지키는 함수).
- 청약홈은 04f 그대로 (공고 전체를 다시 받는 스냅숏, 파일 이름 = 수집일).
"""

from __future__ import annotations

import io
import re
import time
import zipfile
from datetime import date
from pathlib import Path
from urllib.parse import quote, urlencode

import pandas as pd
import xlrd
from apt_core.features import supply as sp

from jegap_pipeline.collect import EXT, PROC, get, key

MOLIT = "https://stat.molit.go.kr"
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0 Safari/537.36"
DELAY = 2.0  # 통계누리 요청 사이 지연(초)


def _attachments(meta_url: str) -> list[str]:
    return re.findall(r"downFile\('([^']+)'", get(meta_url, headers={"User-Agent": UA}).text)


def _download(name: str, referer: str) -> bytes | None:
    """첨부 파일. 없는 파일이면 None (서버가 HTML 안내 페이지를 돌려준다)."""
    time.sleep(DELAY)
    q = urlencode({"oFileName": name, "rFileName": name, "midpath": "/stat_file/"}, quote_via=quote)
    c = get(f"{MOLIT}/portal/common/downLoadFile.do?{q}", headers={"User-Agent": UA, "Referer": referer}, timeout=300).content
    return c if c.startswith((b"PK", b"\xd0\xcf\x11\xe0")) else None  # xlsx · zip / xls(OLE2)


# ── 미분양 (04b) ──────────────────────────────────────────────────────────
UNSOLD_META = f"{MOLIT}/portal/cate/statMetaView.do?hRsId=32&hFormId=2082"
UNSOLD = PROC / "supply" / "unsold_seoul_gu_monthly.parquet"


def unsold_file(atts: list[str], ref: pd.Period, meta: str) -> tuple[str, bytes] | None:
    """그달 전국 파일 (확장자, 내용). 공표 전이면 None."""
    cands = [a for a in atts if (m := re.search(r"\((\d{4})년\s*(\d{1,2})월말\)", a)) and (int(m[1]), int(m[2])) == (ref.year, ref.month)]
    name = f"미분양주택현황({ref.year}년{ref.month}월말)_통계누리.xlsx"
    if not cands or not (content := _download(name if name in cands else cands[0], meta)):
        return None
    return ".xlsx", content


def unsold(snap: Path, end: pd.Period) -> None:
    have = pd.read_parquet(snap / UNSOLD)
    last = pd.Period(have["ref_month"].max(), "M")
    atts, raw = _attachments(UNSOLD_META), snap / "raw" / "unsold"
    raw.mkdir(parents=True, exist_ok=True)
    paths = []
    for ref in pd.period_range(last + 1, end, freq="M"):
        if (got := unsold_file(atts, ref, UNSOLD_META)) is None:
            break  # 아직 공표 전 — 이후 달도 없다
        (path := raw / f"unsold_{ref.strftime('%Y%m')}.xlsx").write_bytes(got[1])
        paths.append(path)
    if paths:
        new = sp.parse_unsold(paths)
        pd.concat([have, new[have.columns]], ignore_index=True).to_parquet(snap / UNSOLD, index=False)
    print(f"  미분양: {last} → {pd.read_parquet(snap / UNSOLD)['ref_month'].max()}", flush=True)


# ── 인허가 · 준공 실적 (04c) ───────────────────────────────────────────────
OFFICIAL = EXT / "supply_official" / "molit_seoul_permit_completion.csv"
OFFICIAL_META = {
    "permit": ("인허가", f"{MOLIT}/portal/cate/statMetaView.do?hRsId=31&hFormId=1948"),
    "completion": ("준공", f"{MOLIT}/portal/cate/statMetaView.do?hRsId=468&hFormId=5373"),
}


def _norm(v) -> str:
    return re.sub(r"[\s\xa0]+", "", str(v)) if v is not None else ""


def _num(v):
    try:
        return int(round(float(v)))
    except (TypeError, ValueError):
        return None


def parse_reference_sheet(book, region: str = "서울") -> dict:
    """'참고1 주택유형별 대분류' 시트의 한 시도(region) 블록별 (제목 날짜, 계, 아파트): ytd · prev_ytd · month (04c 그대로)."""
    sheet = next(s for s in book.sheets() if "대분류" in s.name)
    rows = [sheet.row_values(r) for r in range(sheet.nrows)]
    hdr_r = next(r for r, row in enumerate(rows) if {"구분", "아파트"} <= set(map(_norm, row)))
    hdr = [_norm(v) for v in rows[hdr_r]]
    starts = [c for c, v in enumerate(hdr) if v == "구분"]
    result = {}
    for i, c0 in enumerate(starts):
        c1 = starts[i + 1] if i + 1 < len(starts) else len(hdr)
        label = "".join(_norm(rows[r][c]) for r in range(max(0, hdr_r - 3), hdr_r) for c in range(c0, c1))
        dm = re.search(r"(\d{4})년(\d{1,2})월?말", label)
        ym = (int(dm.group(1)), int(dm.group(2))) if dm else None
        c_tot = next(c for c in range(c0, c1) if hdr[c] == "계")
        c_apt = next(c for c in range(c0, c1) if hdr[c] == "아파트")
        mine = next(row for row in rows[hdr_r + 1 :] if _norm(row[c0]) == region)
        key_ = "month" if "월계" in label else ("ytd" if "ytd" not in result else "prev_ytd")
        result[key_] = (ym, _num(mine[c_tot]), _num(mine[c_apt]))
    return result


def _check_month(ref: dict, ym: tuple[int, int], name: str) -> None:
    """같은 파일 안에서 월계 = 당월 누계 - 전월 누계 (1월은 월계 = 누계). 04c처럼 경고만 (원본에 전월 누계 블록이 빠진 달이 있었다)."""
    for i in (1, 2):
        ytd, month, prev = ref["ytd"][i], ref["month"][i], ref.get("prev_ytd", (None, None, None))[i]
        expect = ytd if ym[1] == 1 else (ytd - prev if prev is not None else month)
        if month != expect:
            print(f"  [경고] {name}: 월계 {month} ≠ 누계차 {expect} ({'계' if i == 1 else '아파트'})")


def month_file(atts: list[str], ref: pd.Period, meta: str) -> tuple[str, bytes] | None:
    """그달 실적 파일 (확장자, 내용). 해가 바뀌면 지난해 월별 첨부는 없어지고 연도 zip 안에만 있다. 공표 전이면 None."""
    month = re.compile(rf"^{ref.year % 100:02d}년[\s_]*{ref.month:02d}월.*\.xlsx?$")
    if hit := next((a for a in atts if month.match(a)), None):
        content = _download(hit, meta)
        return (Path(hit).suffix.lower(), content) if content else None
    yearly = next((a for a in atts if a.startswith(f"{ref.year}년") and a.endswith(".zip")), None)
    if yearly is None or not (content := _download(yearly, meta)):
        return None
    with zipfile.ZipFile(io.BytesIO(content)) as z:
        names = {(i.filename if i.flag_bits & 0x800 else i.filename.encode("cp437").decode("cp949", "replace")): i for i in z.infolist()}
        found = sorted((n for n in names if month.match(n)), key=lambda n: "(수정)" not in n)  # 04c처럼 수정본 먼저
        return (Path(found[0]).suffix.lower(), z.read(names[found[0]])) if found else None


def official(snap: Path, end: pd.Period) -> None:
    """지금 표에 없는 달의 월별 파일(첨부 이름 'YY년 MM월 …')을 받아 monthly_file 행을 덧붙이고 latest_file_ytd를 바꾼다."""
    t = pd.read_csv(snap / OFFICIAL, encoding="utf-8-sig")
    raw = snap / "raw" / "supply_official"
    raw.mkdir(parents=True, exist_ok=True)
    for kind, (label, meta) in OFFICIAL_META.items():
        mf = t[t["kind"].eq(label) & t["basis"].eq("monthly_file")]
        last = pd.Period(f"{int(mf['year'].max())}-{int(mf.loc[mf['year'].eq(mf['year'].max()), 'month'].max())}", "M")
        atts, new = _attachments(meta), []
        for ref in pd.period_range(last + 1, end, freq="M"):
            if (got := month_file(atts, ref, meta)) is None:
                break
            suffix, content = got
            path = raw / f"molit_{kind}_{ref.strftime('%Y%m')}{suffix}"
            path.write_bytes(content)
            ref_sheet = parse_reference_sheet(xlrd.open_workbook(file_contents=content))
            _check_month(ref_sheet, (ref.year, ref.month), path.name)
            new.append((ref, ref_sheet, path.name))
        if new:
            rows = [[label, r.year, r.month, s["month"][1], s["month"][2], n, "monthly_file"] for r, s, n in new]
            r, s, n = new[-1]
            t = t[~(t["kind"].eq(label) & t["basis"].eq("latest_file_ytd"))]
            rows.append([label, r.year, r.month, s["ytd"][1], s["ytd"][2], n, "latest_file_ytd"])
            t = pd.concat([t, pd.DataFrame(rows, columns=t.columns)], ignore_index=True)
        print(f"  실적 {label}: {last} → {new[-1][0] if new else last}", flush=True)
    order = {"dec_file_ytd": 0, "latest_file_ytd": 1, "timeseries_type": 2, "monthly_file": 3, "timeseries_month_region": 4}
    t = t.assign(_k=t["kind"].ne("인허가"), _m=t["month"].fillna(0), _o=t["basis"].map(order)).sort_values(["_k", "year", "_m", "_o"], kind="stable")
    t = t.drop(columns=["_k", "_m", "_o"]).astype({"month": "Int64", "apartment": "Int64"})
    t.to_csv(snap / OFFICIAL, index=False, encoding="utf-8-sig")


# ── 청약홈 분양공고 (04f) ─────────────────────────────────────────────────
APPLYHOME = "https://api.odcloud.kr/api/ApplyhomeInfoDetailSvc/v1/getAPTLttotPblancDetail"


def announcements(area: str) -> list[dict]:
    """그 지역 분양공고 전부."""
    k, per, rows = key("DATA_GO_KR_API_KEY"), 500, []
    params = {"serviceKey": k, "perPage": per, "returnType": "JSON", "cond[SUBSCRPT_AREA_CODE_NM::EQ]": area}
    first = get(APPLYHOME, {**params, "page": 1}, headers={"User-Agent": "Mozilla/5.0"}).json()
    total, rows = int(first["matchCount"]), list(first["data"])
    for page in range(2, (total + per - 1) // per + 1):
        rows += get(APPLYHOME, {**params, "page": page}, headers={"User-Agent": "Mozilla/5.0"}).json()["data"]
        time.sleep(0.3)
    if len(rows) != total:
        raise ValueError(f"청약홈 {len(rows)}행 ≠ matchCount {total}")
    return rows


def applyhome(snap: Path) -> None:
    rows = announcements("서울")
    stamp = date.today().strftime("%Y%m%d")
    out = snap / EXT / "applyhome"
    for old in out.glob("apt_announcements_seoul_*.parquet"):  # 한 수집 폴더에는 그날 스냅숏 하나만
        old.unlink()
    d = pd.DataFrame(rows).astype(str).assign(snapshot_date=stamp)
    d.to_parquet(out / f"apt_announcements_seoul_{stamp}.parquet", index=False)
    print(f"  청약홈: {len(d)}건, 공고일 ~{d['RCRIT_PBLANC_DE'].max()}", flush=True)
