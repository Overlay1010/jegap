"""② 수집 (설계 2-5 `monthly` 1단계, 5-10 순서 2-1 최신 판): 공개 API → 수집 폴더 `work/collect/<수집일>/`.

- 수집 폴더는 저장소 `data/`와 같은 경로 · 같은 파일 형식이다 → `apt_core.sources.read(수집 폴더)`가 코드 변경 없이 읽는다.
- 시작할 때 `data/`의 입력 파일을 복사해 두고(seed), 출처별 수집 함수가 그 파일을 새 값으로 바꾼다. `data/`는 읽기만 한다
  (apt-core 원본 일치 테스트의 기준이라 덮어쓰지 않는다).
- 받은 원본(API 응답 · 엑셀)은 수집 폴더 `raw/<출처>/`에 둔다 (설계 1-4b R14: 날짜별 보관 · 정정 비교).
- 키는 환경변수, 없으면 저장소 `.env` (서버는 Secret → 환경변수).

    uv run python -m jegap_pipeline.collect --day 2026-12-04                 # 전부
    uv run python -m jegap_pipeline.collect --day 2026-12-04 --only rone ecos
"""

from __future__ import annotations

import os
import time
from pathlib import Path

import requests
from dotenv import dotenv_values

ROOT = Path(__file__).resolve().parents[4]
WORK = ROOT / "work" / "collect"
EXT, PROC = Path("data/external"), Path("data/v2_5year_seoul/processed")  # 수집 폴더 안 상대 경로 (= 저장소 data/ 구조)
_SECRETS: set[str] = set()  # 읽은 키 값 — 오류 메시지에서 가린다 (ECOS처럼 주소 경로에 키가 들어가는 API도 있음)


def key(name: str) -> str:
    v = os.environ.get(name) or dotenv_values(ROOT / ".env").get(name)
    if not v:
        raise KeyError(f"{name} 없음 (환경변수 또는 .env)")
    v = requests.utils.unquote(v.strip())  # data.go.kr 키는 인코딩된 형태(%2B …)로 받기도 한다 → 그대로 보내면 403 (PublicDataReader도 unquote)
    _SECRETS.add(v)
    return v


def get(url: str, params: dict | None = None, *, headers: dict | None = None, tries: int = 5, timeout: int = 60) -> requests.Response:
    """GET + 재시도(1 · 2 · 4 · 8초). 실패 메시지에서 키 값은 가린다."""
    last = ""
    for i in range(tries):
        try:
            r = requests.get(url, params=params, headers=headers, timeout=timeout)
            r.raise_for_status()
            return r
        except requests.RequestException as e:
            last = str(e)
            time.sleep(2**i)
    raise RuntimeError(mask(f"요청 실패 {url}: {last}"))


def mask(text: str) -> str:
    for s in _SECRETS:
        text = text.replace(s, "<KEY>").replace(requests.utils.quote(s, safe=""), "<KEY>")
    return text
