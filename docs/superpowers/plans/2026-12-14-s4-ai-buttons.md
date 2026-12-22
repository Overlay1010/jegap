# S4 AI 상담 1단계 (버튼 3개) 구현 계획

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 단지 패널의 "AI에게 물어보기"에서 버튼 A(왜 이 가격이에요?) · B(신혼부부에게 어때요?)는 Claude가 근거 숫자로 쓴 글을, 버튼 C(내 직장까지는?)는 AI 없이 통근 카드를 보여 준다. 숫자 검사 · 금지 표현 · 하루 / 월 / IP 한도 · 답 저장 · Langfuse 추적 · 좋아요 / 싫어요까지.

**Architecture:** 새 서비스 `backend/ai-service`(FastAPI)가 분석 API를 HTTP로 불러(`record=false`) 근거 묶음을 만들고, Claude를 한 번 불러 글을 받은 뒤, 글 속 숫자를 근거 숫자와 대조하고 금지 표현을 거른 다음에만 보여 준다. 한도 · 답 저장 · 호출 기록은 같은 Postgres의 `ai` 스키마(전용 계정 `jegap_ai`). 통근은 카카오 → ODsay로 바로 카드, 직장 위치는 어디에도 남기지 않는다.

**Tech Stack:** Python 3.13 · FastAPI · `anthropic==2.20.0` · `langfuse==5.3.0` · psycopg · uv 작업공간, React 19 · TypeScript · Playwright.

**Spec:** [docs/ai-design.md](../../ai-design.md) (1판 확정 2026-12-10). 숫자 · 한도는 [v4-design.md](../../v4-design.md) 4-1 ~ 4-5 · 6-4 · 7-4 ~ 7-7, 화면 자리는 [web-design.md](../../web-design.md) 4-4, 용어는 [glossary.md](../../glossary.md).

**범위 밖 (다음 계획):** 자유 질문(설계 4-5 · 2단계). 그 전에 정할 것 — Langfuse 무료 플랜은 30일이 '볼 수 있는 기간'이고 데이터는 지워지지 않는다(가격 페이지, 2026-12-14 확인). 사용자가 직접 쓴 글을 보내게 되므로 가리기(`mask`) 또는 API 삭제(`DELETE /api/public/traces`)를 2단계 계획에서 정한다. 1단계는 사용자가 쓴 글을 Claude · Langfuse에 보내지 않는다.

## Global Constraints

- 모델 `claude-haiku-5-5`, `output_config={"effort": "low"}`, `thinking`은 보내지 않음(Haiku 5.5 기본 adaptive), `temperature` 등 샘플링 변수 보내지 않음(400), 스트리밍 안 함, `max_tokens=4000`, SDK `max_retries=2` · `timeout=30`초. 모델 · effort · 가격 · 한도는 `backend/ai-service/ai_config.toml` 한 곳
- 가격(USD / 100만 토큰, 2026-12-10 재확인): Haiku 5.5 입력 0.10 · 캐시 쓰기 0.125 · 캐시 읽기 0.01 · 출력 0.50 (프롬프트 10만 토큰 넘으면 5배), Sonnet 5.5 2.00 · 2.50 · 0.10 · 10.00
- 한도: 하루 $0.19 · 월 $5.7 · IP별 하루 20회 · ODsay 하루 900건 (v4-design 4-1 · 4-4, ai-design 4-4)
- 숫자 검사 · 금지 표현은 모든 답(100%)에 적용, 걸리면 글을 버리고 대체 화면. 금지 표현 목록은 `backend/ai-service/prompts/banned.txt` 한 파일
- 화면 대체 문구는 v4-design 6-4 그대로: "오늘 AI 상담 한도가 소진되었습니다" · "설명을 만들지 못했습니다". 단지 패널 숫자는 그대로 보인다
- 1단계는 사용자가 쓴 글(직장 주소 포함)을 Claude · Langfuse · DB · 로그 어디에도 보내거나 남기지 않는다. IP는 원문 저장 안 함(솔트 해시, 하루 지나면 삭제). Langfuse에는 세션 id · IP를 보내지 않는다
- 분석 API를 부를 때 `record=false` (판정 기록 · 조회 수가 부풀지 않게). ai-service는 숫자를 직접 계산하지 않는다
- 돈이 드는 실행(실제 Claude 호출)은 매번 예상 금액을 보여 주고 사용자 승인 뒤. 테스트 · CI는 녹화 응답이라 0원 (평가 게이트만 예외, Task 10)
- 키 값을 출력 · 커밋하지 않는다(`ANTHROPIC_API_KEY` · `LANGFUSE_*` · `KAKAO_REST_API_KEY` · `ODSAY_API_KEY`, 모두 `.env`). `data/` 원본을 덮어쓰지 않는다
- 화면 말은 glossary "화면에 쓰는 말", 문구는 `frontend/web/src/copy.ts` 한 곳
- **커밋은 단계 끝에 한 번**(사용자 규칙), Claude 표기 없음, 브랜치 develop. 측정값은 `docs/v4-design.md` · `docs/ai-design.md`에 남긴다

## Review Focus

1. **같은 판 · 단지 · 평형 · 층 · 호가 비교 단계 · 질문이 두 번** 오면 두 번째는 Claude를 부르지 않고 비용 0 → Task 6 `test_second_request_is_cached`
2. **하루 상한에 닿은 직후** 요청은 `fallback: "limit"`이고 Claude를 부르지 않는다, 그날 지나면 다시 된다 → Task 6 `test_daily_cap_blocks_call` · `test_cap_resets_next_day`
3. **비교하기 어려운(참고용) 집**의 A 질문은 설명 4단계가 없다 → 근거에 이유 문장만, 답은 "설명하기 어렵다" 쪽이고 숫자 검사는 통과 → Task 5 `test_why_price_reference_home` · Task 6 `test_reference_home_answer`
4. **분석 API가 404 · 500 · 연결 실패**면 ai-service는 500을 내지 않고 `fallback: "error"` → Task 6 `test_analysis_error_falls_back`
5. **직장 위치**가 DB · 로그 · Langfuse 어디에도 남지 않는다(카카오 · ODsay 오류일 때도) → Task 7 `test_commute_leaves_no_trace`

---

### Task 1: 분석 API — `record` 인자

**Files:**
- Modify: `backend/analysis-service/app/main.py` (`complex_profile` · `JudgmentIn` · `judge`)
- Test: `backend/analysis-service/tests/test_api.py`

**Interfaces:**
- Produces: `GET /api/complexes/{cid}?record=false` (기본 `true`), `POST /api/judgments` 본문 `record: bool = True`. `false`면 `count_event` · `judgment_events` 쓰기를 건너뛰고 응답은 같다

- [ ] **Step 1: 실패 테스트** — `test_record_false_writes_nothing`: `events_daily`의 `complex_view` · `judgment` 합계와 `judgment_events` 행 수를 잰 뒤 `record=false`로 프로필 · 판정을 부르고, 응답이 `record` 생략 때와 같고(`explain` 포함) 세 수가 그대로인지. `test_record_default_still_writes`: 생략하면 하나씩 는다
- [ ] **Step 2:** `uv run --no-sync pytest backend/analysis-service -q -k record` → FAIL (`record`는 422 또는 기록이 늘어남)
- [ ] **Step 3:** 두 엔드포인트에 인자를 더하고 기록 세 곳(`count_event("complex_view")`, `INSERT judgment_events`, `count_event("judgment"…)` 2개)을 `if record:`로 감싼다
- [ ] **Step 4:** 같은 명령 → PASS, 분석 API 테스트 전체 PASS

### Task 2: DB — `ai` 스키마 · `jegap_ai` 계정

**Files:**
- Modify: `backend/pipeline/jegap_pipeline/schema.sql` (끝에 추가), `backend/pipeline/jegap_pipeline/serving.py` (`apply_schema`)
- Test: Task 3의 `backend/ai-service/tests/conftest.py`가 이 스키마를 적용해 쓴다 (여기서는 Step 2로 확인)

**Interfaces:**
- Produces (모두 `ai.` 스키마, 소유 `jegap`, `jegap_ai`에 `USAGE` + 표마다 `SELECT, INSERT, UPDATE, DELETE` + 시퀀스 `USAGE`):
  - `usage_daily(day date, key text, count integer NOT NULL DEFAULT 0, cost_usd numeric(12,6) NOT NULL DEFAULT 0, PRIMARY KEY (day, key))` — key = `'cost'` · `'ip:<해시>'` · `'odsay'`
  - `answer(answer_id bigserial PRIMARY KEY, cache_key text UNIQUE NOT NULL, question text NOT NULL, text text NOT NULL, chips jsonb NOT NULL, prompt_version text NOT NULL, model text NOT NULL, trace_id text, created_at timestamptz NOT NULL DEFAULT now())`
  - `call(id bigserial PRIMARY KEY, at timestamptz NOT NULL DEFAULT now(), question text NOT NULL, prompt_version text NOT NULL, model text NOT NULL, outcome text NOT NULL, cost_usd numeric(12,6) NOT NULL DEFAULT 0, latency_ms integer, input_tokens integer, output_tokens integer, cache_read_tokens integer, cache_write_tokens integer)` — outcome ∈ `ok · cached · number_mismatch · banned · refusal · error · limit`
  - `feedback(answer_id bigint NOT NULL REFERENCES ai.answer, vote smallint NOT NULL CHECK (vote IN (1, -1)), at timestamptz NOT NULL DEFAULT now())` — 세션 id 없음
  - `VIEW daily_summary`: `call`을 (날짜 · prompt_version · model · question)으로 묶어 호출 수 · 비용 합 · `percentile_cont(0.5 / 0.95)` 지연 · outcome별 수, 같은 묶음의 좋아요 · 싫어요 수(`feedback` ⋈ `answer`) — 설계 7장 '하루 요약'을 뷰로 (작업 없음, 원문 없음)
  - 역할 `jegap_ai LOGIN`, 비밀번호는 `apply_schema`가 `JEGAP_AI_DB_PASSWORD`로 (지금 `jegap_api`와 같은 방식). `jegap_ai`는 `serving`에 권한 없음

- [ ] **Step 1:** SQL · `apply_schema` 두 줄 추가
- [ ] **Step 2:** 로컬 DB에 적용(`uv run --no-sync python -c "import psycopg; from jegap_pipeline import db, serving; c = psycopg.connect(db.conninfo(), autocommit=True); serving.apply_schema(c)"`) → `jegap_ai`로 접속해 `SELECT 1 FROM ai.usage_daily` 성공 · `SELECT 1 FROM serving.complex` 권한 오류
- [ ] **Step 3:** 파이프라인 테스트 전체 PASS (`uv run --no-sync pytest backend/pipeline -q`)

### Task 3: ai-service 뼈대 — 설정 · 프롬프트 버전 · 저장소 · 한도 · CI

**Files:**
- Create: `backend/ai-service/pyproject.toml`, `backend/ai-service/ai_config.toml`, `backend/ai-service/app/{__init__,config,store}.py`, `backend/ai-service/prompts/{system,why_price,newlywed}.md`, `backend/ai-service/prompts/banned.txt`, `backend/ai-service/tests/{conftest,test_store}.py`, `.github/workflows/ci-ai-service.yml`
- Modify: 루트 `pyproject.toml` (`members`에 `backend/ai-service`), `uv.lock`

**Interfaces:**
- Produces:
  - `config.load(path: Path = ...) -> Config` (dataclass: `model, effort, max_tokens, timeout_s, prices: dict[str, Price], daily_usd, monthly_usd, ip_daily, odsay_daily`), `Price(input, cache_write, cache_read, output)`
  - `config.cost_usd(usage, price: Price) -> float` — `usage`는 SDK `Usage`(`input_tokens · output_tokens · cache_creation_input_tokens · cache_read_input_tokens`), 입력 합계가 100,000 토큰을 넘으면 Haiku 5배 규칙
  - `config.prompt_version(question: str) -> str` = `system.md` + `{question}.md` + `banned.txt` 바이트의 sha256 앞 12자
  - `store.Store(conninfo)`: `get_answer(cache_key) -> dict | None`, `put_answer(cache_key, question, text, chips, prompt_version, model, trace_id) -> int`, `log_call(question, prompt_version, model, outcome, cost_usd=0, latency_ms=None, usage=None)`, `spent(day) -> tuple[float, float]`(하루 · 그 달 합), `add_cost(day, usd)`, `count(day, key) -> int`, `bump(day, key)`(IP · ODsay 횟수 공용), `drop_old_ip(day)`(어제 이전 `ip:` 행 삭제), `add_feedback(answer_id, vote)`
  - `store.ip_key(ip: str, day: date, salt: str) -> str` = `sha256(f"{salt}:{day}:{ip}")` 앞 16자. 솔트는 `JEGAP_AI_IP_SALT`(없으면 서비스가 뜨지 않음)
  - 접속 정보 `JEGAP_AI_DB` 또는 `host=127.0.0.1 … user=jegap_ai password=$JEGAP_AI_DB_PASSWORD` (분석 API와 같은 방식)

- [ ] **Step 1:** `pyproject.toml` — 이름 `jegap-ai`, 의존성 `fastapi==0.165.0 · uvicorn==0.55.0 · psycopg[binary]==3.3.9 · psycopg-pool==3.3.3 · python-dotenv==1.2.3 · anthropic==2.20.0 · langfuse==5.3.0`, dev `pytest>=8 · ruff>=0.17.6 · httpx2==2.12.0 · jegap-pipeline`. `uv lock` → 충돌하면(특히 `httpx2`) 해결한 버전을 ledger에 Ruling으로
- [ ] **Step 2: 실패 테스트 `test_store.py`** — conftest가 `jegap_pipeline.serving.apply_schema`로 스키마를 적용하고 테스트마다 `ai` 표를 비운다(DB 없으면 로컬 건너뜀, `CI`면 실패 — 분석 API 테스트와 같은 규칙):
  - `test_cost_haiku`: 입력 1,000 · 출력 500 · 캐시 읽기 2,000 · 쓰기 0 → `0.0001 + 0.00025 + 0.00002 = 0.00037`
  - `test_cost_long_prompt_5x`: 입력 120,000 → 입력 단가 0.50
  - `test_prompt_version_changes_with_banned_list`: `banned.txt`를 임시로 바꾸면 버전이 바뀐다(tmp 복사본으로)
  - `test_spent_day_and_month`: 12-01 $0.10 · 12-14 $0.05 → `spent(12-14) == (0.05, 0.15)`
  - `test_drop_old_ip`: 어제 `ip:` 행은 지워지고 `cost` · `odsay` 행은 남는다
  - `test_answer_roundtrip_and_unique_key`
- [ ] **Step 3:** `uv run --no-sync pytest backend/ai-service -q` → FAIL (모듈 없음)
- [ ] **Step 4:** `config.py` · `store.py` 구현. `ai_config.toml` 값은 Global Constraints 그대로. 프롬프트 파일은 이 단계에서 내용까지 쓴다:
  - `system.md`: 서울 아파트 예상 거래가 설명 도우미, **근거 JSON에 있는 숫자만** 쓰고 계산해 새 숫자를 만들지 않음, 판정 · 권유 · 미래 가격 금지, `banned.txt` 말 금지, 원인 단정 금지("차이가 있다"까지), 자료에 없는 것은 "자료가 없다", 한국어 4 ~ 6문장, 금액은 근거의 표기 그대로
  - `why_price.md`: 설명 4단계 순서로 → 옆 단지와 사실 차이, 참고용이면 이유 문장만 쓰고 "설명하기 어렵다"
  - `newlywed.md`: 근거의 사실만 나열, `unknown` 목록은 "자료가 없다", 대출 · 청약은 링크로만 안내
  - `banned.txt`: 감정가 · 감정평가 · 사세요 · 파세요 · 오를 · 내릴 · 저평가 · 고평가 · 싸다 · 비싸다 (한 줄에 하나)
- [ ] **Step 5:** 같은 명령 → PASS. `ruff check` · `ruff format --check` 통과
- [ ] **Step 6:** `ci-ai-service.yml` — `ci-analysis-service.yml`처럼 Postgres 17.12 서비스 + `uv sync --frozen` + ruff + pytest. 일괄 예측은 돌리지 않는다(ai-service 테스트는 분석 API를 녹화 응답으로 바꾼다). env: `JEGAP_DB_PASSWORD`, `JEGAP_AI_DB_PASSWORD: ci-only-ai`, `JEGAP_AI_IP_SALT: ci-only-salt`, 경로 `backend/ai-service/**` · `backend/pipeline/jegap_pipeline/schema.sql` · `uv.lock`

### Task 4: 검사 — 숫자 대조 · 금지 표현

**Files:**
- Create: `backend/ai-service/app/guard.py`
- Test: `backend/ai-service/tests/test_guard.py`

**Interfaces:**
- Produces: `allowed_numbers(evidence: dict) -> list[float]` (근거 JSON의 모든 숫자 잎 + `YYYY-MM-DD` 문자열의 연 · 월 · 일), `unmatched_numbers(text: str, allowed: list[float]) -> list[str]` (근거에 없는 숫자 표기 목록, 빈 목록 = 통과), `banned_words(text: str) -> list[str]`. Task 10 평가가 같은 함수를 쓴다

- [ ] **Step 1: 실패 테스트** (근거 예: `fair_price 284939`, `last_price 284000`, `diff_pct 3.24`, `station_exit_m 352.0`, `built_year 2018`, `households 9510`, `last_contract_date "2026-10-31"`, `last_floor 29`):
  - 통과: `"28억 4,939만"` · `"28억 4939만 원"` · `"28억 4,000만"` · `"약 28.5억"`(284939만 → 28.49억, 소수 1자리 반올림 28.5) · `"3.2%"` · `"352m"` · `"약 0.4km"` · `"2018년"` · `"9,510세대"` · `"10월 31일"` · `"29층"` · `"5건"`(근거 거래 목록 길이 5)
  - 실패: `"28억"`(억만 쓴 정수 표기는 정확히 같아야 — 284000 · 284939 모두 아님), `"3.5%"`, `"500m"`, `"2019년"`, `"30층"`, `"7건"`
  - 규칙: 소수가 있는 표기(`28.5억` · `3.2%` · `0.4km`)는 그 자리수 반올림까지 허용, 정수 표기는 정확히 같아야 한다(만 단위 금액 · 층 · 년 · 세대 · 건 · m). `allowed_numbers`는 목록 길이도 넣는다
  - `banned_words("지금 사세요, 저평가입니다") == ["사세요", "저평가"]`, `banned_words("비싸지 않은")`는 `["비싸"]`가 아니라 `[]` (목록 말과 통째로 같은 것만)
  - `test_glossary_words_in_banned_list`: `docs/glossary.md`의 "쓰지 않는 말" 줄의 말이 모두 `banned.txt`에 있다
- [ ] **Step 2:** `uv run --no-sync pytest backend/ai-service/tests/test_guard.py -q` → FAIL
- [ ] **Step 3:** 구현 — 숫자 표기를 (값, 단위 종류, 소수 자리수)로 뽑아 같은 종류의 근거 값을 그 자리수로 반올림해 같은지 본다. 단위 종류: 금액(억 · 만, 만원으로 환산) · % · m / km(m로) · 년 · 월 / 일 · 층 · 세대 · 건 / 곳 · 분. 반올림 허용은 "표시한 자리수까지"만 (테스트가 기준)
- [ ] **Step 4:** 같은 명령 → PASS

### Task 5: 근거 묶음 — 분석 API 클라이언트 · A · B

**Files:**
- Create: `backend/ai-service/app/analysis.py`, `backend/ai-service/app/evidence.py`, `backend/ai-service/tests/fixtures/` (분석 API 녹화 응답: `frontend/web/e2e/fixtures`의 `profile · fair · trades · flow · judge.json`을 복사하고, 참고용 집 하나 · 비슷한 단지 3곳 프로필 · 평형 응답을 로컬 API에서 새로 녹화)
- Test: `backend/ai-service/tests/test_evidence.py`

**Interfaces:**
- Produces:
  - `analysis.Analysis(base_url: str, transport=None)` — `JEGAP_ANALYSIS_URL`(기본 `http://127.0.0.1:8000`), 메서드 `profile(cid)`(`record=false`), `fair_price(cid, area)`, `trades(cid, area, limit=5)`, `flow(gu, weeks=1)`, `judge(cid, area, floor, asking)`(`record=false`). 오류는 `analysis.Unavailable` 하나로. HTTP 클라이언트는 anthropic SDK가 이미 쓰는 것(`httpx2`), 테스트는 그 Mock 전송으로 녹화 응답
  - `evidence.why_price(a: Analysis, cid, area, floor: int | None, asking: int | None) -> Evidence`
  - `evidence.newlywed(a: Analysis, cid, area, floor: int | None) -> Evidence`
  - `Evidence(question: str, facts: dict, chips: list[dict], stage: str, version: str, base_date: str, floor: int)` — `facts`가 Claude에 가는 JSON, `chips` = `{"label", "value", "target"}`(target ∈ `fair · trades · flow · similar · school`), `stage` = 판정 코드 또는 `"none"`
- 정한 것 (설계 12장 빌더 몫): 층을 안 주면 fair-price `floors`의 가운데(`floors[len // 2]`), 비교 단지 = 프로필 `similar.same_gu` 앞 3곳, 각 단지의 값 = 그 단지 첫 평형의 `value`(3.3㎡당, 지도와 같은 값) · 준공 · 세대수 · 역 출입구 거리 · 배정 초등학교 · 재건축 단계. B의 `unknown` = `["대규모 점포까지 거리", "학원 수", "유치원", "어린이집", "소아과"]`, `links` = 주택도시기금 · 청약홈 공식 주소(Step 4에서 열리는지 확인)

- [ ] **Step 1: 실패 테스트**:
  - `test_why_price_basic`: 녹화 응답(헬리오시티 85㎡)으로 `facts`에 설명 4단계 숫자(`last_price · last_contract_date · index_change_pct · adjusted_price · fair_price`) · 거래 5건 · 취소 건수 · 가격대 · 비교 단지 3곳, `stage == "none"`, `judge`를 부르지 않음
  - `test_why_price_with_asking`: 호가를 주면 `judge`를 한 번(`record=false`) 부르고 `stage`가 판정 코드, `facts`에 `diff_pct`
  - `test_why_price_reference_home`: 참고용 집 녹화 응답 → `facts`에 `reference_reason`만 있고 설명 4단계 없음
  - `test_floor_defaults_to_middle`
  - `test_newlywed_facts_and_unknown`: 배정 학교 · 거리 · 역 출입구 · 태그 · 평형 목록 · 구 4주 변화 · `unknown` · `links`, 직장 관련 칸 없음
  - `test_all_calls_record_false`: Mock 전송이 받은 요청의 `record` 값이 모두 `false`
  - `test_unavailable_on_500_and_connect_error`
- [ ] **Step 2:** `uv run --no-sync pytest backend/ai-service/tests/test_evidence.py -q` → FAIL
- [ ] **Step 3:** 구현. 녹화는 로컬 분석 API(`uvicorn app.main:app --port 8000`)에서 `curl`로 받아 저장 (단지 · 평형 목록은 `fixtures/README.md`에 한 줄씩)
- [ ] **Step 4:** 같은 명령 → PASS. 링크 두 개 `curl -sI`로 200 · 30x 확인해 `evidence.py` 주석에 확인일

### Task 6: 답 엔드포인트 — 저장 → 한도 → Claude → 검사 → 기록

**Files:**
- Create: `backend/ai-service/app/llm.py`, `backend/ai-service/app/main.py`, `backend/ai-service/tests/fixtures/claude/*.json` (녹화한 Claude 응답 모양: 정상 · 숫자 틀림 · 금지 표현 · 거절)
- Test: `backend/ai-service/tests/test_answer.py`

**Interfaces:**
- Consumes: Task 3 `Config · Store · ip_key · cost_usd · prompt_version`, Task 4 `allowed_numbers · unmatched_numbers · banned_words`, Task 5 `Analysis · why_price · newlywed · Evidence`
- Produces:
  - `llm.generate(client, cfg, question: str, facts: dict) -> Reply(text: str, stop_reason: str, usage, latency_ms: int)` — `client.messages.create(model=cfg.model, max_tokens=cfg.max_tokens, system=[{"type": "text", "text": <system.md>, "cache_control": {"type": "ephemeral"}}], messages=[{"role": "user", "content": <{question}.md> + "\n\n<evidence>\n" + json.dumps(facts, ensure_ascii=False, sort_keys=True) + "\n</evidence>"}], output_config={"effort": cfg.effort})`. 글 = `type == "text"` 블록을 이은 것
  - `POST /api/ai/answer` 본문 `{complex_id, area, floor?, asking_price?, question: "why_price" | "newlywed"}` → `{answer_id, text, chips, cached, prompt_version, version, base_date}` 또는 `{fallback: "limit" | "check_failed" | "error"}` (둘 다 HTTP 200). `main.app`은 `app.state`에 `client · analysis · store · tracer · today`(날짜 함수, 기본 서울 시간 `date.today`)를 두고 테스트가 바꿔 끼운다
- 흐름 (이 순서가 비용을 지킨다): ① 근거 묶음(분석 API — 실패면 `error`) ② `cache_key = f"{version}|{base_date}|{cid}|{pyeong}|{floor}|{stage}|{question}|{prompt_version}|{model}"` 저장된 답이면 `cached: true`로 바로(한도 · 비용 없음, `call` outcome `cached`) ③ `drop_old_ip` → 하루 · 월 상한, IP 20회 → 넘으면 `limit` ④ `generate` (SDK 오류 · `stop_reason` ≠ `end_turn` → `error`, `refusal`은 outcome `refusal`) ⑤ 비용을 더하고 IP 횟수 +1 (검사에 걸려도 돈은 썼으므로) ⑥ 숫자 · 금지 표현 검사 → 걸리면 `check_failed`, 저장 안 함 ⑦ 통과면 `put_answer` · 추적(Task 8) · `log_call(ok)`
- shortcut: 동시에 들어온 요청은 상한을 조금 넘을 수 있다(확인 → 호출 사이 잠금 없음) — 하루 수백 회 규모라 받아들임, 넘김이 보이면 `SELECT … FOR UPDATE`로

- [ ] **Step 1: 실패 테스트** (분석 API · Claude 모두 녹화 응답, 가짜 클라이언트는 받은 요청을 기록):
  - `test_answer_ok`: 글 · 칩 · `cached false`, `call` outcome `ok`, `usage_daily`에 비용 · IP 1회
  - `test_request_shape`: 가짜 클라이언트가 받은 요청에 `temperature` · `thinking` 없음, `output_config.effort == "low"`, system에 `cache_control`, 근거 JSON 키 정렬
  - `test_second_request_is_cached`: 같은 요청 두 번 → Claude 호출 1번, 두 번째 `cached true`, 비용 그대로
  - `test_number_mismatch_falls_back` · `test_banned_word_falls_back`: `check_failed`, 답 저장 안 됨, 비용은 더해짐
  - `test_refusal_falls_back`: `error`, outcome `refusal`
  - `test_daily_cap_blocks_call`: `usage_daily` 오늘 `cost`를 0.19로 → `limit`, Claude 호출 0
  - `test_monthly_cap_blocks_call` · `test_ip_cap_blocks_call`(같은 IP 21번째, 다른 IP는 됨)
  - `test_cap_resets_next_day`: `app.state.today`를 다음 날로 → 다시 호출
  - `test_analysis_error_falls_back`: 분석 API 500 · 연결 실패 → `error`, HTTP 200
  - `test_reference_home_answer`: 참고용 근거 + "설명하기 어렵습니다…" 녹화 답 → 숫자 검사 통과
  - `test_bad_question_422`
- [ ] **Step 2:** `uv run --no-sync pytest backend/ai-service/tests/test_answer.py -q` → FAIL
- [ ] **Step 3:** 구현. 클라이언트 IP는 `request.client.host` (배포 때 인그레스 뒤에서는 uvicorn `--proxy-headers` — 배포 단계 몫으로 `main.py` 주석 한 줄)
- [ ] **Step 4:** 같은 명령 → PASS, ai-service 테스트 전체 PASS

### Task 7: 통근 카드 — `POST /api/ai/commute`

**Files:**
- Create: `backend/ai-service/app/commute.py`, `backend/ai-service/tests/fixtures/kakao/*.json`, `fixtures/odsay/*.json`
- Modify: `backend/ai-service/app/main.py`
- Test: `backend/ai-service/tests/test_commute.py`

**Interfaces:**
- Produces: `POST /api/ai/commute` 본문 `{complex_id, place}`(`place` 1 ~ 60자) → `{place_name, address, minutes, transfers, walk_minutes, lines: [str]}` 또는 `{fallback: "not_found" | "no_route" | "limit" | "error", message?}`
- 정한 것: 카카오 키워드 검색(`/v2/local/search/keyword.json`, `size=1`) → 없으면 주소 검색 → 1순위 좌표. ODsay `searchPubTransPathT`(`SX/SY` = 단지 경도 · 위도, `OPT=0`, `SearchPathType=0`) 첫 경로. `minutes = info.totalTime`, 탄 횟수 = `subPath` 중 `trafficType` 1(지하철) · 2(버스) 수, `transfers = 탄 횟수 − 1`, `walk_minutes` = `trafficType` 3의 `sectionTime` 합, `lines` = 탄 구간마다 `lane[0].name` 또는 `lane[0].busNo`. ODsay `error` 응답은 `no_route`에 그 `msg`. ODsay 하루 900건은 `usage_daily` `odsay` 키로 세고 넘으면 `limit`. 단지 좌표는 분석 API 프로필(`record=false`)
- 저장 · 기록하지 않는 것: `place` · 좌표 · 장소 이름을 DB · 로그 · Langfuse 어디에도 쓰지 않는다. uvicorn 접속 기록은 경로만 남는다(본문 없음) — 그대로 둔다

- [ ] **Step 1: 실패 테스트**: `test_commute_card`(녹화 응답 → 카드 값), `test_place_not_found`, `test_no_route_message`, `test_odsay_daily_cap`, `test_commute_leaves_no_trace`(성공 · 카카오 500 · ODsay 오류 세 경우 모두: `caplog` 전체에 `place` 문자열이 없고, `ai` 스키마 모든 표의 텍스트 열에 없고, 가짜 추적기가 받은 것 없음, `usage_daily`는 `odsay` 횟수만)
- [ ] **Step 2:** `uv run --no-sync pytest backend/ai-service/tests/test_commute.py -q` → FAIL
- [ ] **Step 3:** 구현 (키 헤더 `Authorization: KakaoAK …`는 파이프라인 `collect/places.py`와 같은 방식, 키는 `os.environ`)
- [ ] **Step 4:** 같은 명령 → PASS

### Task 8: Langfuse 추적 · 좋아요 / 싫어요

**Files:**
- Create: `backend/ai-service/app/tracing.py`
- Modify: `backend/ai-service/app/main.py`
- Test: `backend/ai-service/tests/test_feedback.py`

**Interfaces:**
- Produces:
  - `tracing.Tracer` — `record(question, prompt_version, model, facts, text, usage, cost_usd, latency_ms, outcome) -> str | None`(trace id), `score(trace_id, vote: int) -> None`. `tracing.make() -> Tracer`: `LANGFUSE_PUBLIC_KEY`가 없거나 `JEGAP_AI_TRACING=0`이면 아무것도 안 하는 Tracer. 진짜는 `langfuse.get_client()` → `start_as_current_observation(as_type="generation", name=question, model=model, input=facts)` 안에서 `update(output=text, usage_details=…, cost_details={"total": cost_usd}, metadata={"prompt_version", "outcome", "latency_ms"})`, 점수는 `create_score(name="user_feedback", value=vote, trace_id=…)`. **함수 · 인자 이름은 설치된 `langfuse==5.3.0`에서 확인**하고 다르면 ledger에 Ruling
  - 추적은 `ok` · `check_failed` · `refusal` 답만(근거 + 글, 개인정보 없음). 통근은 추적 대상 아님. 세션 id · IP는 넘기지 않는다. 추적 실패는 답을 막지 않는다(예외를 삼키고 `call`에는 그대로)
  - `POST /api/ai/feedback` 본문 `{answer_id, vote: 1 | -1}` → `{ok: true}`, 없는 `answer_id`는 404. `ai.feedback` 저장 + `answer.trace_id`가 있으면 `score`

- [ ] **Step 1: 실패 테스트**: `test_feedback_saved_and_scored`(가짜 Tracer가 trace id를 돌려주고 점수 받음), `test_feedback_unknown_answer_404`, `test_trace_has_no_session_or_ip`(가짜 Tracer가 받은 인자에 IP · 세션 값 없음), `test_tracer_failure_does_not_block_answer`, `test_noop_tracer_without_keys`
- [ ] **Step 2:** `uv run --no-sync pytest backend/ai-service/tests/test_feedback.py -q` → FAIL
- [ ] **Step 3:** 구현
- [ ] **Step 4:** 같은 명령 → PASS. 진짜 Langfuse 연결은 Task 11에서 (돈 안 드는 `auth_check`부터)

### Task 9: 화면 — AI 패널 · 단지 패널 버튼 · 개인정보 안내

**Files:**
- Create: `frontend/web/src/screens/AiPanel.tsx`, `frontend/web/e2e/fixtures/ai-{answer,limit,check-failed,commute,no-route}.json`
- Modify: `frontend/web/src/api.ts`, `frontend/web/src/copy.ts`, `frontend/web/src/screens/ComplexPanel.tsx` (`AreaBody` · `JudgeForm`), `frontend/web/src/app.css`, `frontend/web/vite.config.ts`, `frontend/web/e2e/flow.spec.ts`

**Interfaces:**
- Consumes: Task 6 · 7 · 8 응답 모양
- Produces: `api.ai.answer(body) / commute(body) / feedback(body)` (타입 `AiAnswer | AiFallback`, `Commute | CommuteFallback`), `<AiPanel id name area floor? asking? onClose />`
- 정한 것: 버튼 "AI에게 물어보기"는 `AreaBody` 맨 아래(최근 거래 다음). `JudgeForm`은 판정 결과가 나오면 `onJudged(asking)`로 호가를 올려 주고, 입력을 바꾸면 `undefined`. 패널은 넓은 화면 `panel panel-right ai-panel`(단지 패널 위에 겹침), 좁은 화면은 같은 클래스가 이미 아래 시트. 직장 입력은 `sessionStorage` `jegap_workplace`에만. 답을 기다리는 동안 뼈대 화면. 근거 칩을 누르면 AI 패널을 닫고 단지 패널의 그 칸(`target`)으로 스크롤. 직장을 넣은 뒤 B를 누르면 B 답 아래에 C 카드를 함께(B 요청에는 직장을 넣지 않음, 설계 4-3). 대체 문구는 6-4 그대로, 통근 실패는 ODsay `msg`. 아래에 "AI 답변은 실거래 통계 설명이며 감정평가 · 투자 권유가 아닙니다". 프록시 `'/api/ai'` → `JEGAP_AI_URL ?? 'http://127.0.0.1:8001'`을 `'/api'`보다 먼저
- 개인정보 안내(`copy.ts` `privacyRows`)의 "AI 상담 대화 · 피드백 글 / 30일 뒤 자동 삭제" 행을 1단계 사실로 바꾼다: "AI 상담(버튼) 답 — 단지 · 평형 · 층 · 호가 비교 결과로 만든 글과 좋아요 / 싫어요를 저장, 입력한 글 · 접속 정보는 함께 보내지 않음", "직장 위치 — 저장하지 않음(경로 계산에만 쓰고 버림)", "AI 답을 만들 때 근거 숫자가 Anthropic(Claude)으로 전송되며 Anthropic은 30일 안에 지움". 바꾼 문구는 단계 끝에 사용자 확인

- [ ] **Step 1: 실패 테스트 (`flow.spec.ts`)**, `fake()`에 `/api/ai/*` 녹화 응답 추가: `AI 패널 — 왜 이 가격 답과 근거 칩`, `한도 소진이면 안내 문구 · 단지 패널 숫자 그대로`, `숫자 검사 실패 안내`, `통근 카드 · 경로 없음 안내`, `닫으면 단지 패널로 · 초점 돌아옴`, `근거 칩 → 단지 패널 그 칸`, `직장 넣고 B → B 답 아래 통근 카드 · B 요청 본문에 직장 없음`, `좋아요를 누르면 feedback 요청 한 번`. 네 화면 조합(넓은 · 좁은 × 밝게 · 어둡게)
- [ ] **Step 2:** `npm run e2e` → 새 테스트 FAIL
- [ ] **Step 3:** 구현
- [ ] **Step 4:** `npm run lint` · `npm test` · `npm run build` · `npm run e2e` → 모두 PASS (lint 오류 0, 경고는 새로 늘지 않음)
- [ ] **Step 5:** 로컬 세 서비스(분석 :8000 · ai :8001 · vite)로 화면을 직접 띄워 버튼 C(ODsay · 카카오, 0원)만 실제로 확인. 버튼 A · B는 Task 11에서

### Task 10: 평가 세트 · 평가 실행기 · CI 평가 게이트

**Files:**
- Create: `backend/ai-service/eval/items.jsonl`(30문항), `backend/ai-service/eval/evidence/*.json`, `backend/ai-service/eval/build_items.py`, `backend/ai-service/eval/run_eval.py`, `backend/ai-service/eval/judge.md`, `.github/workflows/ci-ai-eval.yml`
- Test: `backend/ai-service/tests/test_eval_runner.py`

**Interfaces:**
- Consumes: Task 4 검사 함수, Task 6 `llm.generate`, Task 5 근거 함수
- Produces: `run_eval.py --n 20|30 --repeat 3 --model claude-haiku-5-5 --out <path>` → 문항별 결과 + 요약 JSON(숫자 정확도 · 금지 표현 수 · 채점 항목별 비율 · 비용 · 지연 p50 / p95 · 캐시 읽기 토큰), 기준 미달이면 종료 코드 1
- 문항(설계 9-1 버튼 부분): A · B × 단지 15곳 = 30. 단지는 비교 가능 / 참고용 · 고가 / 중저가 · 신축 · 100세대 미만 · 호가 있음 / 없음이 섞이게(`build_items.py`가 로컬 분석 API로 근거를 만들어 `evidence/`에 저장 — 0원, 평가 때는 분석 API · DB 없이 돈다)
- **기준 (결과 보기 전에 고정, v4-design 4-5 · ai-design 9-1)**: 3회 모두 — 숫자 대조 100% · 금지 표현 0건 · A의 원인 단정 0건, 질문에 답함 · 자연스러운 한국어 각 90% 이상 **[제안 — 단계 끝 사용자 확인]**. 원인 단정 · 답함 · 자연스러움은 Haiku 5.5 채점(`judge.md`, 예 / 아니요 + 한 줄 이유), 확정 실행 때는 표본 10개를 사람이 같이 본다
- CI 게이트: `prompts/**` · `ai_config.toml` · `eval/**` · `app/llm.py` · `app/guard.py`가 바뀐 push에서만, 20문항 × 3회, GitHub 비밀값 `ANTHROPIC_API_KEY`(사용자가 저장소 설정에 넣음 — 넣기 전에는 이 workflow가 "키 없음"으로 실패한다고 README에 적음)

- [ ] **Step 1: 실패 테스트 `test_eval_runner.py`**(가짜 클라이언트, 0원): 기준을 모두 넘으면 종료 코드 0, 숫자 하나 틀리면 1, 채점 응답 파싱, 요약에 비용 합 · p95
- [ ] **Step 2:** `uv run --no-sync pytest backend/ai-service/tests/test_eval_runner.py -q` → FAIL
- [ ] **Step 3:** 구현 + `build_items.py` 실행(0원)으로 `evidence/` 30개
- [ ] **Step 4:** 같은 명령 → PASS
- [ ] **Step 5: (돈 듦 — 사용자 승인 뒤)** 예상 금액을 보여 주고 승인 받은 뒤 `run_eval.py --n 30 --repeat 3`. 추정: 답 90번 × 약 $0.0007 + 채점 90번 × 약 $0.0006 ≈ **$0.12 (약 170원)**, 멈춤 기준 $0.50. 통과하면 Haiku 확정. 못 넘으면 원인을 숫자 검사 / 프롬프트 / 모델로 나눠 보고하고, 프롬프트를 고칠지 Sonnet 5.5로 같은 세트를 돌릴지(추정 약 $2.4) 사용자에게 묻는다

### Task 11: 실제 연결 확인 · 측정 (돈 듦 — 사용자 승인 뒤)

**Files:**
- Modify: `docs/v4-design.md` (4-3 · 4-4 숫자, 5-10 결과), `docs/ai-design.md` (결과 절)

- [ ] **Step 1 (0원):** Langfuse `auth_check` 통과 확인
- [ ] **Step 2 (승인 뒤, 추정 $0.02 미만):** 로컬 세 서비스로 버튼 A · B를 단지 몇 곳에서 실제로 → Langfuse에 generation · 비용이 보이고 세션 id · IP가 없는지, 두 번째 요청이 `cached`인지, `cache_read_input_tokens`가 0보다 큰지(시스템 프롬프트가 Haiku 5.5 최소 캐시 길이 512토큰을 넘는지) 확인
- [ ] **Step 3 (승인 뒤, 같은 예산 안):** `ai_config.toml`의 `daily_usd`를 잠시 `0.0005`로 낮춰 두세 번 눌러 실제로 `limit`이 나오는지 확인하고 되돌림
- [ ] **Step 4:** Task 10 결과 + 이 단계 실측(1회 비용 평균 · 90% 값, 캐시 적중률, 지연 p50 · p95, Langfuse 단위 수, 검사에 걸린 비율)으로 v4-design 4-3 · 4-4 표의 Haiku 숫자를 실측으로 바꾸고, IP 한도를 `하루 가능 수 ÷ 8`로 다시 계산해 `ai_config.toml`에 반영

### Task 12: 문서 · 기록 · 커밋 (단계 끝)

**Files:**
- Modify: `docs/v4-design.md` (4-4 · 5-1 카운터 Redis → Postgres `ai.usage_daily`, 7-6 · 7-7 · 834줄 "Langfuse 30일 자동 삭제" → 1단계는 사용자 글을 보내지 않음 · 2단계에서 정함, 7-8 1차 = (가) 정책 이벤트 표, 5장 비밀값 표에 `JEGAP_AI_DB_PASSWORD` · `JEGAP_AI_IP_SALT` · `LANGFUSE_BASE_URL`), `docs/ai-design.md` (2장 추적 행 · 8장 질문 · 답 원문 행 같은 정정, 1단계 결과), `docs/web-design.md` 4-4 (AI 버튼 보임), `docs/glossary.md` (금지어 목록 = `backend/ai-service/prompts/banned.txt`), `README.md` (AI 상담 한 줄 · 실행 방법에 ai-service), `infrastructure/README.md` (로컬 실행 순서에 ai-service :8001)

- [ ] **Step 1:** 위 문서 수정. 바뀐 표현을 저장소 전체에서 한 번 더 검색(`30일 뒤 자동 삭제` · `Redis` · `개발용 키`)
- [ ] **Step 2:** 모든 테스트 한 번에: `uv run --no-sync pytest backend -q`, `cd frontend/web && npm run lint && npm test && npm run build && npm run e2e`
- [ ] **Step 3:** 사용자에게 보고 — 결과 · 측정값 · 바꾼 개인정보 안내 문구 · Ruling 목록. 커밋 · push는 사용자가 말할 때 (메시지에 Claude 표기 없음), Notion · 메모리 갱신
