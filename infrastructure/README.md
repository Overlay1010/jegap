# 로컬 끝단 연결 실행 (설계 v4-design 5-10 순서 2)

일괄 예측 → 서빙 표(Postgres) → analysis API → S2 · S3 화면을 개발 PC에서 잇는다. 데이터는 기준일 하나로 고정한다.

| 단계 | 명령 (저장소 루트 기준) | 시간 (2026-12-01 실측, 8코어 x64) |
|---|---|---|
| 0. 비밀번호 | 저장소 루트 `.env`(gitignore)에 `JEGAP_DB_PASSWORD=…` · `JEGAP_API_DB_PASSWORD=…` (아무 긴 무작위 값) | — |
| 1. 서빙 DB | `docker compose --env-file .env -f infrastructure/compose.yaml up -d --wait` | 몇 초 (Postgres 17.12, 127.0.0.1:5432, 비밀번호 인증) |
| 2. 패키지 | `uv sync --all-packages` (저장소 루트 `.venv`, 잠금 파일 `uv.lock` 그대로) · `cd frontend/web && npm install` | — |
| 3. 일괄 예측 · 서빙 표 | `cd backend/pipeline && uv run python -m jegap_pipeline.run --day 2026-08-07` | 약 5분 (입력 표 114초 · 예측 · 범위 132초 · 단지 18초 · 쓰기 27초, 2026-12-02) |
| 3b. 최신 판 (대신 쓸 때) | `cd backend/pipeline && uv run python -m jegap_pipeline.collect --day 2026-12-04` → `uv run python -m jegap_pipeline.monthly --day 2026-12-04` (`--no-publish`면 결과 파일만). 키는 `.env`(용도 주석) | 수집: 실거래 전부 다시 받기 포함 수십 분(구 × 월 호출, 끊기면 다시 실행하면 이어 받음). 계산: 첫 실행 약 25분(OOF용 재학습 4회 + 12월 모델), 모델이 `work/models/`에 있으면 약 6분 (2026-12-04) |
| 4. API | `cd backend/analysis-service && uv run uvicorn app.main:app --port 8000` | — |
| 5. 화면 | `cd frontend/web && npm run dev` → http://localhost:5173 (`/api`는 :8000으로 프록시) | — |

- 기준일 2026-08-07(금요일): V2 저장 모델(2026-06 거래까지 학습)로 쓸 수 있는 판. 이 날짜는 '그날 공표분 원본 = 전체 원본'이 확인돼 있다 (apt-core `test_as_of_serving_month_equals_full_data`)
- 최신 판: 입력은 수집 폴더 `work/collect/<기준일>/`(gitignore), 모델 · OOF는 `work/models/<버전>/` — 저장소 `data/`는 바꾸지 않는다 (설계 5-10 2-1 결과)
- 같은 기준일을 다시 돌리면 그 판을 덮어쓴다 (한 트랜잭션, 실패하면 전 판 그대로)
- 테스트: 각 폴더에서 `uv run pytest` — `backend/pipeline` · `backend/analysis-service`(서빙 DB가 있을 때, 남긴 기록은 되돌림). 검사 · 정렬은 `uv run ruff check .` · `uv run ruff format --check .`. CI는 같은 명령을 `ci-*.yml`에서 돌린다 · `cd frontend/web && npm test`
- DB 접속: 파이프라인 `jegap`(쓰기, `JEGAP_DB_PASSWORD`), API `jegap_api`(읽기 + `events_daily` · `judgment_events` 쓰기만, `JEGAP_API_DB_PASSWORD` — 파이프라인이 스키마를 만들 때 넣음). 다른 DB는 `JEGAP_DB` · `JEGAP_API_DB`(접속 문자열)
- 메모리 (2026-12-02 실측, Windows 최대 작업 집합): 공시가격 호 단위 원본이 있으면 **5.3GiB**(원본 읽는 순간 — 공시 원본 2.1GiB · 전월세 원본 2.0GiB), 없으면(커밋된 중간 표, `sources.read(..., official_raw=False)`) **3.3GiB** — 두 경우 Feature는 같다. Feature 계산은 최대치를 올리지 않는다
