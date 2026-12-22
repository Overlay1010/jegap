# 데모 배포 (수동 1회) 구현 계획

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans (recommended) or superpowers:subagent-driven-development to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 지금 PC에서 도는 JeGap(S1 ~ S4)을 누구나 휴대폰으로 열 수 있는 https 링크로 연다. 데이터는 기준일 2026-12-04 한 판으로 고정한다.

**Architecture:** 서버 1대(AWS EC2) 위 k3s에 Helm 차트 하나(Postgres · analysis · ai · web)를 올린다. 같은 주소에서 Traefik이 `/api/ai` → ai, `/api` → analysis, 나머지 → web으로 나눈다. **1부는 전부 PC 안에서(0원) 예행하고, 2부에서만 AWS를 만든다** — 무료 크레딧이 계정을 만든 날부터 줄기 때문이다.

**Tech Stack:** Docker · k3s 컨테이너(PC 예행) · k3s v1.37.3+k3s1 · Helm · Traefik(k3s 기본) · cert-manager + Let's Encrypt · Terraform · GitHub Actions · GHCR · k6.

**Spec:** [docs/v4-design.md](../../v4-design.md) 3-4 · 5장(5-0 ~ 5-10), 개인정보는 6-6 ④와 [docs/ai-design.md](../../ai-design.md) 8장.

## 이번에 하는 것 · 안 하는 것

| 하는 것 | 안 하는 것 (다음 단계) |
|---|---|
| 이미지 3개, Helm 차트, PC 예행, DB 옮기기, 이미지 자동 올리기, 부하 시험, 백업 · 복구 시험, AWS 서버, https, 가동 확인 알림 | 매일 · 매주 · 매달 자동 수집과 예측, 가격 비교 기록 12개월 삭제, Argo CD · Sealed Secrets(1.1), EKS 검증, Oracle 이전, 자유 질문 |

## 사용자가 정할 것 · 해 줄 것

| 언제 | 할 일 | 비고 |
|---|---|---|
| **정함 (2026-12-15)** | 주소 = DuckDNS로 시작 | DuckDNS 무료 주소(`○○.duckdns.org`). `duckdns.org`는 공용 접미사 목록(2026-12-13판)에 있어 인증서 발급 한도를 다른 사람과 나누지 않는다. `sslip.io`는 목록에 없어 제외. 도메인을 사면 보기 좋지만 돈이 든다(연 1~2만 원대 추정). 무료 주소는 DuckDNS가 멈추면 같이 멈춘다 |
| **정함 (2026-12-15)** | 접속 기록을 아예 남기지 않기 | 개인정보 안내는 "접속 기록 7일"이라고 쓴다. 남기지 않으면 가격 비교 기록과 IP를 이어 볼 길이 없다 → 안내에서 그 말을 뺀다 (Task 4). 대신 문제가 생겨도 누가 접속했는지 볼 수 없다 |
| Task 6 | GitHub Secrets에 `VWORLD_API_KEY` 추가 | 지도 키. 빌드에 들어가고 브라우저에도 보인다(브이월드 방식) |
| Task 9 전 | AWS 계정 만들기(**무료 플랜**) · 2단계 인증 · 배포용 자격 증명을 PC에만 저장 | 카드 · 비밀번호 입력은 직접. 1부가 끝난 뒤에 만든다 |
| Task 9 전 | DuckDNS 가입 · 주소 만들기 | 서버 IP를 넣는 것도 여기서 |
| Task 10 | ODsay(lab.odsay.com)에 서버 IP 등록, 브이월드에 서비스 주소 등록 | 등록 전에는 통근 카드가 실패한다 |
| Task 11 | 디스코드 웹훅 주소를 GitHub Secrets `DISCORD_WEBHOOK_URL`로 | 서버가 멈추면 알림 |

## 비용

| 항목 | 금액 | 근거 |
|---|---|---|
| 1부 전체 | 0원 | PC · 공개 저장소 GitHub Actions · GHCR 공개 이미지 |
| AWS 서버 | 월 약 $92, **크레딧 $100에서 나감 → 약 1개월** | v4-design 5-0 (서울 m7i-flex.large $0.11771/시간 + IPv4 $3.65 + 디스크) |
| 크레딧을 다 쓰면 | 청구 없이 서비스가 멈춤 | 무료 플랜 조건 (v4-design 5-0). **유료 플랜으로 바꾸지 않는다** |
| AI 답 | 하루 최대 $0.19 · 월 최대 $5.7 | `ai_config.toml` 상한 |

크레딧이 약 1개월뿐이라 **다음 단계(자동화)와 사용성 테스트를 그 안에 하거나, 쓰지 않는 동안 서버를 꺼서 아껴야 한다**(꺼 두면 링크도 닫힌다). 끝나기 2주 전에 Oracle 무료 서버로 옮기기 시작한다(5-0).

## Global Constraints

- 유료 · 외부 공개 동작은 각각 먼저 물어본다: `terraform apply`, 실제 Claude 호출, 주소 공개
- 비밀값은 Git · 이미지 · 로그 · 채팅 · 명령 인자에 남기지 않는다. 서버용 DB 비밀번호 3개와 `JEGAP_AI_IP_SALT`는 **새로 만든 값**을 쓴다
- 여는 포트는 80 · 443, 22는 내 IP만. 6443은 열지 않는다
- 이미지는 amd64 · arm64, 태그는 git SHA. `latest`를 쓰지 않는다
- 서비스 버전은 잠금 파일(`uv.lock` · `package-lock.json`) 그대로, Postgres는 17.12
- 읽기 API p95 200ms 이하, 초당 10요청 (v4-design 3-4)
- IP 원문은 어디에도 저장하지 않는다 (ai-design 8장)
- AI 평가 대상 파일(`prompts/` · `eval/` · `llm.py` · `guard.py` · `ai_config.toml` · `ci-ai-eval.yml`)은 건드리지 않는다 — 바꿔 push하면 돈이 든다
- 커밋은 사용자가 말할 때만: Task 6(자동 빌드는 push해야 돌려 볼 수 있다) · 1부 끝 · 2부 끝, develop만, Claude 표기 없음

## 확인한 사실 (2026-12-15, PC에서)

- 서빙 DB를 시험 기록 빼고 내보내면 26.8MB · 4초, 빈 DB에 되살리기 4초. 행 수 일치(예상 거래가 729,939 · 단지 8,024 · 거래 268,259), 가격 비교 기록 · AI 호출 기록은 0행
- 되살린 표에 `jegap_api` 권한이 따라오지만 **계정 자체는 따라오지 않는다** → 되살리기 전에 계정 2개를 먼저 만든다
- `jegap-analysis`는 LightGBM · pandas 등 8개를 빼고 설치해도 켜진다(설치 72MB), `jegap-ai`는 60MB
- 두 서비스는 파일 위치로 `parents[3]/.env`를 찾는다 → 이미지 안에서도 `/srv/backend/<서비스>/…` 깊이를 지키지 않으면 켜지지 않는다. `ai_config.toml` · `prompts/`는 설치 묶음에 안 들어가므로 소스 폴더째 넣는다
- `.env.prod` · `terraform.tfstate`는 지금 `.gitignore`에 **없다** → Task 1에서 가장 먼저 막는다
- k3s 문서: 실제 사용자 IP가 필요하면 `externalTrafficPolicy: Local`, 이때 클라우드에서는 `node-external-ip`를 설정하지 않는다 ([k3s](https://docs.k3s.io/networking/networking-services))
- PC에 `kubectl`은 있고 `helm` · `k3d` · `terraform` · `k6` · `aws`는 없다 (설치 전에 물어본다)

## Review Focus

1. **모든 사용자가 같은 IP로 보임** — AI 답 하루 63번 한도를 모두가 나눠 써서 몇 명 만에 막힌다. 서로 다른 IP는 따로 세야 한다 (Task 4)
2. **사용자가 `X-Forwarded-For`를 꾸며 보냄** — 한도를 피할 수 있으면 안 된다 (Task 4)
3. **AI · 카카오 · ODsay 키가 틀리거나 빠짐** — 그 버튼만 안내 문구로 바뀌고 단지 화면은 그대로여야 한다 (Task 3)
4. **서버가 꺼졌다 켜짐** — 사람이 손대지 않아도 서비스와 데이터가 돌아와야 한다 (Task 3 · 10)
5. **새 이미지가 켜지지 않음** — 옛 버전이 계속 서비스해야 한다 (Task 3)

---

# 1부 — PC에서 예행 (0원) — 끝 (2026-12-15, `0922259`)

> **실행하며 바꾼 것**
> - k3d 대신 순수 k3s 컨테이너(`local-up.sh`): k3d가 CoreDNS 설정을 잃어 재시작 뒤 DNS가 안 떴다. 순수 k3s는 21~25초 뒤 정상. 아래 글의 k3d는 이것으로 읽는다
> - `restore.sh`를 따로 만들지 않음: `db-load.sh`가 백업 파일도 그대로 넣는다
> - IP로 만든 하루 한도 값은 새벽 백업 직전에 지운다: 앱만으로는 다음 요청이 올 때까지 남았다
> - 매달 백업에서 가격 비교 기록을 뺀다: 12개월 보관 약속이 백업 때문에 약 24개월이 됐다
> - 지도 응답을 압축해 담아 둠(`analysis-service`): p95 183 → 25ms
> - 요청 한도는 `/api`에만: 분당 500 · 한꺼번에 200
> - GHCR 이미지 3개는 처음부터 로그인 없이 받아진다 — 공개로 바꾸는 일은 필요 없었다

### Task 1: 서비스 이미지 2개 (analysis · ai)

**Files:**
- Modify: `.gitignore` (`.env.*` · `*.tfstate*` · `.terraform/` · `*.tfvars` · `*.dump`)
- Create: `.dockerignore` (전부 막고 필요한 폴더만 연다), `backend/analysis-service/Dockerfile`, `backend/ai-service/Dockerfile`
- Test: `infrastructure/tests/images.sh`

**Interfaces:**
- Produces: 이미지 `jegap-analysis`(8000) · `jegap-ai`(8001), 빌드 위치는 저장소 루트. 환경 변수: analysis `JEGAP_API_DB`, ai `JEGAP_AI_DB` · `JEGAP_ANALYSIS_URL` · `JEGAP_AI_IP_SALT` · `ANTHROPIC_API_KEY` · `LANGFUSE_*` · `KAKAO_REST_API_KEY` · `ODSAY_API_KEY`

- [x] **Step 1:** `.gitignore`를 고치고 `git check-ignore .env.prod infrastructure/terraform/aws/terraform.tfstate` → 두 경로가 모두 출력되는지 본다
- [x] **Step 2: 실패하는 시험 쓰기** — `images.sh <이미지 태그>`가 확인할 것:
  - 로컬 Postgres에 붙여 `GET /api/meta` → 200, `"base_date":"2026-12-04"`
  - `POST /api/ai/answer` (`why_price`, `11710-8865`, 85, 18층) → `text`가 "계산에 쓴 마지막 거래는"으로 시작 (AI 호출 없음)
  - `ANTHROPIC_API_KEY` 없이 `newlywed` → `{"fallback":"limit"}`
  - 이미지 안에 `.env` · `data/` 없음, 실행 계정이 root가 아님, analysis에 `lightgbm` 없음
- [x] **Step 3:** 실행 → 이미지가 없어 실패
- [x] **Step 4: Dockerfile 쓰기** — `python:3.13-slim`, 작업 폴더 `/srv`, `uv sync --frozen --no-dev --package <이름>`(analysis는 위 8개 `--no-install-package`), 소스는 `/srv/backend/<서비스>/`. 실행:
  `uvicorn … --host 0.0.0.0 --no-access-log --proxy-headers --forwarded-allow-ips 10.42.0.0/16` (k3s 파드 대역만 믿는다. `*`는 쓰지 않는다)
- [x] **Step 5:** 실행 → 모두 통과. 이미지 크기를 적어 둔다

### Task 2: 웹 이미지

**Files:**
- Create: `frontend/web/Dockerfile`, `frontend/web/nginx.conf`
- Test: `infrastructure/tests/images.sh`에 추가

**Interfaces:**
- Produces: 이미지 `jegap-web`(8080), 빌드 인자 `VITE_VWORLD_KEY`

- [x] **Step 1: 시험 추가** — `/` 200 · `/boundary/seoul_gu.geojson` 200 · 없는 파일 404 · `index.html`은 `Cache-Control: no-cache`, `/assets/*`는 1년 · nginx 접속 기록 꺼짐 · root 아님
- [x] **Step 2:** 실행 → 실패
- [x] **Step 3:** Node 24.21.0으로 빌드하고 `nginx-unprivileged`로 내보낸다. 빌드가 `data/external/boundary`를 복사하므로 `.dockerignore`에서 그 폴더를 연다
- [x] **Step 4:** 실행 → 통과

### Task 3: Helm 차트 + PC 안 k3s에서 전체 켜기

**Files:**
- Create: `infrastructure/helm/jegap/` (`Chart.yaml` · `values.yaml` · `values-local.yaml` · `values-prod.yaml` · `templates/`: postgres · analysis · ai · web · ingress), `infrastructure/scripts/secrets.sh`
- Test: `infrastructure/tests/cluster.sh`

**Interfaces:**
- Consumes: Task 1 · 2의 이미지와 환경 변수
- Produces: 네임스페이스 `jegap`, 서비스 `postgres:5432` · `analysis:8000` · `ai:8001` · `web:8080`, 비밀값 `jegap-secrets`. `secrets.sh <env 파일>`은 값을 화면에 찍지 않고 빠진 이름이 있으면 실패한다

- [x] **Step 1: 시험 쓰기** — `cluster.sh <주소>`: 화면 200, `/api/meta` 200, `/api/ai/answer`(`why_price`) 문장, `/docs` · `/openapi.json`은 API 문서가 아님, 파드를 모두 지운 뒤 다시 떠도 `/api/meta` 값이 같음(데이터 유지)
- [x] **Step 2:** k3d 클러스터(k3s v1.37.3+k3s1)에서 실행 → 실패
- [x] **Step 3: 차트 쓰기** — 앱은 `RollingUpdate` · `maxUnavailable: 0`, 준비 확인은 analysis `/api/meta` · ai TCP 8001 · web `/`. Postgres는 StatefulSet + `local-path` 10Gi. 메모리 상한을 모든 파드에 둔다
- [x] **Step 4:** `helm upgrade --install` → 시험 통과 (DB는 Task 5 전이라 로컬 덤프를 손으로 넣는다)
- [x] **Step 5: 켜지지 않는 이미지 시험** — 없는 태그로 올린다 → 옛 파드가 계속 200, `helm rollback` 뒤 정상
- [x] **Step 6: 키 빠짐 시험** — AI · 카카오 · ODsay 키 없이 → "신혼부부" · 통근은 안내 문구, "왜 이 가격이에요?"와 단지 화면은 정상

### Task 4: 사용자 IP와 접속 기록

**Files:**
- Create: `infrastructure/k3s/traefik-config.yaml` (HelmChartConfig: `externalTrafficPolicy: Local`, 접속 기록 끔)
- Modify: `frontend/web/src/copy.ts` (`['접속 IP', '호출 한도 계산 24시간 · 접속 기록 7일']` → `['접속 IP', '호출 한도 계산에만 쓰고 24시간 안에 삭제 · 접속 기록은 남기지 않음']`), `docs/v4-design.md` 6-6 ④ 표, `docs/service-plan.md`
- Test: `infrastructure/tests/client_ip.sh`

**Interfaces:**
- Consumes: Task 3의 클러스터. 판정은 `ai.usage_daily`의 `ip:%` 키 수로 한다(원문 IP는 없음)

- [x] **Step 1: 시험 쓰기** — 통근 요청은 외부 API를 부르므로 카카오 · ODsay 키를 비우고 쓴다(0원, 횟수는 호출 전에 센다):
  - 서로 다른 컨테이너 2개에서 요청 → 키 2개
  - 한 곳에서 `X-Forwarded-For: 1.2.3.4`를 꾸며 3번 요청 → 키가 늘지 않음
  - 단지 화면 · AI 요청 뒤 모든 파드와 Traefik 로그에 요청한 쪽 IP와 단지 번호가 없음
- [x] **Step 2:** 실행 → 실패하는지 본다(기본 설정에서는 모두 같은 IP로 보일 것으로 예상)
- [x] **Step 3:** Traefik 설정을 넣는다 → 통과. **k3d에서 통과해도 EC2에서 다시 한다**(앞단 구성이 다르다, Task 10)
- [x] **Step 4:** 문구를 바꾸고 웹 테스트(단위 14 · 브라우저 98)를 돌린다 → 통과

### Task 5: 데이터 옮기기

**Files:**
- Create: `infrastructure/scripts/db-dump.sh`, `infrastructure/scripts/db-load.sh`
- Test: `infrastructure/tests/db_load.sh`

**Interfaces:**
- Produces: `db-dump.sh <파일>`(`ai.*` · `judgment_events` · `events_daily`의 **내용**은 뺌), `db-load.sh <파일>`(계정 `jegap_api` · `jegap_ai`를 비밀값의 비밀번호로 먼저 만들고 되살린다. 이미 데이터가 있으면 멈춘다)

- [x] **Step 1: 시험 쓰기** — 빈 DB에 넣은 뒤: 표별 행 수가 원본과 같음, 시험 기록 0행, `jegap_api`로 조회 성공 · `serving.complex` 쓰기 거부 · `judgment_events` 쓰기 성공, `jegap_ai`로 `ai.call` 쓰기 성공 · `serving` 조회 거부, 두 번째 실행은 멈춤
- [x] **Step 2:** 실행 → 실패 → 스크립트를 쓰고 → 통과
- [x] **Step 3:** Task 3 클러스터를 새로 만들어 이 스크립트로 채우고 `cluster.sh` 통과

### Task 6: 이미지 자동 빌드 · 올리기

**Files:**
- Create: `.github/workflows/images.yml`

**Interfaces:**
- Produces: `ghcr.io/overlay1010/jegap-{analysis,ai,web}:<git SHA>` (amd64 · arm64, 공개)

- [x] **Step 1:** 손으로 실행(`workflow_dispatch`)하는 작업으로 쓴다. x64 · arm64 러너에서 각각 빌드해 `images.sh`의 "DB 없이 되는 항목"을 돌리고 하나로 묶는다. `VWORLD_API_KEY`가 없으면 실패
- [x] **Step 2: 승인 뒤** 커밋 · push하고 한 번 실행 → 3개 이미지가 두 아키텍처로 올라감
- [x] **Step 3:** k3d에서 로컬 이미지 대신 GHCR 이미지로 `cluster.sh` 통과

### Task 7: 부하 시험 · 요청 한도

**Files:**
- Create: `infrastructure/k6/flow.js`, 차트에 Traefik `rateLimit` 미들웨어

- [x] **Step 1:** 첫 화면 → 검색 → 단지 → 가격 비교 한 번에 요청이 몇 개 나가는지 센다
- [x] **Step 2:** k6로 초당 10요청 5분 → p95 200ms 이하 · 실패 0. 이때 파드별 최대 메모리도 잰다(v4-design 5-1의 "앱 3개 약 0.5GiB"는 추정값)
- [x] **Step 3:** IP별 한도 = 정상 흐름 분당 요청 수의 5배로 걸고, 정상 흐름은 통과 · 넘기면 429인지 확인. AI 실제 답은 부르지 않는다
- [x] **Step 4:** 측정값을 `docs/v4-design.md` 3-4 · 5-1에 적는다

### Task 8: 백업과 복구 시험

**Files:**
- Create: `infrastructure/scripts/backup.sh`, `infrastructure/scripts/restore.sh`, `infrastructure/systemd/jegap-backup.{service,timer}`

**Interfaces:**
- Produces: `backup.sh` — 전체 DB(사용자 기록 포함)를 `s3://<버킷>/daily/`와 매달 1일 `monthly/`로. 저장소 주소는 환경 변수라 Oracle에서도 같은 스크립트를 쓴다. 매일 04:00 KST

- [x] **Step 1:** PC에서는 파일 폴더로 내보내 시험한다: 가격 비교 기록 1건을 넣고 → 백업 → 클러스터 삭제 → 새로 만들기 → 복구 → 그 1건이 있고 `cluster.sh` 통과
- [x] **Step 2:** 걸린 시간을 `docs/v4-design.md` 5-4에 적는다
- [x] **Step 3: 1부 끝** — 전체 테스트 · 비밀값 스캔 · 문서 정리 뒤 사용자에게 보고. 말씀이 있으면 커밋 · push

---

# 2부 — AWS에 올리기 (크레딧 사용, 시작 전 승인)

> **계정 없이 하는 준비 — 끝 (2026-12-15, 0원).** 명령 순서는 `infrastructure/README.md`
> - Terraform 코드 + 계정 없이 도는 시험(`terraform test`, 포트 · SSH · 파드가 서버 권한을 못 얻음 · 백업 보관 · 알림)
> - 설치 · 터널 · 배포 · 알림 스크립트를 **가짜 서버**(SSH로 붙는 우분투 24.04 컨테이너)에서 전체 순서로 확인: `infrastructure/tests/server.sh`. 설치 약 2분, https 이동, 백업, 백업 실패 알림, 키 교체, 틀린 AI 키, 서버 재시작 21초
> - 연습에서 찾아 고친 것: 터널용 SSH가 명령의 입력을 먹음 · 설치 스크립트가 마지막 줄에서 실패로 끝남
> - 가짜 서버로 **확인 못 하는 것**: `terraform apply` 자체, Let's Encrypt 발급, S3에 올리는 권한, 사용자 IP, AWS 첫 부팅

### Task 9: 서버 만들기 (Terraform)

**Files:**
- Create: `infrastructure/terraform/aws/` (`main.tf` · `variables.tf` · `outputs.tf` · `terraform.tfvars.example`)

**Interfaces:**
- Produces: 고정 IP, SSH 접속, 백업 버킷 이름(출력값)

- [x] **Step 1: 코드 쓰기** — 서울, `m7i-flex.large`, Ubuntu 24.04 amd64, 암호화 디스크 30GB, 고정 IP, 보안 그룹(80 · 443 전체, 22는 `my_ip`), 비공개 버킷(daily 7일 · monthly 365일 뒤 삭제), 그 버킷에만 쓰는 서버 권한(키 없음), IMDSv2 강제, Budgets 메일 알림
- [ ] **Step 2:** `terraform fmt -check` · `validate` · `plan` → 만들 목록과 예상 비용을 사용자에게 보인다
- [ ] **Step 3: 승인 뒤** `apply`. 무료 플랜이 막는 자원이 있으면 유료로 바꾸지 말고 멈춰서 보고한다
- [ ] **Step 4:** 밖에서 22 · 80 · 443만 열려 있고 6443 · 5432는 닫혀 있는지 확인

### Task 10: 서비스 올리고 https로 열기

**Files:**
- Create: `infrastructure/scripts/server-setup.sh` (k3s 버전 고정 설치 · cert-manager · Traefik 설정. `node-external-ip`는 쓰지 않는다), `infrastructure/scripts/deploy.sh <git SHA>`, 차트에 인증서 발급자(시험용 · 운영용)

**Interfaces:**
- Consumes: Task 5 · 6 · 8 · 9. PC의 `.env.prod`(Git 제외)에서 비밀값을 만든다

- [ ] **Step 1:** 주소를 고정 IP로 돌리고 `server-setup.sh` → `secrets.sh` → `deploy.sh` → `db-load.sh`. DB가 빈 동안 analysis는 준비 안 됨이 정상이라 첫 `deploy.sh`는 기다리지 않는다(`--wait` 안 씀). 설치 전에 Traefik CRD(`middlewares.traefik.io`)가 생길 때까지 기다린다
- [ ] **Step 2:** 인증서는 Let's Encrypt **시험용으로 먼저** 받고, 성공하면 운영용으로 바꾼다(검증 실패 시간당 5회 한도)
- [ ] **Step 3:** 링크에 `cluster.sh` 통과, http → https 이동, 자물쇠 정상
- [ ] **Step 4: 사용자 IP 다시 확인** — 휴대폰 LTE와 집 인터넷에서 한 번씩 → `ip:` 키 2개. 꾸민 헤더로는 늘지 않음
- [ ] **Step 5:** 서버를 다시 시작 → 손대지 않고 링크가 돌아오고 데이터가 그대로
- [ ] **Step 6:** `systemctl start jegap-backup`으로 **서비스째** 돌려(`aws`를 찾는지) 버킷에 올라가고, 그 파일을 PC 클러스터에 되살려 본다
- [ ] **Step 7:** 키를 바꾸면 `secrets.sh` 뒤에 `kubectl -n jegap rollout restart deploy`까지 해야 반영된다 → `deploy.sh`에 넣는다. 틀린 AI 키로도 그 버튼만 안내로 바뀌는지 본다(1부에서는 키가 없는 경우만 확인)

### Task 11: 실제 화면 확인 · 가동 알림

**Files:**
- Create: `.github/workflows/uptime.yml` (1시간마다 `/api/meta`, 실패하면 디스코드), `jegap-backup.service`에 `OnFailure=` 디스코드 알림 — 백업이 계속 실패하면 7일 뒤 매일 백업이 다 사라지는데 알 길이 없다
- Modify: `README.md`(데모 링크) · `docs/v4-design.md` · `infrastructure/README.md`

- [ ] **Step 1:** 휴대폰 · PC에서 첫 화면 → 검색 → 단지 → 층 → 가격 비교 → AI 버튼 3개. 지도 배경과 통근 카드(ODsay IP 등록)가 실제로 되는지 본다
- [ ] **Step 2: 승인 뒤** "신혼부부" 답을 1번 실제로 부른다(약 $0.0003). 한도 · 비용 기록 · Langfuse 추적 확인
- [ ] **Step 3:** 일부러 실패하는 주소로 알림이 오는지 확인하고 되돌린다
- [ ] **Step 4:** 측정값 · 걸린 시간 · 남은 크레딧을 문서와 Notion에 적는다
- [ ] **Step 5: 승인 뒤** README에 링크 공개, 커밋 · push. 시험하며 쌓인 가격 비교 기록 · AI 기록은 지우기 전에 보여 주고 확인받는다

## 되돌리기

| 상황 | 방법 |
|---|---|
| 새 버전이 이상함 | `helm rollback` |
| 데이터가 이상함 | `backup.sh`로 지금 것을 남긴 뒤 확인받고 `DROP SCHEMA serving, ai CASCADE;` → `db-load.sh <백업 파일>` (PC에서 해 봄, `tests/db_load.sh`) |
| 서버를 잠시 끄기 | 인스턴스 중지 (링크 닫힘, 디스크 · IP 비용만) |
| 전부 치우기 | 백업을 PC로 받은 뒤 `terraform destroy` — 되돌릴 수 없어 먼저 확인받는다 |

## 확인하지 못한 것

- AWS 무료 플랜이 이 구성(고정 IP · 버킷 · Budgets)을 모두 허용하는지 — 계정이 있어야 안다 (Task 9 Step 3에서 멈춤)
- 크레딧 조건은 2026-11 ~ 12에 조사한 값. 계정을 만들기 직전에 다시 본다
- 실제 사용자 IP가 EC2에서도 보이는지 (Task 10 Step 4), 브이월드가 주소 등록 없이 막는지 (Task 11 Step 1)
- 개인정보 안내가 법적으로 충분한지 — 법률 검토 아님
