"""국토부 엑셀(전국)에서 경기 · 인천 줄 뽑기 — 노트북 03이 읽는 표 두 개를 만든다 (다시 돌리면 없는 것만).

    python notebook/capital_apartment/supply_files.py

- 미분양 월별 파일(unsold_YYYYMM.xlsx) → 시군구 × 월. 규칙은 서울(`apt_core.features.supply.parse_unsold`)과 같다: '시군구별' 시트의 마지막 열이 그달 값,
  그 열이 통째로 비었으면 다음 달 파일의 끝에서 두 번째 열. 시도 계 = 시군구 합이 아니면 멈춘다
- 주택건설실적 월별 파일(인허가 · 준공) → 시도 × 월 아파트 호수 (처음 발표한 값)
한 파일 여는 데 10초 넘게 걸려 파일마다 나눠 동시에 읽는다.
"""

import re
import zipfile
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import pandas as pd
from jegap_pipeline.collect import ROOT
from jegap_pipeline.collect import capital_weekly as W

EXT, SNAP = ROOT / "data" / "external", ROOT / "data" / "snapshots" / "capital" / "2026-12"
OUT = SNAP / "features"
START = "2020-12"


def unsold_file(path: Path) -> tuple[str, pd.DataFrame]:
    ym = re.search(r"unsold_(\d{6})", path.name).group(1)
    return f"{ym[:4]}-{ym[4:]}", W.unsold_month(path)


def unsold() -> pd.DataFrame:
    files = {p.stem[-6:]: p for p in [*(EXT / "unsold_raw").glob("unsold_*.xlsx"), *(SNAP / "molit").glob("unsold_*.xlsx")]}
    files = [p for ym, p in sorted(files.items()) if ym >= START.replace("-", "")]
    with ProcessPoolExecutor(5) as pool:
        t = W.unsold_table(dict(pool.map(unsold_file, files)))
    for c in ("미분양", "준공후미분양"):
        total = t[t["구"].eq("계")].set_index(["ref_month", "시도"])[c]
        part = t[t["구"].ne("계")].groupby(["ref_month", "시도"])[c].sum()
        if len(bad := total[total.ne(part.reindex(total.index))]):
            print(f"[확인] {c}: 시도 계 ≠ 시군구 합 {len(bad)}개", bad.head(5).to_dict(), part.reindex(bad.index).head(5).to_dict())
    return t


def official_file(job: tuple) -> list[tuple]:
    kind, ym, content = job
    return W.official_month(kind, f"{ym[:4]}-{ym[4:]}", content)


def official() -> pd.DataFrame:
    jobs = {}
    for name, kind in (("permit", "인허가"), ("completion", "준공")):
        for z in sorted((EXT / "supply_official").glob(f"molit_{name}_zip_*.zip")):
            with zipfile.ZipFile(z) as f:
                for i in f.infolist():
                    title = i.filename if i.flag_bits & 0x800 else i.filename.encode("cp437").decode("cp949")
                    if m := re.search(r"(\d{2})년[\s_]*(\d{2})월", title):
                        jobs[kind, f"20{m.group(1)}{m.group(2)}"] = f.read(i)
        for p in [*(EXT / "supply_official").glob(f"molit_{name}_2026??.xls"), *(SNAP / "molit").glob(f"{name}_*.xls")]:
            jobs[kind, p.stem[-6:]] = p.read_bytes()
    with ProcessPoolExecutor(5) as pool:
        rows = [r for part in pool.map(official_file, [(k, ym, c) for (k, ym), c in sorted(jobs.items())]) for r in part]
    return pd.DataFrame(rows, columns=["시도", "kind", "ref_month", "apartment", "total"])


if __name__ == "__main__":
    OUT.mkdir(exist_ok=True)
    for name, make in (("supply_official", official), ("unsold", unsold)):
        if not (path := OUT / f"{name}.parquet").exists():
            t = make()
            t.to_parquet(path, index=False)
            print(name, len(t), "행", t["ref_month"].min(), "~", t["ref_month"].max())
