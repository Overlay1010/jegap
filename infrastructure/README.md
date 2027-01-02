# 로컬 끝단 연결 실행 (설계 v4-design 5-10 순서 2)

일괄 예측 → 서빙 표(Postgres) → analysis API → S2 · S3 화면을 개발 PC에서 잇는다. 데이터는 기준일 하나로 고정한다.

| 단계 | 명령 (저장소 루트 기준) | 시간 (2026-12-01 실측, 8코어 x64) |
|---|---|---|
| 0. 비밀번호 | 저장소 루트 `.env`(gitignore)에 `JEGAP_DB_PASSWORD=…` · `JEGAP_API_DB_PASSWORD=…` · `JEGAP_AI_DB_PASSWORD=…` · `JEGAP_AI_IP_SALT=…` (아무 긴 무작위 값) | — |
| 1. 서빙 DB | `docker compose --env-file .env -f infrastructure/compose.yaml up -d --wait` | 몇 초 (Postgres 17.12, 127.0.0.1:5432, 비밀번호 인증) |
| 2. 패키지 | `uv sync --all-packages` (저장소 루트 `.venv`, 잠금 파일 `uv.lock` 그대로) · `cd frontend/web && npm install` | — |
| 3. 일괄 예측 · 서빙 표 | `cd backend/pipeline && uv run python -m jegap_pipeline.run --day 2026-08-07` | 약 5분 (입력 표 114초 · 예측 · 범위 132초 · 단지 18초 · 쓰기 27초, 2026-12-02) |
| 3b. 최신 판 (대신 쓸 때) | `cd backend/pipeline && uv run python -m jegap_pipeline.collect --day 2026-12-04` → `uv run python -m jegap_pipeline.monthly --day 2026-12-04` (`--no-publish`면 결과 파일만). 키는 `.env`(용도 주석) | 수집: 실거래 전부 다시 받기 포함 수십 분(구 × 월 호출, 끊기면 다시 실행하면 이어 받음). 계산: 첫 실행 약 25분(OOF용 재학습 4회 + 12월 모델), 모델이 `work/models/`에 있으면 약 6분 (2026-12-04) |
| 4. API | `cd backend/analysis-service && uv run uvicorn app.main:app --port 8000` | — |
| 4b. AI 상담 | `cd backend/ai-service && uv run uvicorn jegap_ai.main:app --port 8001` — 분석 API(:8000)를 부른다(`JEGAP_ANALYSIS_URL`). 키는 루트 `.env`의 `ANTHROPIC_API_KEY` · `LANGFUSE_*` · `KAKAO_REST_API_KEY` · `ODSAY_API_KEY`(없으면 AI 버튼은 "한도 소진", 추적은 안 함). **실제 답은 돈이 든다** — 하루 상한 `ai_config.toml` | — |
| 5. 화면 | `cd frontend/web && npm run dev` → http://localhost:5173 (`/api/ai`는 :8001, 나머지 `/api`는 :8000으로 프록시, 다른 포트면 `JEGAP_API_URL=http://127.0.0.1:8002 npm run dev` · `JEGAP_AI_URL`). 배경지도 키는 루트 `.env`의 `VWORLD_API_KEY`(경계 수집과 같은 키, 빌드에 들어가 브라우저에 보임 — 브이월드 방식). 키가 없으면 경계만 그린 지도 | — |

- 기준일 2026-08-07(금요일): V2 저장 모델(2026-06 거래까지 학습)로 쓸 수 있는 판. 이 날짜는 '그날 공표분 원본 = 전체 원본'이 확인돼 있다 (apt-core `test_as_of_serving_month_equals_full_data`)
- 최신 판: 입력은 수집 폴더 `work/collect/<기준일>/`(gitignore), 모델 · OOF는 `work/models/<버전>/` — 저장소 `data/`는 바꾸지 않는다 (설계 5-10 2-1 결과)
- 같은 기준일을 다시 돌리면 그 판을 덮어쓴다 (한 트랜잭션, 실패하면 전 판 그대로)
- 테스트: 각 폴더에서 `uv run pytest` — `backend/pipeline` · `backend/analysis-service`(서빙 DB가 있을 때, 남긴 기록은 되돌림). 검사 · 정렬은 `uv run ruff check .` · `uv run ruff format --check .`. CI는 같은 명령을 `ci-*.yml`에서 돌린다 · `cd frontend/web && npm test` · `npm run e2e`(브라우저 24개, 녹화한 API 응답 `e2e/fixtures` — 판이 바뀌어 화면이 달라지면 API를 띄우고 `node scripts/record-fixtures.mjs http://127.0.0.1:8000`으로 다시 녹화)
- DB 접속: 파이프라인 `jegap`(쓰기, `JEGAP_DB_PASSWORD`), API `jegap_api`(읽기 + `events_daily` · `judgment_events` 쓰기만, `JEGAP_API_DB_PASSWORD` — 파이프라인이 스키마를 만들 때 넣음). 다른 DB는 `JEGAP_DB` · `JEGAP_API_DB`(접속 문자열)
- 메모리 (2026-12-02 실측, Windows 최대 작업 집합): 공시가격 호 단위 원본이 있으면 **5.3GiB**(원본 읽는 순간 — 공시 원본 2.1GiB · 전월세 원본 2.0GiB), 없으면(커밋된 중간 표, `sources.read(..., official_raw=False)`) **3.3GiB** — 두 경우 Feature는 같다. Feature 계산은 최대치를 올리지 않는다
- 배포 때 (설계 web-design 5-3): 브이월드에 서비스 주소 등록 · 호출 한도 확인 (2026-12-06 시험에서는 요청 출처를 검사하지 않았음)

# 데모 서버 배포 (계획 `docs/superpowers/plans/2026-12-15-deploy-demo.md`)

PC의 Git Bash, 저장소 루트에서. 도구: terraform · helm · kubectl · ssh. 연습은 `bash infrastructure/tests/server.sh <로컬 이미지 태그>`(가짜 서버 · 가짜 GitHub, 0원)

| 단계 | 명령 | 비고 |
|---|---|---|
| 0. 이미지 | `main`에 push (`images`가 저절로 돈다) | 태그 = git SHA. 같은 커밋의 CI가 모두 통과해야 생긴다 |
| 1. 서버 | `cd infrastructure/terraform/aws` → `terraform.tfvars.example`을 `terraform.tfvars`로 복사해 채움 → `terraform init` → `terraform plan` → **확인 뒤** `terraform apply` | **크레딧이 줄기 시작한다.** 출력 `ip` · `bucket` |
| 2. 주소 | DuckDNS에 `ip` 넣기 · ODsay에 `ip` 등록 | 손으로 |
| 3. 비밀값 파일 | `bash infrastructure/scripts/make-env-prod.sh` → `DISCORD_WEBHOOK_URL` 확인 | `.env.prod` (Git 제외). 잃어버리면 DB 비밀번호를 서버에서 다시 꺼내야 한다 |
| 4. 설치 | `export SSH_OPTS="-i ~/.ssh/jegap" H=ubuntu@<ip>` → `bash infrastructure/scripts/server-up.sh $H s3://<bucket> .env.prod` | 약 2분 |
| 5. 비밀값 | `bash infrastructure/scripts/remote.sh $H bash infrastructure/scripts/secrets.sh .env.prod` | 값은 화면에 안 나온다 |
| 6. 배포 | `bash infrastructure/scripts/remote.sh $H bash infrastructure/scripts/deploy.sh <이름>.duckdns.org` | 처음에는 "DB가 비어 있습니다"가 정상 |
| 7. 데이터 | `bash infrastructure/scripts/db-dump.sh /tmp/jegap.dump` → `bash infrastructure/scripts/remote.sh $H bash infrastructure/scripts/db-load.sh /tmp/jegap.dump` | 처음 한 번 |
| 8. 인증서 | 시험용 인증서가 `True`인지: `bash infrastructure/scripts/remote.sh $H kubectl -n jegap get certificate` → `ISSUER=letsencrypt`를 앞에 붙여 6을 다시 | 운영용은 실패 횟수 제한이 있다 |
| 9. 확인 | `bash infrastructure/tests/cluster.sh https://<이름>.duckdns.org` | |

- **새 버전: `main`에 push하면 끝.** 이미지가 만들어지고(CI 통과 뒤) 서버의 Argo CD가 알아채 DB 칸 추가 → 앱 교체를 한다. 서버가 꺼져 있었으면 켜진 뒤 따라잡는다
- 키를 바꿨을 때: 5 → 6 (파드가 알아서 다시 뜬다). 6을 다시 할 때는 `ISSUER=letsencrypt`를 빼먹지 않는다
- **집값 자동 갱신**: 매주 금요일 · 매달 1일 12:00에 `refresh`가 돌고 결과를 디스코드로 알린다. 서버가 꺼져 있었으면 켜진 뒤 따라잡는다
  - 처음 한 번(또는 지금 바로): `bash infrastructure/scripts/remote.sh $H bash infrastructure/scripts/refresh.sh`
  - 공개 전 검사에 걸려 멈췄을 때: 디스코드에 온 값을 확인하고 맞으면 같은 명령 끝에 `--force`
  - 자료 키 7개가 `.env.prod`에 있어야 한다: 3번을 다시 실행하면 빠진 것만 더한다 → 5 → 6
- **월 보관**: 20 ~ 28일 00:00에 `snapshot`이 지나간 달은 다시 못 받는 자료를 받아 두고, 매일 04:00 백업이 S3 `snapshots/`로 올린다. 다 받은 뒤의 날에는 바로 끝난다. 지금 바로: `bash infrastructure/scripts/remote.sh $H kubectl -n jegap create job snapshot-now --from=cronjob/snapshot`
- 되돌리기: `main`에서 `git revert <커밋>` 뒤 push
- 배포 상태 화면: `bash infrastructure/scripts/remote.sh $H kubectl -n argocd port-forward svc/argocd-server 8443:443` → https://localhost:8443 (아이디 `admin`, 비밀번호는 서버의 비밀값 `argocd-initial-admin-secret`). 밖에는 열지 않는다
- 배포가 안 될 때: `bash infrastructure/scripts/remote.sh $H kubectl -n argocd describe application jegap`
- 가동 알림: 저장소 변수 `DEMO_URL`에 주소를 넣으면 `uptime`이 1시간마다 확인해 디스코드로 알린다. 서버를 일부러 끌 때는 비운다
- 백업: 매일 04:00(한국 시간) `jegap-backup.timer`. 3번 모두 실패하면 디스코드로 알린다
