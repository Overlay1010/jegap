"""경기 · 인천의 서비스용 수집 (collect --kind capital · capital_officetel).
아파트는 apt_core.capital.read(snap / RAW, snap)이, 오피스텔은 apt_core.capital_officetel.read가 읽는다.

- 거래: 그달 첫 실행은 전체 달, 다음 주부터는 최근 13개월만 다시 받는다 (refresh.forget_weekly가 그 파일을 지운다).
  해제 신고의 99%가 계약 뒤 1년 안에 온다 (2020 ~ 2026 해제 61,312건, 2026-12-29). 나머지는 다음 달 첫 실행이 바로잡는다
- 새 단지: 중간 표(data/capital/complex)에 없는 단지만 좌표(카카오) · 건축물대장(지번으로) · 면적 구성(mix_lot)을 채운다.
  공시가격은 표에 지번이 있으면 저절로 붙는다
- 공급: 미분양 · 인허가와 준공 실적은 표의 마지막 달 다음부터 공표된 달까지 덧붙인다 (서울 supply와 같은 규칙)
- 오피스텔: 2021년부터 받고(그 앞은 data/capital/offi_past) 새 건물은 좌표만 채운다. 기준시가는 1년에 한 번 service_tables.py로
- 인구 · 지수 · 분양공고는 capital_inputs의 함수를 그대로 쓴다
"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq
import xlrd
from apt_core import capital as model
from apt_core import capital_officetel
from apt_core.features import complex as cx
from apt_core.officetel import KEYS

from jegap_pipeline.collect import capital, supply
from jegap_pipeline.collect.capital_inputs import locate, road

RAW, TABLES = Path("data/capital_raw"), Path("data/capital")
RECENT = 13  # 매주 다시 받는 달 수 (이달 포함)
REGISTER = {  # 대장: cx.attributes가 읽는 칸
    "title": ["hhldCnt", "grndFlrCnt", "ugrndFlrCnt", "rideUseElvtCnt", "emgenUseElvtCnt", "vlRat", "bcRat", "useAprDay"],
    "recap": ["hhldCnt", "totPkngCnt", "vlRat", "bcRat", "mainBldCnt"],
}


# ---------------- 거래 · 전월세 ----------------
def districts(snap: Path) -> list[str]:
    """거래를 물을 시군구 코드. 구가 있는 시(수원시 등)는 구 코드로만 거래가 나온다."""
    g = pd.read_parquet(snap / TABLES / "gu.parquet").query("있음")
    return sorted(c[:5] for c, n in zip(g["법정동코드"], g["이름"], strict=True) if not g["이름"].str.startswith(n + " ").any())


def deals(snap: Path, kind: str, end: pd.Period) -> None:
    """시군구 × 월 파일 (있으면 건너뜀) → 다 받았으면 한 파일로."""
    folder = snap / RAW / kind
    folder.mkdir(parents=True, exist_ok=True)
    jobs = capital.deal_jobs(kind, districts(snap), str(end + 1))
    if kind.startswith("offi"):
        jobs = [j for j in jobs if j[-6:] >= capital_officetel.SINCE.replace("-", "")]
    todo = [j for j in jobs if not (folder / f"{j}.parquet").exists()]
    failed: list[str] = []
    stop = False

    def one(job: str) -> None:
        nonlocal stop
        if stop:
            return
        try:
            capital.deals(kind, job, folder)
        except capital.DailyLimit:
            stop = True
        except RuntimeError as e:
            failed.append(f"{job}: {e}")

    with ThreadPoolExecutor(4) as pool:
        list(pool.map(one, todo))
    if stop:
        left = sum(not (folder / f"{j}.parquet").exists() for j in jobs)
        raise RuntimeError(f"{kind}: 국토부 하루 한도 — {left:,}개 남음, 내일 다시 실행하면 이어서 받습니다")
    if failed:
        raise RuntimeError(f"{kind} 실패 {len(failed)}건 (다시 실행하면 이어 받음): {failed[:3]}")
    count = merge([folder / f"{j}.parquet" for j in jobs], snap / RAW / "merged" / f"{kind}.parquet")
    if empty := sorted(g for g in _expected(snap, kind) if not count.get(g)):
        (snap / RAW / "merged" / f"{kind}.parquet").unlink()
        raise ValueError(f"{kind}: 거래가 하나도 없는 시군구 {empty} — 행정구역이 바뀌었으면 data/capital 갱신")
    print(f"  {kind}: 새로 받은 달 {len(todo):,}개, {sum(count.values()):,}행", flush=True)


def _expected(snap: Path, kind: str) -> set[str]:
    """거래가 있어야 하는 시군구. 옹진군(아파트) · 연천군(오피스텔)처럼 원래 거래가 없는 곳은 뺀다."""
    if kind.startswith("apt"):
        return set(pd.read_parquet(snap / TABLES / "complex.parquet", columns=["lot"])["lot"].str[:5])
    n = pd.read_parquet(snap / TABLES / "offi_past.parquet", columns=["건물"])["건물"].str[:5].value_counts()
    return set(n.index[n.ge(30)])


def merge(files: list[Path], out: Path) -> dict[str, int]:
    """파일을 하나씩 이어 쓴다 (전월세 270만 줄을 한꺼번에 들지 않게). 반환: 시군구마다 줄 수."""
    names = sorted({c for p in files for c in pq.read_schema(p).names})
    schema = pa.schema([(c, pa.string()) for c in names])
    count = dict.fromkeys((p.stem[:5] for p in files), 0)
    out.parent.mkdir(parents=True, exist_ok=True)
    part = out.with_suffix(".part")
    with pq.ParquetWriter(part, schema) as w:
        for p in files:
            d = pd.read_parquet(p)
            if len(d):
                w.write_table(pa.Table.from_pandas(d.reindex(columns=names).astype("string"), schema=schema, preserve_index=False))
                count[p.stem[:5]] += len(d)
    part.replace(out)
    return count


def forget_recent(snap: Path, kind: str) -> None:
    """최근 달 거래를 다음 실행에서 다시 받게 한다."""
    since = (pd.Period(snap.name[:7], "M") - (RECENT - 1)).strftime("%Y%m")
    for p in (snap / RAW / kind).glob("*.parquet"):
        if p.stem[-6:] >= since:
            p.unlink()


# ---------------- 새 단지 ----------------
def complexes(snap: Path) -> None:
    path = snap / TABLES / "complex.parquet"
    have = pd.read_parquet(path)
    t = pd.read_parquet(snap / RAW / "merged" / "apt_trade.parquet")
    t = t[t["cdealType"].ne("O").fillna(True)]
    t = t.assign(day=pd.to_datetime(t["dealYear"] + "-" + t["dealMonth"] + "-" + t["dealDay"]))
    t = t[t["day"].ge(model.TRADES_FROM) & ~t["aptSeq"].isin(have["단지일련번호"])].sort_values("day", kind="stable")
    new = t.drop_duplicates("aptSeq", keep="last").rename(columns={"aptNm": "name", "roadNm": "road", "roadNmBonbun": "no", "roadNmBubun": "sub"})
    if new.empty:
        print("  새 단지 없음", flush=True)
        return
    new = new.assign(
        gu=new["sggCd"].map(_names(snap)),
        road=road(new),
        lot=new["sggCd"] + new["umdCd"] + new["bonbun"].str.zfill(4) + new["bubun"].str.zfill(4),
    )
    one = pd.DataFrame({"단지일련번호": new["aptSeq"].astype(str).to_numpy(), "lot": new["lot"].astype(str).to_numpy()})
    found = [locate(x) for x in new.to_dict("records")]
    one["위도"], one["경도"] = [f[0] for f in found], [f[1] for f in found]
    one = one.astype({"위도": float, "경도": float})
    got = {kind: pd.concat([_register(kind, lot) for lot in one["lot"].unique()], ignore_index=True) for kind in REGISTER}
    one = one.merge(cx.attributes(one, got["title"], got["recap"])[["단지일련번호", *cx.ATTR_COLUMNS]], on="단지일련번호", validate="one_to_one")
    one = one.merge(pd.read_parquet(snap / TABLES / "mix_lot.parquet"), on="lot", how="left", validate="many_to_one")
    columns = [*have.columns, *[c for c in one if c not in have]]
    table = pd.concat([have, one], ignore_index=True)[columns]
    capital.save(path, table.astype({c: float for c in columns if c not in ("단지일련번호", "lot")}))
    blank = {n: int(one[c].isna().sum()) for n, c in {"좌표": "위도", "대장": "세대수", "면적 구성": "전용_중위"}.items()}
    print(f"  새 단지 {len(one)}곳, 못 채운 곳 {blank}: {new['name'].tolist()[:8]}", flush=True)


def _names(snap: Path) -> dict[str, str]:
    g = pd.read_parquet(snap / TABLES / "gu.parquet").query("있음")
    return dict(zip(g["법정동코드"].str[:5], g["이름"], strict=True))


def offi_geocode(snap: Path) -> None:
    """매매에 새로 나온 오피스텔 건물의 좌표. 못 찾은 건물은 빈칸으로 남겨 지도에서 빠지고, 다시 묻지 않는다."""
    path = snap / TABLES / "offi_coords.parquet"
    have = pd.read_parquet(path)
    t = pd.read_parquet(snap / RAW / "merged" / "offi_trade.parquet", columns=KEYS).fillna("").drop_duplicates()
    new = t[~pd.MultiIndex.from_frame(t).isin(pd.MultiIndex.from_frame(have[KEYS]))]
    found = [locate(x) for x in new.assign(gu=new["sggCd"].map(_names(snap)), road=None, name=new["offiNm"]).to_dict("records")]
    if found:
        new = new.assign(위도=[f[0] for f in found], 경도=[f[1] for f in found]).astype({"위도": float, "경도": float})
        capital.save(path, pd.concat([have, new], ignore_index=True))
    print(f"  오피스텔 좌표: 새 건물 {len(found)}곳 {pd.Series([f[2] for f in found], dtype=object).value_counts().to_dict()}", flush=True)


def _register(kind: str, lot: str) -> pd.DataFrame:
    """그 지번의 건축물대장."""
    where = {"sigunguCd": lot[:5], "bjdongCd": lot[5:10], "bun": lot[10:14], "ji": lot[14:]}
    return (
        pd.DataFrame(capital.pages(capital.TOWN_APIS[kind], where, 100))
        .reindex(columns=["sigunguCd", "bjdongCd", "bun", "ji", *REGISTER[kind], *cx._PARK])
        .astype(str)
    )


# ---------------- 공급 ----------------
def _sheet(sheet: pd.DataFrame, columns: list[int]) -> pd.DataFrame:
    d = sheet.copy()
    d["시도"] = d[0].ffill().astype(str).str.replace(" ", "").str.extract("(경기|인천)")[0]
    d = d[d["시도"].notna() & d[1].notna()]
    out = d[["시도"]].assign(구=d[1].astype(str).str.replace(" ", ""))
    for i, c in enumerate(columns):
        out[i] = d[c].to_numpy()
    return out


def number(s: pd.Series) -> pd.Series:
    return pd.to_numeric(s.astype(str).str.strip().replace({"-": "0", "nan": "0", "": "0", "None": "0"}), errors="coerce")


def unsold_month(path: Path) -> pd.DataFrame:
    """미분양 전국 엑셀 → 경기 · 인천 시군구. '시군구별' 시트의 마지막 열이 그달, 그 앞이 앞달 값이다."""
    book = pd.ExcelFile(path)
    sheet = pd.read_excel(book, "시군구별★", header=None)
    d = _sheet(sheet, [sheet.columns[-1], sheet.columns[-2]]).rename(columns={0: "이달", 1: "앞달"})
    done = _sheet(pd.read_excel(book, "공사완료후★", header=None), [2]).rename(columns={0: "준공후미분양"})
    return d.merge(done, on=["시도", "구"], how="outer")


def unsold_table(got: dict[str, pd.DataFrame]) -> pd.DataFrame:
    """{기준월: unsold_month} → 표. 그달 열이 통째로 비었으면 다음 달 파일의 '앞달' 값을, 다음 달 파일이 아직 없으면 그달부터 넣지 않는다."""
    out = []
    for ym, d in sorted(got.items()):
        value = d["이달"]
        if value.isna().all():
            if (later := str(pd.Period(ym, "M") + 1)) not in got:
                break
            value = d[["시도", "구"]].merge(got[later][["시도", "구", "앞달"]], how="left")["앞달"]
        out.append(pd.DataFrame({"ref_month": ym, "시도": d["시도"], "구": d["구"], "미분양": number(value), "준공후미분양": number(d["준공후미분양"])}))
    return pd.concat(out, ignore_index=True) if out else pd.DataFrame(columns=["ref_month", "시도", "구", "미분양", "준공후미분양"])


def official_month(kind: str, ref_month: str, content: bytes) -> list[tuple]:
    """주택건설실적 월별 엑셀 → (시도, 인허가 | 준공, 기준월, 아파트, 전체)."""
    book = xlrd.open_workbook(file_contents=content)
    months = {sido: supply.parse_reference_sheet(book, sido)["month"] for sido in ("경기", "인천")}
    return [(sido, kind, ref_month, m[2], m[1]) for sido, m in months.items()]


def supplies(snap: Path, end: pd.Period) -> None:
    folder, raw = snap / TABLES, snap / "raw" / "capital_supply"
    raw.mkdir(parents=True, exist_ok=True)

    def after(last: str, fetch, meta: str):
        atts = supply._attachments(meta)
        for ref in pd.period_range(pd.Period(last, "M") + 1, end, freq="M"):
            if (f := fetch(atts, ref, meta)) is None:
                return  # 아직 공표 전
            yield ref, f

    have, got = pd.read_parquet(folder / "unsold.parquet"), {}
    for ref, (ext, content) in after(have["ref_month"].max(), supply.unsold_file, supply.UNSOLD_META):
        (path := raw / f"unsold_{ref.strftime('%Y%m')}{ext}").write_bytes(content)
        got[str(ref)] = unsold_month(path)
    new = unsold_table(got)
    for c in ("미분양", "준공후미분양"):  # 시도 계 = 시군구 합
        total = new[new["구"].eq("계")].groupby(["ref_month", "시도"])[c].sum()
        part = new[new["구"].ne("계")].groupby(["ref_month", "시도"])[c].sum().reindex(total.index)
        if (bad := total.ne(part)).any():
            print(f"  [경고] {c}: 시도 계 ≠ 시군구 합 {total[bad].to_dict()}", flush=True)
    if len(new):
        capital.save(folder / "unsold.parquet", pd.concat([have, new], ignore_index=True))
    print(f"  미분양: {have['ref_month'].max()} → {max([have['ref_month'].max(), *new['ref_month']])}", flush=True)

    have, rows = pd.read_parquet(folder / "supply_official.parquet"), []
    for label, meta in supply.OFFICIAL_META.values():
        last = have.loc[have["kind"].eq(label), "ref_month"].max()
        mine = [r for ref, (_, content) in after(last, supply.month_file, meta) for r in official_month(label, str(ref), content)]
        rows += mine
        print(f"  실적 {label}: {last} → {max([last, *[r[2] for r in mine]])}", flush=True)
    if rows:
        capital.save(folder / "supply_official.parquet", pd.concat([have, pd.DataFrame(rows, columns=have.columns)], ignore_index=True))
