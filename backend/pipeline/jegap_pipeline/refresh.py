"""집값 자동 갱신 (차트의 refresh CronJob): 매주 금요일 · 매달 1일. 수집 → 계산 → 검사 → 공개, 결과를 디스코드로.

- 기준일 = 오늘까지의 마지막 금요일(그달 1일보다 앞이면 1일). 이미 그 판이면 아무것도 안 한다 → 놓친 실행을 늦게 해도, 두 번 해도 된다
- 그달 첫 실행은 모든 자료를 받고 새 모델을 학습한다. 같은 달의 다음 실행은 거래 · 주간 지수만 새로 받고 그달 모델을 다시 쓴다 (2-1)
- 아파트를 공개한 다음 오피스텔을 한다. 한쪽이 실패해도 다른 쪽은 새 판이 나가고, 다시 실행하면 실패한 쪽만 한다
- 실패하면 전 판이 그대로 서비스된다. 다시 실행하면 받은 것부터 이어 간다 (계산에서 실패했으면 매주 받는 자료는 다시 받는다)

    python -m jegap_pipeline.refresh            # --force: 검사(gates)에 걸린 값을 확인한 뒤 그대로 공개 (--only officetel 처럼 유형을 골라서)
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
from collections import deque
from pathlib import Path

import pandas as pd
import psycopg
import requests
from apt_core.models import regression

from jegap_pipeline import db, serving
from jegap_pipeline.collect import WORK, capital_weekly
from jegap_pipeline.monthly import MODELS
from jegap_pipeline.run import MODEL_DIR

# 매주 다시 받는 단계. 나머지는 월 단위 자료라 그달 안에서 같다 (2-1)
WEEKLY = {"apartment": ["trade", "geocode", "official_price", "weekly"], "officetel": ["officetel_trade", "officetel_geocode"],
          "capital": ["capital_trade", "capital_complex", "capital_rone"],
          "capital_officetel": ["capital_offi_trade", "capital_offi_geocode"]}  # fmt: skip
KINDS = {  # 알림에 쓸 이름, 판을 만드는 모듈. 경기 · 인천은 서울 아파트가 받은 자료를 함께 쓰므로 맨 뒤
    "apartment": ("", "jegap_pipeline.monthly"),
    "officetel": ("오피스텔 ", "jegap_pipeline.officetel"),
    "capital": ("경기 · 인천 ", "jegap_pipeline.capital"),
    "capital_officetel": ("경기 · 인천 오피스텔 ", "jegap_pipeline.capital_officetel"),
}
KEEP_MODELS = 4  # OOF에 m-2월 모델이 필요하다 (2-5 '최소 3개월')


def edition(today: pd.Timestamp) -> pd.Timestamp:
    today = today.normalize()
    friday = today - pd.Timedelta((today.weekday() - 4) % 7, unit="D")
    return max(friday, today.replace(day=1))


def forget_weekly(snap: Path, weekly: list[str]) -> None:
    """매주 받는 자료를 다음 실행에서 다시 받게 한다 (받아 둔 거래 CSV가 있으면 수집이 건너뛰므로 같이 지운다 — raw 폴더 이름 = 단계 이름)."""
    for step in weekly:
        shutil.rmtree(snap / "raw" / step, ignore_errors=True)
    shutil.rmtree(snap / "train", ignore_errors=True)  # 옛 거래로 만든 학습 행 (capital.write_rows)
    for step, kind in (("capital_trade", "apt_trade"), ("capital_offi_trade", "offi_trade")):
        if step in weekly:
            capital_weekly.forget_recent(snap, kind)
    path = snap / "manifest.json"
    m = json.loads(path.read_text(encoding="utf-8"))
    m = {"day": snap.name, "steps": {k: v for k, v in m["steps"].items() if k not in weekly}}
    path.write_text(json.dumps(m, ensure_ascii=False, indent=1), encoding="utf-8")


def carry(work: Path, day: pd.Timestamp) -> None:
    """같은 달에 먼저 받은 폴더가 있으면 그 자료로 시작한다 (주간 단계만 빼고). 이미 시작한 폴더는 건드리지 않는다."""
    snap = work / f"{day:%Y-%m-%d}"
    before = sorted(p for p in work.glob(f"{day:%Y-%m}-*") if p.name < snap.name and (p / "manifest.json").exists())
    if (snap / "manifest.json").exists() or not before:
        return
    shutil.copytree(before[-1] / "data", snap / "data", dirs_exist_ok=True)
    shutil.copy(before[-1] / "manifest.json", snap / "manifest.json")
    forget_weekly(snap, sum(WEEKLY.values(), []))


def clean(work: Path, models: Path, day: pd.Timestamp) -> None:
    for p in work.iterdir():
        if p.is_dir() and p.name < f"{day:%Y-%m-%d}":
            shutil.rmtree(p)
    for folder in (models, models.with_name("models_capital")):
        for p in sorted(p for p in folder.glob("*") if p.is_dir())[:-KEEP_MODELS]:
            shutil.rmtree(p)


def run(module: str, *args: str) -> None:
    """따로 띄워 돌린다 — 수집이 쓴 메모리를 돌려받고 계산을 시작한다. 실패하면 마지막 줄을 오류로."""
    p = subprocess.Popen([sys.executable, "-m", module, *args], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, encoding="utf-8")
    last = deque(maxlen=1)
    for line in p.stdout:
        print(line, end="", flush=True)
        if line.strip():
            last.append(line.strip())
    if code := p.wait():
        raise RuntimeError(f"{module.rsplit('.', 1)[-1]} 실패({'메모리 부족으로 꺼졌을 수 있음' if code == -9 else code}): {''.join(last)}")


def tell(text: str) -> None:
    """디스코드로 한 줄. 환경 변수에 있는 키 값은 가린다. 알림이 실패해도 갱신은 계속한다."""
    url = os.environ.get("DISCORD_WEBHOOK_URL")
    for k, v in os.environ.items():
        if v and len(v) > 7 and k.endswith(("_KEY", "_PASSWORD", "_URL", "PGPASSWORD")):
            for s in (v, requests.utils.unquote(v), requests.utils.quote(requests.utils.unquote(v), safe="")):
                text = text.replace(s, "<KEY>")
    print(text, flush=True)
    if url:
        try:
            requests.post(url, json={"content": text[:1500], "allowed_mentions": {"parse": []}}, timeout=15)
        except requests.RequestException as e:
            print(f"알림 실패: {type(e).__name__}", flush=True)


def served(kind: str) -> pd.Timestamp | None:
    with psycopg.connect(db.conninfo()) as conn:
        if conn.execute("SELECT to_regclass('serving.serving_current')").fetchone()[0] is None:
            return None
        row = conn.execute("SELECT base_date FROM serving.serving_current WHERE kind = %s", (kind,)).fetchone()
    return pd.Timestamp(row[0]) if row else None


def retire(today: pd.Timestamp) -> None:
    """12개월 지난 호가 판정 원본 → 월별 집계만 남김 (6-6 ④). 실패해도 갱신은 계속한다."""
    try:
        edges = regression.load_config(MODEL_DIR / "model_config.json")["interval"]["price_band_억"]
        with psycopg.connect(db.conninfo()) as conn:
            if conn.execute("SELECT to_regclass('serving.judgment_monthly')").fetchone()[0] is None:
                return
            if n := serving.retire_judgments(conn, today.date(), edges):
                print(f"호가 판정 원본 {n}건을 월별 집계로 옮겼습니다", flush=True)
    except Exception as e:
        tell(f"제값 호가 기록 정리 실패: {type(e).__name__} — 갱신은 계속합니다")


def update(kind: str, day: pd.Timestamp, force: bool) -> bool:
    """한 유형을 수집 → 계산 · 검사 · 공개. 결과를 알리고 성공했는지 돌려준다."""
    name, module = KINDS[kind]
    start, d = pd.Timestamp.now(), f"{day:%Y-%m-%d}"
    try:
        run("jegap_pipeline.collect", "--day", d, *(["--kind", kind] if kind != "apartment" else []))
        try:
            run(module, "--day", d, *(["--force"] if force else []))
        except RuntimeError:
            forget_weekly(WORK / d, WEEKLY[kind])  # 늦거나 덜 온 자료에 걸린 것이면 같은 파일로는 또 실패한다
            raise
    except Exception as e:
        tell(f"제값 {name}갱신 실패 ({d} 판): {e} — 지금 판은 그대로입니다")
        return False
    tell(f"제값 {name}갱신 완료: {d} 판 ({(pd.Timestamp.now() - start).seconds // 60}분)")
    return True


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--force", action="store_true", help="검사(gates)를 건너뛰고 공개. 이미 그 판이어도 다시 한다")
    ap.add_argument("--only", choices=list(KINDS), help="이 유형만")
    a = ap.parse_args()
    today = pd.Timestamp.now(tz="Asia/Seoul").tz_localize(None)
    retire(today)
    day = edition(today)
    todo = [k for k in KINDS if a.only in (None, k) and (a.force or (now := served(k)) is None or now < day)]
    if not todo:
        print(f"이미 {day:%Y-%m-%d} 판입니다")
        return
    carry(WORK, day)
    done = [update(k, day, a.force) for k in todo]  # 앞이 실패해도 뒤를 한다
    if any(done):
        clean(WORK, MODELS, day)
    if not all(done):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
