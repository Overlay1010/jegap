# 경기 · 인천 화면 열기 구현 계획

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 서울 · 경기 · 인천을 단추로 고르고 옆 지역까지 이어진 지도 · 검색 · 단지 패널에서 예상 거래가 · 배정 학교 · 비슷한 단지 · 4주 집값 · 정책을 본다. AI 상담은 평가를 통과한 뒤 연다.

**Architecture:** 파이프라인이 비어 있던 칸(동 번호 · 배정 학교 · 비슷한 단지 · 4주 집값 · 정책)을 채우고, analysis-service가 DB의 네 유형을 `kind`(아파트 · 오피스텔)와 `area`(서울 · 경기 · 인천)로 바꿔 내보낸다. 화면은 고른 지역의 자료를 지금처럼 받고, 옆 지역은 작은 요약으로 그리다가 확대할 때만 단지 자료를 받는다.

**Tech Stack:** Python 3.13 · pandas · shapely · psycopg · FastAPI · Postgres 17 · React 19 · Leaflet · Playwright. 새 패키지 없음.

**Spec:** [2026-12-29-capital-screens-design.md](../specs/2026-12-29-capital-screens-design.md)

## Global Constraints

- 지역 값은 `seoul` · `gyeonggi` · `incheon`, 기본값 `seoul`. 단지 번호 앞 두 자리 11 · 41 · 28로 **서버만** 정한다. 화면은 번호를 해석하지 않는다
- `area` 없이 부른 API는 지금과 같은 서울 값을 준다. `area` 없는 예전 주소는 그대로 열린다
- 서울 값은 한 행도 달라지지 않는다: 지도 두 유형, 비슷한 단지, 배정 학교, 4주 집값 순위
- 색 5단계는 고른 지역 기준. 서울을 고르면 지금과 같은 색
- 눌러도 아무 일 없는 단추 · 링크를 만들지 않는다. 경기 · 인천에 '서울 25개 구' · '서울 전체' · 서울 전역 정책이 나오지 않는다
- 화면 문구는 `frontend/web/src/copy.ts` 한 곳. 옆으로 넘기는 줄을 쓰지 않는다. 아파트 '세대' · 오피스텔 '실'
- `data/` 원본을 덮어쓰지 않는다. 키 값을 출력하지 않는다. 시험에 `DISCORD_WEBHOOK_URL`을 넘기지 않는다
- 새 동작은 시험을 먼저 쓰고 실패를 본 뒤 만든다
- 커밋은 묶음 끝(Task 3 · 5 · 8 · 9 뒤)에 **사용자가 말할 때만**, 브랜치 develop, Claude 표기 없음. 서버 켜기 · main 올리기는 이 계획에 없다
- 돈이 드는 실행은 Task 9의 AI 평가 하나뿐이고, 금액을 보여 주고 승인받은 뒤에만 한다

## Review Focus

1. **서울 판을 새로 내면 경기 · 인천 학교와 4주 집값이 지워지는 것** → Task 2 `test_seoul_edition_keeps_other_areas`
2. **경기와 인천 지도가 서로 바뀌어 나오는 것**(판 이름이 같아 담아 둔 열쇠가 겹침) → Task 4 `test_gyeonggi_and_incheon_maps_do_not_mix`
3. **서울에서 검색으로 하남 단지를 열고 닫았을 때** 옛 지역 색으로 돌아가는 것 → Task 6 e2e `다른 지역 단지를 검색해 열고 닫으면 그 지역에 남는다`
4. **경기 자료를 받다가 실패했을 때** 서울 말풍선까지 사라지는 것 → Task 7 e2e `옆 지역 자료를 못 받아도 고른 지역은 그대로다`
5. **화면을 거치지 않고 경기 단지로 AI를 부르는 것** → Task 5 `test_closed_area_never_calls_claude`

---

### Task 1: 경계 · 배정 학교 자료

**Files:**
- Modify: `backend/pipeline/jegap_pipeline/collect/boundary.py`, `backend/pipeline/jegap_pipeline/schools.py`, `backend/pipeline/Dockerfile`, `backend/pipeline/Dockerfile.dockerignore`, `frontend/web/scripts/copy-boundary.mjs`
- Create: `data/external/boundary/{gyeonggi,incheon}_{gu,dong}.geojson`, `data/capital/school_zone.parquet`, `data/capital/school_patch.csv`(학교명 · 시군구 · 위도 · 경도 · 출처)
- Test: `backend/pipeline/tests/test_serving_rows.py`

**Interfaces — Produces:**
- `boundary.AREAS = {"seoul": "11", "gyeonggi": "41", "incheon": "28"}`, `fetch(layer: str, code_field: str, prefix: str) -> list[dict]`
- `schools.zones(zone_zip: Path, link_csv: Path, offices: list[str]) -> DataFrame` (지금 `seoul_zones`를 넓힌 것, 칸은 그대로)
- `schools.capital_schools(schools: DataFrame, patch: DataFrame) -> DataFrame[name, area, gu, lat, lon, year]` — 최근 연도의 경기 · 인천 초등학교 + 보충 좌표, 같은 지역 안에서 이름이 겹치면 `삼성초등학교(안양시)`
- `schools.assigned_capital(cx: DataFrame[complex_id, lat, lon, area], table: DataFrame, zones: DataFrame) -> DataFrame[complex_id, assigned_school, assigned_m, zone_date]`

- [ ] **Step 1: 실패하는 시험.** 정사각형 구역 둘과 이름이 같은 학교 둘로:
  - `test_same_name_schools_carry_their_city`: `capital_schools`가 `["삼성초등학교(안양시)", "삼성초등학교(파주시)"]`를 내고, 안양 구역 안의 단지에는 가까운 `삼성초등학교(안양시)`가 붙는다
  - `test_school_without_coordinates_shows_name_only`: 좌표가 없는 학교는 `assigned_school == "새초등학교"`, `assigned_m`은 빈 값, `capital_schools` 표에는 없다
  - `test_seoul_still_stops_on_missing_school`: 지금의 `assigned`는 여전히 `ValueError`
- [ ] **Step 2: 실패 확인.** `pytest backend/pipeline/tests/test_serving_rows.py -q` → 새 시험이 이름 없음으로 실패
- [ ] **Step 3: 구현.** `assigned`의 점 · 도형 찾기를 두 함수가 함께 쓴다
- [ ] **Step 4: 자료 만들기.** 경계는 VWorld에서 받고, 좌표 없는 학교 26곳은 카카오 주소 찾기(무료)로 채운다. 이름과 시군구가 모두 맞는 결과만 넣고, 못 찾은 곳은 목록으로 남긴다
- [ ] **Step 5: 자료 확인.**
  - 서울 경계 두 파일은 `git diff` 0
  - 경기 · 인천 시군구 경계 이름 = `data/capital/gu.parquet`에서 `있음`인 이름(시도 뺀 것) 모두 포함
  - 구역 도형을 줄이기 전후로 9,970단지의 배정 학교가 모두 같고, 구역 안 단지가 9,960곳
  - 새 파일 크기를 재서 합이 10MB를 넘으면 **멈추고 묻는다**
- [ ] **Step 6: 이미지 · 웹 연결.** `!data/capital`은 이미 열려 있으므로 `Dockerfile`의 seed 확인 줄에 `school_zone.parquet` 있음을 더하고, `copy-boundary.mjs` 목록에 새 경계 4개를 더한다. `npm run build` 뒤 `dist/boundary`에 6개

### Task 2: DB 칸과 판 쓰기

**Files:**
- Modify: `backend/pipeline/jegap_pipeline/schema.sql`, `backend/pipeline/jegap_pipeline/serving.py`
- Test: `backend/analysis-service/tests/test_migrate.py`, `backend/analysis-service/tests/test_publish.py`

**Interfaces — Produces:**
- `serving.school.area text NOT NULL DEFAULT 'seoul'`, 기본 키 `(area, name)`
- `serving.region_flow_weekly.area text NOT NULL DEFAULT 'seoul'` (기본 키 `(week, gu)`는 그대로 — 시군구 이름은 서울과 겹치지 않는다)
- `serving.complex.index_region text` — 집값 지수를 쓴 지역 이름. 자기 시군구면 비움
- `serving.OWN_AREAS = {"apartment": ["seoul"], "capital": ["gyeonggi", "incheon"]}`; `publish(...)`는 학교 · 4주 집값을 자기 지역 행만 지우고 쓴다. 정책은 지금처럼 통째(쓰는 곳이 서울 판 하나)

- [ ] **Step 1: 실패하는 시험.**
  - `test_school_key_becomes_area_and_name`: 예전 기본 키 `(name)`인 표에 migrate를 두 번 돌려도 되고, 같은 이름을 `seoul`과 `gyeonggi`로 넣을 수 있으며, 있던 행은 `seoul`
  - `test_seoul_edition_keeps_other_areas`: `capital` 판(학교 1 · 4주 집값 1) → `apartment` 판 → 두 지역 행이 모두 남는다. 순서를 바꿔도 같다
  - `test_old_refresh_can_still_write_schools`: `area` 칸을 적지 않은 `INSERT INTO serving.school`이 된다
- [ ] **Step 2: 실패 확인.** 임시 DB(`jegap-tmp-db`)를 띄우고 `pytest backend/analysis-service/tests/test_migrate.py backend/analysis-service/tests/test_publish.py -q`
- [ ] **Step 3: 구현.** 기본 키는 `DO $$` 안에서 지금 키가 `(name)`일 때만 바꾼다. `publish`의 `ON CONFLICT` 칸 목록에 `index_region`을 더하고, 그 칸이 없는 표(서울 · 오피스텔)는 빈 값
- [ ] **Step 4: 통과 확인.** 같은 명령, 기존 시험까지 모두 통과

### Task 3: 경기 · 인천 판의 빈 칸 채우기

**Files:**
- Modify: `backend/pipeline/jegap_pipeline/capital.py`, `backend/pipeline/jegap_pipeline/capital_officetel.py`, `backend/pipeline/jegap_pipeline/monthly.py`, `backend/pipeline/jegap_pipeline/run.py`, `backend/pipeline/jegap_pipeline/serving.py`, `packages/apt-core/src/apt_core/region_flow.py`, `packages/apt-core/src/apt_core/capital.py`
- Test: `backend/pipeline/tests/test_capital_edition.py`, `backend/pipeline/tests/test_serving_rows.py`, `packages/apt-core/tests/test_region_tags.py`, `packages/apt-core/tests/test_capital.py`

**Interfaces:**
- Consumes: Task 1의 `capital_schools` · `assigned_capital`, Task 2의 칸
- Produces:
  - `region_flow.compute(sale, jeonse, supply_demand, regions: dict[str, str] = SEOUL_REGION_MAP, top_n: int = 8)`
  - `capital.own_index(raw_weekly, areas) -> dict[str, str]` — 시군구 → 실제로 쓴 지수 지역 이름(`경기` · `인천`, 자기 지수면 빠짐)
  - `capital.zone_changes(every, zones) -> DataFrame[announce_date, effective_date, policy_category, direction, target_gu]` — 지금 `permit` 안에 있는 계산을 떼어 낸 것
  - `serving.zone_event_rows(permit_zones: DataFrame, gus: list[str]) -> DataFrame` — `event_rows`와 같은 칸, `event_id`는 `G001`부터
  - `jegap_pipeline.capital.flow_rows(raw_dir, areas) -> DataFrame`(Task 2의 칸 + `area`), `capital.similar_rows(x, cx) -> DataFrame`

- [ ] **Step 1: 실패하는 시험.**
  - `test_ri_name_keeps_town_code`: `안중읍 현화리` 단지의 `dong`은 그대로, `dong_code`는 지번 앞 8자리
  - `test_index_region_only_for_counties_without_index`: 양평군 → `경기`, 강화군 → `인천`, 수원시 장안구 · 화성시 동탄구 → 비움
  - `test_flow_rank_is_counted_inside_the_area`: 경기 3곳 · 인천 2곳 지수로 두 지역 모두 1위가 있고, 지수 없는 군은 행이 없다. `top_n`은 경기 14 · 인천 3
  - `test_seoul_flow_unchanged`: 지금 자료로 새 `compute`의 결과가 예전 결과와 같다(기존 `gu_trend_weekly` 비교 시험이 그대로 통과)
  - `test_similar_stays_in_the_same_gu`: 5곳, 자기 자신 없음, 모두 같은 시군구, `scope`는 `same_gu`만
  - `test_zone_events_have_plain_names_and_sources`: 2025-10-15 행 이름이 `토지거래허가구역 지정`, 2026-12-18 연장 행이 12개 시군구를 모두 담고(기흥 · 동탄 · 구리는 2026-07 지정이라 기한이 다르다) 이름이 `토지거래허가구역 연장`, 모든 행에 `source_url`
  - `test_permit_model_inputs_unchanged`: `permit`의 결과가 떼어 내기 전과 같다(기존 `test_capital.py` 통과)
- [ ] **Step 2: 실패 확인.** 네 파일을 나눠 함께 돌린다
- [ ] **Step 3: 구현.** 비슷한 단지는 모델 입력 `x`의 단지별 첫 행(`역세권거리_m` · `주요일자리거리_m` · `전용_중위` · `소형60이하_비중` · `대형85초과_비중` · `평균층` · `세대수` · `최근접초_거리_m` · `반경1km_입시교과학원수` · `최근접학원가_거리_m`)과 `기준연식 = 기준일 연도 − 건축년도`로 `similar.fit_space` · `neighbors`를 그대로 부르고 `같은 구`만 남긴다. 오피스텔은 `of.neighbors(b)`. 연장 줄은 지정 표 비고의 `YYYY-MM-DD 발표로 시작~끝 연장`에서 만든다. 정책 줄은 서울 판을 내는 두 곳(`monthly` · `run`)에서 `event_rows`에 이어 붙인다
- [ ] **Step 4: 통과 확인 + ruff**
- [ ] **Step 5: 실제 자료로.** 임시 DB에 `--day 2026-12-25`로 네 판을 낸다(약 10분, 코어 4개 · `nice -n 19`). 확인: 동 번호 빈 곳 0 · 배정 학교 9,960곳 안팎(다르면 까닭) · 아파트 단지마다 비슷한 단지 5곳 · 4주 집값 시군구 경기 44 + 인천 9 · 서울 25개 구 행은 전과 같음. 경기 · 인천 예상 가격 587,883행과 125,183행이 전과 같은지, 서버 한도(4608Mi) 안인지 잰다

### Task 4: API에 지역 넣기

**Files:**
- Modify: `backend/analysis-service/app/main.py`
- Create: `backend/analysis-service/tests/test_areas.py` (빈 시험용 DB에 서울 2 · 경기 3 · 인천 1단지와 오피스텔 1동을 넣는다 — CI에는 경기 · 인천 판이 없다)

**Interfaces — Produces** (화면이 쓰는 모양):
- `GET /api/map?kind&area` → 지금 모양 + `area`; `breaks`는 그 지역 값으로
- `GET /api/map/summary?kind` → `{kind, areas: [{area, value, n, base_date}], cities: [{area, city, value, n}], gu: [{area, gu, value, n}]}`; 판이 없는 지역은 없다
- `GET /api/complexes?q&area` → `items[].area`, `regions[] = {area, gu, dong, city}`(시 이름으로 찾은 것은 `gu`가 `수원시`, `city: true`), `schools[].area`
- `GET /api/complexes/{id}` → `complex.kind`는 `apartment | officetel`, `complex.area`
- `GET /api/regions/{gu}/flow?area` → 지수가 없는 군은 404가 아니라 `weeks: []` + 정책; `rank_of`(그 지역에서 순위를 센 곳 수)
- `POST /api/judgments` → `explain.index_region`(없으면 null)
- `GET /api/schools/{name}/complexes?area`, `GET /api/meta?kind&area`

- [ ] **Step 1: 실패하는 시험.**
  - `test_calls_without_area_stay_seoul`: 지도 · 검색 · 학교 · meta가 서울만 준다(검색어 `위례`로도)
  - `test_gyeonggi_and_incheon_maps_do_not_mix`: 두 지도를 번갈아 두 번씩 불러 단지 번호 앞자리와 ETag가 서로 다르다
  - `test_summary_matches_maps`: 요약의 시군구 값 = 각 지도의 시군구 값, `수원시` 값 = 4개 구 단지를 합친 가운데 값
  - `test_summary_hides_unpublished_area`: `capital` 판을 빼면 `areas`가 서울뿐, 그때 `/api/map?area=gyeonggi`는 503, 모르는 지역은 400
  - `test_towns_group_ri`: 같은 읍의 두 리 단지가 동 행 하나(`안중읍`), 단지 행의 `dong`은 리까지
  - `test_search_puts_chosen_area_first`: 같은 이름 단지가 `area=gyeonggi`면 경기 먼저, `수원`을 찾으면 첫 지역이 `수원시`
  - `test_kind_never_leaks`: 모든 응답에 `capital`이라는 글자가 없다
  - `test_capital_officetel_recent_trades_marked`, `test_capital_apartment_recent_trades_marked`: "아직 계산에 안 들어감" 표시가 판이 실제로 쓴 거래와 같다. 먼저 `jegap_pipeline.capital`이 쓰는 거래 범위를 읽고 기대값을 적는다
  - `test_flow_for_county_without_index`: 양평군은 `weeks == []`이고 정책은 있다. 경기에 서울전역 정책이 없고, 서울에 `G…` 정책이 없다
- [ ] **Step 2: 실패 확인.** `pytest backend/analysis-service/tests/test_areas.py -q`
- [ ] **Step 3: 구현.** `DB_KIND = {("apartment","seoul"): "apartment", ("officetel","seoul"): "officetel", ("apartment","gyeonggi"): "capital", …}` 하나로 바꾸고, 밖으로 나가는 곳은 `_public(row)` 한 함수를 지난다. 담아 두는 열쇠와 ETag에 `area`
- [ ] **Step 4: 통과 확인.** 새 시험 + `test_api.py` 전체(임시 DB에 판이 있을 때)
- [ ] **Step 5: 서울 비교.** 고치기 전 커밋과 고친 뒤의 `/api/map` 두 유형을 받아 `area`를 뺀 나머지가 글자까지 같은지, 요약 응답 크기와 첫 계산 시간을 잰다

### Task 5: AI 서버의 문

**Files:**
- Modify: `backend/ai-service/jegap_ai/commute.py`, `backend/ai-service/jegap_ai/main.py`, `backend/ai-service/jegap_ai/config.py`, `backend/ai-service/ai_config.toml`, `backend/ai-service/jegap_ai/analysis.py`, `backend/ai-service/jegap_ai/ask.py`, `backend/ai-service/jegap_ai/evidence.py`
- Test: `backend/ai-service/tests/test_ask.py`, `backend/ai-service/tests/test_answer.py`, `backend/ai-service/tests/test_evidence.py`

**무엇을 막나:** Claude를 부르는 길(자유 질문)만 막는다. "왜 이 가격이에요?" · "신혼부부에게 어때요?"는 서버가 쓴 문장, "내 직장까지는?"은 카카오 · ODsay라 평가가 필요 없어 세 지역 아파트에서 바로 연다.

**가는 방법 (사용자 2026-12-29 "여기서 얼마나걸리고 어떻게가는건지??집에서"):** 지금은 노선 이름만 나온다. 타고 내리는 역 · 정거장 수 · 출구를 단계로 보여 준다. 실제로 불러 확인: 분당 → 강남역 30분(602번 버스 → 판교역에서 신분당선 → 강남역 1번 출구), 인천 송도 → 강남역 94분, 안중읍 → 강남역 132분.

**Interfaces — Produces:** `ai_config.toml`의 `areas = ["seoul"]`; `Closed(Unavailable)` — 자유 질문을 열지 않은 지역이거나 아파트가 아닌 단지; `Analysis.flow(gu, area)`; 통근 응답에 `steps: [{mode: "walk" | "subway" | "bus", minutes, line, start, end, stops, exit}]`(걷기는 `mode` · `minutes`만, 0분 걷기는 뺀다)

- [ ] **Step 1: 실패하는 시험.**
  - `test_closed_area_never_calls_claude`: 경기 아파트 · 서울 오피스텔로 `/api/ai/ask`와 `/api/ai/answer`를 부르면 `{"fallback": "error"}`(통근은 그대로 답함), 가짜 Claude 호출 0, 질문 한도 차감 0
  - `test_server_sentences_and_commute_work_in_every_area`: 경기 아파트에서 두 서버 문장과 통근이 답한다
  - `test_route_steps_name_the_stations`: 녹화한 ODsay 응답(분당 → 강남역)에서 `걷기 1분 → 602번 버스 12분 → 걷기 2분 → 신분당선 판교 → 강남 4정거장 12분, 1번 출구 → 걷기 3분`. 역 이름이 없는 응답도 멈추지 않는다
  - `test_flow_sentence_counts_inside_area`: 경기 근거 문장이 `경기 44곳 중 3위`, 서울은 `서울 25개 구 중 …` 그대로
  - `test_index_region_is_named_in_the_explanation`: 양평군 단지의 설명이 `경기 집값 변화`
- [ ] **Step 2 ~ 4:** 실패 확인 → 구현 → `pytest backend/ai-service/tests -q` 전체 통과. 지시문은 이 단계에서 바꾸지 않는다

### Task 6: 화면 — 지역 단추 · 주소 · 검색 · 패널

**Files:**
- Modify: `frontend/web/src/{route.ts,api.ts,App.tsx,SearchBox.tsx,copy.ts,app.css}`, `frontend/web/src/screens/{Home,ListPanel,ComplexPanel,AiPanel}.tsx`
- Test: `frontend/web/src/route.test.ts`, `frontend/web/e2e/flow.spec.ts`, 새 고정 응답 `frontend/web/e2e/fixtures/{summary,o-summary,gg-map,gg-profile,gg-fair,gg-trades,gg-flow,gg-judge,search-위례,search-수원}.json`(Task 3의 임시 DB에서 녹화)

**Interfaces — Produces:**
- `route.ts`: `type Area = 'seoul' | 'gyeonggi' | 'incheon'`; home · region · school에 `area?: 'gyeonggi' | 'incheon'`(서울이면 칸이 없다)
- `api.map(kind, area)`, `api.summary(kind)`, `api.search(q, area)`, `api.flow(gu, area)`, `api.school(name, area)`
- `App`이 `area`를 하나 들고 있다: home · region · school은 주소에서, 단지는 마지막으로 고른 지역(주소로 바로 들어온 때만 단지의 지역)
- `copy.ts`: `T.areas`, `T.topScope(base, kind, area)`, `T.examples[area]`, `T.searchNone(areas)`, `T.flowRank(r, n, area)`, `T.step2(region, …)`

- [ ] **Step 1: 실패하는 시험.** `route.test.ts`: `area` 왕복, 모르는 값은 서울, 예전 주소 6개가 그대로. e2e:
  - `지역 단추로 경기를 고르면 첫 화면 말 · 예시 · 기준이 경기로 바뀐다`
  - `다른 지역 단지를 검색해 열고 닫으면 그 지역에 남는다`(위례롯데캐슬 → 닫기 → 주소 `area=gyeonggi`)
  - `지도에서 옆 지역 단지를 눌러도 고른 지역은 그대로다`
  - `검색 결과에 시도 이름이 붙고 수원시를 고르면 4개 구가 함께 나온다`
  - `경기 단지 패널: 배정 학교 · 4주 집값(경기 44곳 중) · 정책은 있고 서울 전체 탭은 없다`
  - `경기 단지 AI 창: 가격 이유 · 신혼부부 · 직장까지는 되고 자유 질문 칸은 없다`
  - `직장까지 가는 길이 타는 곳 · 내리는 곳 · 출구까지 단계로 나온다`(넓은 화면 · 휴대폰)
  - `지수가 없는 군은 4주 집값 줄이 없고 정책만 있다`
  - `좌표를 모르는 배정 학교는 링크가 아니다`
  - `경기 · 인천 판이 없으면 지역 단추가 없다`, `요약이 404여도 서울 화면이 그대로다`
  - `휴대폰에서 로고 · 지역 · 유형이 한 줄이고 옆으로 넘치지 않는다`, `휴대폰에서도 밝기를 바꿀 수 있다`
- [ ] **Step 2: 실패 확인.** `npm test`, `npx playwright test -g "지역 단추"`
- [ ] **Step 3: 구현.** 검색에서 다른 지역을 고르면 `swap`으로 지금 주소의 `area`를 바꾼 뒤 `go`로 연다 — 닫기(뒤로 가기)가 그대로 맞는다. `FlowCard` · 자유 질문 칸 · '서울 전체' 탭은 `area`로 가른다. 자유 질문을 여는 지역 목록은 `AiPanel.tsx`의 상수 하나(`['seoul']`)
- [ ] **Step 4: 통과 확인.** `npm run lint`, `npm test`, `npx playwright test`(네 화면, 지금 있는 시험 포함 모두 통과)

### Task 7: 화면 — 이어진 지도

**Files:**
- Modify: `frontend/web/src/map/{MapView.tsx,pins.ts,map.css}`, `frontend/web/src/App.tsx`
- Test: `frontend/web/src/map/pins.test.ts`, `frontend/web/e2e/flow.spec.ts`

**Interfaces:**
- Consumes: Task 6의 `Area` · `api.summary` · `api.map`
- Produces: `pins.ts` — `farPins(summary, area) -> {id, area, gu?, label, value, n}[]`(확대 10.5 미만), `areasInView(bounds, zoom, boxes) -> Area[]`(확대 12 이상에서만), `byArea(rows, area)`(고른 지역 먼저, 그다음 단지 수)

- [ ] **Step 1: 실패하는 시험.** `pins.test.ts`:
  - 경기를 고르고 멀리서: `수원시` 하나, 서울 · 인천 하나씩. 서울을 고르고 멀리서: 25개 구 + 경기 시 · 군 + 인천 하나
  - 확대 11.9에서는 옆 지역을 받지 않고, 12.5에서 위례(37.478, 127.145)를 보면 `['seoul', 'gyeonggi']`
  - 겹칠 때 고른 지역이 먼저 자리를 잡는다
  
  e2e:
  - `위례를 확대하면 송파구와 하남 · 성남 단지가 함께 보인다`
  - `옆 지역 자료를 못 받아도 고른 지역은 그대로다`
  - `서울 첫 화면에서는 경기 단지 자료를 받지 않는다`(요청 목록 확인)
  - `수원시 말풍선을 누르면 수원시 목록이 열린다`, `서울 말풍선을 누르면 서울로 바뀐다`
- [ ] **Step 2: 실패 확인**
- [ ] **Step 3: 구현.** 시군구 경계는 세 지역 모두 처음에, 동 경계는 확대 12 이상이거나 지역 화면일 때 화면에 걸친 지역만. 색 경계는 늘 고른 지역의 `breaks`, 범례에 `색 기준: 경기`. 지도 최소 확대 8. 첫 맞춤에서 강화군 · 옹진군은 뺀다. 받은 옆 지역 자료는 유형이 바뀔 때까지 들고 있는다
- [ ] **Step 4: 통과 확인.** Task 6 Step 4와 같은 명령

### Task 8: 실제 자료로 전체 확인

**Files:** Modify `docs/web-design.md`, `docs/v4-design.md`, `README.md`(범위가 바뀐 줄만)

- [ ] **Step 1:** 임시 DB의 네 판으로 API와 웹을 띄워 넓은 · 좁은 화면 × 밝게 · 어둡게 × 아파트 · 오피스텔을 직접 본다: 세 지역 첫 화면, 위례, 안중읍, 과천 · 양평 · 강화 단지, 이름이 겹치는 학교, 검색 `위례` · `수원` · `중앙동`
- [ ] **Step 2: 같은 값 확인.** 경기 · 인천 단지 40곳에서 지도 · 목록 · 패널 · 요약 값이 같다
- [ ] **Step 3: 속도.** 휴대폰 4G 조건으로 서울 첫 말풍선까지 시간을 고치기 전 커밋과 3번씩 잰다. 0.5초 넘게 늘면 줄일 방법을 찾는다. 받은 양도 적는다
- [ ] **Step 4: 메모리.** 지도 여섯 벌과 요약 둘을 담은 analysis-service를 배포 한도로 띄워 잰다
- [ ] **Step 5: 전체 시험.** 파이프라인 · 분석 · AI · apt-core · 웹을 나눠 함께 돌리고 ruff · lint. 갱신 이미지를 빌드해 seed 확인이 통과하는지 본다
- [ ] **Step 6:** 화면 그림을 사용자에게 보내고(오피스텔 · 어두운 화면 포함), 문서와 노션을 고친다

### Task 9: 자유 질문 열기 (유료 평가 — 승인 뒤)

**Files:**
- Modify: `backend/ai-service/prompts/ask.md`, `backend/ai-service/jegap_ai/ask.py`(주제 밖 안내), `backend/ai-service/eval/run_ask.py`, `backend/ai-service/ai_config.toml`, `frontend/web/src/screens/AiPanel.tsx`, `docs/ai-design.md`
- Create: `backend/ai-service/eval/ask_items_capital.jsonl`
- Test: `backend/ai-service/tests/test_ask.py`, `backend/ai-service/tests/test_ask_eval.py`

- [ ] **Step 1:** 지시문의 "서울 아파트"를 "서울 · 경기 · 인천 아파트"로, "서울 밖이거나 아파트가 아닌 집"을 "서울 · 경기 · 인천 밖이거나 아파트가 아닌 집"으로 바꾼다. 다른 문장은 건드리지 않는다
- [ ] **Step 2:** 서울 30문항과 같은 질문 · 같은 종류(15 · 10 · 5)로 경기 · 인천 30문항을 만든다. 단지는 과천 · 분당 · 수원 · 안중읍 · 양평 · 인천 연수구 · 강화에서 고르고, 읍 · 면과 지수 없는 군을 반드시 넣는다. `run_ask.py`에 `--items` 하나를 더한다
- [ ] **Step 3: 0원 확인.** 가짜 Claude로 60문항을 끝까지 돌리고, 근거 문장에 `서울 25개 구`가 경기 · 인천 문항에 없는지 본다
- [ ] **Step 4: 멈추고 승인받는다.** `paid-run-gate` 절차로 표를 보여 준다. 추정: 자유 질문 30문항 × 3회가 한 번에 $0.038 ~ 0.040이었으므로 두 묶음에 약 $0.08, 멈춤 $0.50. ("신혼부부에게 어때요?"와 "왜 이 가격이에요?"는 서버가 쓴 문장이라 평가하지 않는다)
- [ ] **Step 5:** 승인받은 만큼 한 번 돌린다. 기준은 `run_ask.py` 첫머리 그대로. 통과하면 `areas`와 화면 상수를 세 지역으로 바꾸고, 못 미치면 닫아 둔 채 까닭과 다음 비용을 보고한다. 결과는 `docs/ai-design.md`에 남긴다
