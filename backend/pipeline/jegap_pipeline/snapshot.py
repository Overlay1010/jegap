"""지금 상태만 주는 서울 자료를 매달 한 벌씩 보관 (차트의 snapshot CronJob, 설계 2-2 `snapshot-monthly`). 지나간 달은 다시 못 받는다.

- work/snapshots/<달>/<자료>.tar.gz + .json(지문 · 건수 · 받은 날). tar 속은 받은 단위 그대로: 법정동마다 parquet, K-apt 단지마다 json,
  정비사업(분기) · 학구도(반기)는 원본 파일.
  서버의 매일 백업(backup.sh)이 백업 저장소로 올린다
- 건축물대장 · 인허가는 그달 판이 늦게 올라온다(1일에는 지난달 판) → 20일부터 28일까지 매일 깨어 못 받은 것만 받고,
  지난번과 똑같으면 버리고 다음 날 다시 받는다. 다 받았으면 바로 끝난다
- 서버가 꺼져 있어 20일 전에 늦게 돌면 지난달 몫으로 친다
- 중간에 끊기면 다음 실행이 이어 받는다 (work/snapshot_raw/<달>/)

    uv run python -m jegap_pipeline.snapshot
"""

from __future__ import annotations

import hashlib
import json
import re
import shutil
from io import BytesIO
from pathlib import Path

import pandas as pd
import requests

from jegap_pipeline.collect import ROOT, capital, datago, get, key, mask, places
from jegap_pipeline.refresh import tell

OUT, RAW = ROOT / "work" / "snapshots", ROOT / "work" / "snapshot_raw"
NAMES = {"subway": "지하철 출입구", "store": "대규모점포(전국)", "jeongbi": "서울시 정비사업", "schoolzone": "학구도(전국)", "kapt": "K-apt 단지",
         "permit": "주택 인허가", "title": "건축물대장 표제부", "recap": "건축물대장 총괄표제부"}  # fmt: skip
KINDS = list(NAMES)
EDITIONS = {"permit", "title", "recap"}  # 원천이 달마다 한 번 바뀐다 → 지난번과 같으면 아직 안 바뀐 것
FIRST_DAY, LAST_DAY = 20, 28  # 차트의 예약과 같아야 한다
MIN_ROWS = 0.95  # 지난번 건수의 이 비율보다 적으면 덜 온 것으로 본다
UNLISTED = ["1171011700", "1171012400"]  # 법정동코드 목록에 없지만 인허가가 1건씩 있다 (2027-01-01)
ENTRANCES = "https://t-data.seoul.go.kr/dataprovide/download.do?id=11056"  # 서울교통빅데이터플랫폼 tnSubwayEntrc.csv
JEONGBI = "https://data.seoul.go.kr/dataList/OA-22856/F/1/datasetView.do"
SCHOOLZONES = ["15159265", "15159264", "15159266"]  # 초등학교통학구역 · 중학교학교군 · 학교학구도연계정보


def month_of(today: pd.Timestamp) -> str:
    return f"{today - pd.DateOffset(days=FIRST_DAY - 1):%Y-%m}"


def entrances() -> pd.DataFrame:
    """출입구마다 한 행 (원본은 주변 정류장마다 여러 행이고 정류장은 자주 바뀐다)."""
    page = "https://t-data.seoul.go.kr/dataprovide/trafficdataviewfile.do?data_id=10045"
    r = get(ENTRANCES, headers={"Referer": page, "User-Agent": "Mozilla/5.0"}, timeout=120)
    d = pd.read_csv(BytesIO(r.content), encoding="utf-8-sig", dtype=str).apply(lambda s: s.str.replace("\ufeff", "").str.strip())
    d = d.drop_duplicates(["지하철역ID", "출입구번호"])[["지하철역ID", "출입구번호", "지하철역X좌표", "지하철역Y좌표"]]
    return d.sort_values(["지하철역ID", "출입구번호"], ignore_index=True)


def jeongbi(folder: Path) -> None:
    """서울시 정비사업 추진현황: 목록에 있는 분기 엑셀 전부 (보통 두 분기)."""
    found = re.findall(r"""title="([^"]+\.xlsx)"\s+onclick="javascript:downloadFile\('(\d+)'\)""", get(JEONGBI).text)
    if not found:
        raise RuntimeError("정비사업 파일 목록을 찾지 못함 (페이지 모양이 바뀌었는지 확인)")
    for name, seq in found:
        r = requests.post(
            "https://datafile.seoul.go.kr/bigfile/iot/inf/nio_download.do?useCache=false",
            data={"infId": "OA-22856", "seqNo": "", "seq": seq, "infSeq": "2"},
            headers={"Referer": JEONGBI, "User-Agent": "Mozilla/5.0"},
            timeout=120,
        )
        r.raise_for_status()
        if not r.content.startswith(b"PK"):
            raise RuntimeError(f"엑셀 파일이 아님: {name}")
        (folder / Path(name).name).write_bytes(r.content)


def schoolzone(folder: Path) -> None:
    """학구도 최신판. 이름은 schools.py가 찾는 모양(…초등학교통학구역_<기준일>.zip)."""
    for pk in SCHOOLZONES:
        d = datago.Dataset(pk)
        v = d.versions()[0]
        d.download(v, folder).replace(folder / f"{v['name']}{Path(v['original_file_name']).suffix}")


def collect(kind: str, folder: Path, month: str) -> None:
    if kind in ("subway", "store"):
        capital.save(folder / f"{kind}.parquet", entrances() if kind == "subway" else places.store_table())
        return
    if kind in ("jeongbi", "schoolzone"):
        {"jeongbi": jeongbi, "schoolzone": schoolzone}[kind](folder)
        return
    key("DATA_GO_KR_API_KEY")  # 없으면 바로 실패한다 (동마다 다시 묻느라 몇 시간 돌지 않게)
    codes = capital.towns(capital.lawd_codes(RAW / month / "lawd"), closed=True, sido=("11",))  # 폐지된 동에도 몇 건 남아 있다
    capital.finish(kind, sorted({*codes, *UNLISTED}), folder, tries=6)


def fingerprint(folder: Path) -> tuple[str, int]:
    """내용의 지문과 표의 행 수. parquet은 쓴 도구의 버전에 따라 바이트가 달라져 값으로 센다."""
    h, rows = hashlib.sha256(), 0
    for p in sorted(folder.iterdir()):
        h.update(p.name.encode())
        if p.suffix == ".parquet":
            d = pd.read_parquet(p)
            rows += len(d)
            h.update(d.to_csv(index=False).encode())
        else:
            h.update(p.read_bytes())
    return h.hexdigest(), rows


def previous(kind: str, month: str) -> dict:
    notes = sorted(p for p in OUT.glob(f"*/{kind}.json") if p.parent.name < month)
    return {"month": notes[-1].parent.name, **json.loads(notes[-1].read_text(encoding="utf-8"))} if notes else {}


def keep(kind: str, month: str, folder: Path, today: pd.Timestamp) -> bool:
    """받은 폴더를 보관한다. 아직 지난달 판이면 버리고 False."""
    sha, rows = fingerprint(folder)
    last = previous(kind, month)
    if rows < last.get("rows", 0) * MIN_ROWS:
        shutil.rmtree(folder)
        raise RuntimeError(f"건수가 줄었습니다 ({last['rows']:,} → {rows:,}) — 저장하지 않음")
    same = sha == last.get("sha256")
    if same and kind in EDITIONS:
        shutil.rmtree(folder)
        return False
    out = OUT / month
    out.mkdir(parents=True, exist_ok=True)
    note = {"sha256": sha, "rows": rows, "day": f"{today:%Y-%m-%d}"}
    if same:
        note["same_as"] = last.get("same_as", last["month"])  # 파일이 있는 달
    else:
        made = Path(shutil.make_archive(str(folder), "gztar", folder))
        made.replace(out / f"{kind}.tar.gz")  # 다 만든 뒤에만 옮긴다 → 백업이 쓰다 만 파일을 올리지 않는다
    (out / f"{kind}.json").write_text(json.dumps(note, ensure_ascii=False), encoding="utf-8")
    shutil.rmtree(folder)
    return True


def run(today: pd.Timestamp) -> bool:
    month = month_of(today)
    for p in RAW.glob("*"):
        if p.name != month:
            shutil.rmtree(p)
    done, late, failed = [], [], []
    for kind in KINDS:
        if (OUT / month / f"{kind}.json").exists():
            continue
        folder = RAW / month / kind
        folder.mkdir(parents=True, exist_ok=True)
        print(f"{NAMES[kind]} 받기", flush=True)
        try:
            # shortcut: 이틀에 걸쳐 이어 받는 사이 원천의 판이 바뀌면 두 판이 섞인다. 20일 뒤에 바뀐 적이 보이면 받은 날마다 새로 받는다
            collect(kind, folder, month)
            (done if keep(kind, month, folder, today) else late).append(NAMES[kind])
        except Exception as e:
            failed.append(f"{NAMES[kind]}: {mask(str(e))[:300]}")
    shutil.rmtree(RAW / month / "lawd", ignore_errors=True)
    if done:
        tell(f"제값 월 보관 {month}: {', '.join(done)} 저장")
    if late:
        print(f"아직 지난달 판: {', '.join(late)}", flush=True)
        if not FIRST_DAY <= today.day < LAST_DAY:
            tell(f"제값 월 보관 {month}: 새 판이 아직 안 나와 저장하지 못했습니다 — {', '.join(late)}")
    if failed:
        tell(f"제값 월 보관 {month} 실패: {' / '.join(failed)} — 예상 거래가에는 영향이 없습니다")
    return not failed


if __name__ == "__main__":
    if not run(pd.Timestamp.now(tz="Asia/Seoul").tz_localize(None)):
        raise SystemExit(1)
