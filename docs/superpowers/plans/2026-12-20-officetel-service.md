# 오피스텔 서비스 코드 구현 계획

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 지도에서 아파트 · 오피스텔을 바꿔 보고, 오피스텔 건물을 누르면 층별 예상 거래가 · 80% 범위 · 내가 본 가격 비교 · 규칙 태그 · 비슷한 건물 5곳이 나온다. 값은 노트북 04 · 05 · 06과 같고, 매주 금요일 아파트 다음에 갱신된다.

**Architecture:** 계산은 `apt_core.officetel`(입력 28개 · 모델 · 범위 · 비슷한 건물), 수집과 판 쓰기는 `jegap_pipeline.officetel`. DB는 지금 표를 그대로 쓰고 `complex` · `serving_current`에 유형(`kind`) 칸만 더한다 — 유형마다 판이 하나씩 있다. API는 단지 표의 `kind`로 어느 판을 볼지 정하므로 화면과 API 어디서도 번호를 해석하지 않는다.

**Tech Stack:** Python 3.13 · pandas · LightGBM 4.7.0 · psycopg · FastAPI · React 19 · Playwright. 새 패키지 없음.

**Spec:** [v4-design.md](../../v4-design.md) 1-6(오피스텔 모델 · 범위 · 비슷한 건물), [web-design.md](../../web-design.md) 4-8(다른 주택 유형 규칙), 노트북 [04](../../../notebook/seoul_officetel/04_model.ipynb) · [05](../../../notebook/seoul_officetel/05_interval.ipynb) · [06](../../../notebook/seoul_officetel/06_similar.ipynb).

## 접근 방식 비교 (DB)

| 안 | 내용 | 판단 |
|---|---|---|
| **가. 같은 표 + 유형 칸** | `complex.kind`, `serving_current`가 유형마다 한 줄 | **선택.** 검색에서 두 유형이 함께 나오고 API 질의가 거의 그대로다. 판을 쓸 때 다른 유형을 지우지 않게 네 곳만 고친다 |
| 나. 오피스텔 전용 스키마 | 같은 표를 `officetel.`에 한 벌 더 | 서로 건드릴 일이 없지만 표 정의와 API 질의 15곳쯤이 두 벌이 된다 |
| 다. 오피스텔 전용 API 서비스 | 서비스를 하나 더 | 서버(메모리 8GiB)에 짐만 는다 |

## 하지 않는 것

- 오피스텔 화면의 AI 상담 · 주간 시세 흐름 · 배정 초등학교: AI 근거와 시세 흐름이 아파트 자료(부동산원 아파트 지수)라 그대로 보이면 틀린 말이 된다. 화면은 유형이 아파트일 때만 이 칸을 그린다. AI는 다음 계획
- 최근 거래 보정 B: 오피스텔에서는 효과가 기준에 못 미쳐 쓰지 않음(0.045%p < 0.05, 노트북 04)
- 오피스텔 분류 · 군집 모델: 노트북 06 · v4-design 1-6의 까닭
- 서버 켜기 · 배포: 따로 승인받는다

## Global Constraints

- **번호:** `{구 코드}-O{sha1("구 코드|법정동|지번|건물 이름") 앞 8자리}` (예: `11500-O3f9a1c2b`, 15자). 2026-12-20 확인: 매매 · 전월세에 나온 5,368개 건물에서 겹침 0. 앞 5자리가 구 코드라 `gates.bundles`가 그대로 된다
- **입력:** `o4_lib.COLS` 28개, 설정 `o4_lib.TUNED`, 학습 = 직거래 아님 · 해제 아님 · 계약일 2021-07-01부터 m−2월 말까지, 정답 `log(거래금액 ÷ 전용면적)`, 시드 0
- **참고 거래:** 계약일이 [기준일 − 창, 기준일 − 30일]인 직거래 아닌 거래. 같은 면적 = 전용 ㎡ 반올림
- **범위:** 직전(180일 안 / 181 ~ 365일 / 같은 건물만 / 건물 거래 없음) × 흐름(±3%), m−4 ~ m−2월 중개거래 잔차의 8% · 92%. '건물 거래 없음'은 흐름으로 나누지 않음
- **비교해 줄 집:** 1년(365일) 안 같은 면적 거래가 있는 집만 **[사용자 결정 2026-12-20]**. 2026-11-27 기준 평형의 41.8% · 건물(3,019곳)의 57.5%, 첫 화면 평형이 비교되는 건물은 56.2%(아파트 83.1%). 나머지는 예상 가격대만 보인다
- **비교하지 않는 까닭 문구:** 아파트 문구("최근 1년 거래가 없어")를 그대로 쓰면 틀린다 — 비교 못 하는 평형의 12.9%(602개)는 1년 안 거래가 목록에 보인다(직거래, 신고가 덜 끝난 30일 안 거래). 오피스텔은 "비교에 쓸 거래가 1년 안에 없어 예상 거래가가 덜 정확해요 (직거래와 최근 30일 거래는 빼고 봐요)"
- **기준시가:** 계약 연도의 파일, 아직 없으면 가장 최근 파일. 파일은 해마다 2 ~ 3월에 올라와 그 전에는 전년도 값을 쓴다 — 비교해 줄 집의 1 ~ 3월 오차 2025년 4.74 → 4.69%, 2026년 5.32 → 5.29%, 포함률 84.7 → 84.7%, 82.1 → 82.0%로 나빠지지 않음. 1년 안 거래가 없는 집은 2026년 11.81 → 12.37%로 조금 나빠짐(`experiments/o4_lag.py`)
- **보여 줄 층:** 기준시가에 그 면적의 오피스텔이 있는 층 ∪ 실제 거래된 층. 기준시가에 같은 면적이 없는 4.9%는 1층 ~ 거래 최고층. (상가인 낮은 층을 지어내지 않으려고: 1층부터 다 그리면 94,819행, 이 규칙은 66,756행)
- **규칙 태그:** 신축(5년 이하) · 준신축(10년 이하) · 역 250m · 500m는 `apt_core.tags`와 같은 값 · 같은 문구. 규모는 **"150실 이상"** 하나(처음엔 "150호 이상", 2026-12-22 바꿈) — 집합건물법 제26조의2 ①이 회계감사 대상을 전유부분 150개 이상에서 정하고(여기에 관리비 · 수선적립금 3억 원 등 시행령 제6조의2 조건이 더 붙는다), 아파트 규칙의 작은 단지 경계(150세대)와도 같다. 이 법은 상가 호도 세지만 우리 호수는 기준시가의 오피스텔 호만 세므로, 화면에는 호수만 쓰고 "회계감사 대상"이라고 쓰지 않는다
- **비슷한 건물:** 같은 구 5곳, 노트북 06의 `AXES` · `LOG` · `CENTERS`. 가격 · 좌표는 쓰지 않음. 화면 문구에 "조건이 비슷한 건물, 가격은 다를 수 있어요"
- 오피스텔 갱신이 실패해도 아파트 판은 이미 공개된 뒤여야 한다. 아파트 판의 값은 이 작업 전후로 한 행도 달라지지 않는다
- `data/` 원본을 덮어쓰지 않는다. 키 값 출력 금지. 커밋은 단계 끝에 한 번, 사용자 승인 뒤, Claude 표기 없음, 브랜치 develop. 화면 문구는 `copy.ts` 한 곳

## Review Focus

1. **오피스텔 판을 쓴 뒤 아파트 거래 · 비슷한 단지가 사라지는 것** → Task 4 `test_publish_keeps_other_kind`
2. **새 연도 1월에 그해 기준시가 파일이 없는 것** → Task 1 `test_base_price_falls_back_to_last_year`
3. **오피스텔 수집 · 계산이 실패한 금요일**: 아파트는 새 판, 오피스텔은 지난 판, 알림 한 줄 → Task 5 `test_officetel_failure_keeps_apartment_edition`
4. **기준일 직전 30일 안의 거래**: 오피스텔 계산에는 들어가지 않으므로 "아직 계산에 안 들어간 거래"로 보여야 한다(아파트 규칙과 다름) → Task 6 `test_officetel_recent_trades_marked`
5. **거래 한 건뿐인 새 건물**(기준시가 · 전세 없음)에서 예측이 빈 값이 되지 않는 것 → Task 2 `test_new_building_gets_price`

---

### Task 1: 입력 28개 — `apt_core/officetel.py`

**Files:** Create `packages/apt-core/src/apt_core/officetel.py`, `packages/apt-core/tests/test_officetel.py`, `packages/apt-core/tests/officetel_expected.parquet`(노트북 04 입력에서 뽑은 2,000행 × 28칸 + 열쇠, 1MB 이하)

**Interfaces — Produces:**
- `building_id(d: DataFrame[sggCd, umdNm, jibun, offiNm]) -> Series[str]`
- `clean(raw_trade, geocode, dong_codes) -> DataFrame` — 해제 제외, `건물 · 면적 · 면적키 · 층 · 준공 · 계약일 · 거래금액 · ㎡당 · 거래유형 · 구 · 법정동코드 · 번지 · 호 · 위도 · 경도`
- `base_price(files: dict[int, DataFrame], rows) -> Series` — 지번+층+면적 → 지번+면적 → 지번 순
- `features(rows, trades, rents, files) -> DataFrame[COLS + 직전가 · 직전층]` — `rows`는 `건물 · 면적 · 층 · 기준일`과 건물 칸. 학습(기준일 = 계약일)과 서비스(기준일 = 판 날짜)가 같은 함수
- `COLS: list[str]`, `PARAMS: dict`

- [x] **Step 1: 실패 테스트** — `test_features_match_notebook`: 저장된 2,000행을 다시 계산해 28칸 모두 `np.isclose(equal_nan=True)`. `test_base_price_falls_back_to_last_year`: 2026 파일을 빼고 2026-01 거래를 넣으면 2025 파일 값. `test_reporting_lag`: 기준일 29일 전 거래는 안 쓰고 30일 전 거래는 쓴다. `test_building_id`: 같은 이름이라도 지번이 다르면 다른 번호, 다시 계산하면 같은 번호
- [x] **Step 2:** `uv run --no-sync pytest packages/apt-core/tests/test_officetel.py -q` → FAIL (모듈 없음)
- [x] **Step 3: 구현** — `experiments/o4_feat.py`에서 28칸에 쓰는 부분만 옮긴다(주변 · 구 · 건물 정보 · 시장 · 위치 칸은 모델에 안 들어가 옮기지 않음). `recent()`는 그대로. `PublicDataReader` 대신 법정동코드는 `data/external/boundary/seoul_dong.geojson`의 `emd_cd` + `00`을 쓴다(거래에 나온 265개 동 모두 같은 코드, 2026-12-20 확인)
- [x] **Step 4:** 같은 명령 → PASS. 전체 거래(해제 뺀 약 7.5만 행) 계산 시간을 재서 적는다

### Task 2: 모델 · 80% 범위 · 비슷한 건물

**Files:** Modify `apt_core/officetel.py`, `tests/test_officetel.py`, `tests/officetel_expected.parquet`(2026-06 중개거래의 예측 `p0` · `lo` · `hi` 열 추가)

**Interfaces — Produces:**
- `train(rows) -> Booster`, `walk_forward(feat, months) -> DataFrame[월 · 건물 · 계약일 · p · r]` (달마다 m−2월까지로 학습)
- `segment(feat, oof) -> DataFrame[직전 · 흐름]`, `band(oof, month, seg) -> DataFrame[lo · hi]` — `models.interval`의 `recent_residual` · `flow_band` · `table` · `attach`를 부른다
- `neighbors(buildings) -> DataFrame[complex_id · scope · rank · similar_id · distance]`, `tags(buildings, year) -> Series[str]`

- [x] **Step 1: 실패 테스트** — `test_prediction_matches_notebook`: 2026-06월 예측이 노트북 `p0`와 log 차이 1e-6 이하. `test_band_matches_notebook`: 같은 달 `lo` · `hi` 일치. `test_neighbors_match_notebook`: 노트북 06의 5곳과 같은 목록(표본 200곳). `test_new_building_gets_price`: 거래 한 건 · 기준시가 · 전세 없음 → 유한한 값, `건물 거래 없음` 구간. `test_tags`: 5 · 10년, 250 · 500m, 149 · 150호 경계
- [x] **Step 2:** FAIL 확인 → **Step 3: 구현** → **Step 4:** PASS, `packages/apt-core` 테스트 전체 PASS

판마다 필요한 학습은 18번(흐름을 보는 395일 + 범위 3개월 = 예측 17개월, 그리고 이번 달 모델)이다. 개발 PC에서 CPU 2개로 한 번에 7.9초(49,251행)이므로 전부 합쳐 2분 반쯤이다. 그래서 아파트처럼 지난 모델 · 잔차를 저장하지 않고 판마다 다시 계산한다.

**결과 (2026-12-20):** 시험 16개 통과, 2026-06월 예측 · 범위가 노트북과 차이 0. 계획과 달라진 것 — ① 노트북의 '직전 전세' 정렬을 원본 순서로 고침(성적 그대로, v4-design 1-6) ② 학습에 `deterministic` · `force_row_wise`를 켬(없으면 스레드 수에 따라 어떤 달은 2.4% 달라짐) ③ `buildings()`를 여기서 만듦(Task 5의 `building_rows`가 쓴다) ④ 입력 계산은 7.5만 행에 자료 읽기까지 20초쯤

### Task 3: 수집

**Files:** Create `backend/pipeline/jegap_pipeline/collect/officetel.py`; Modify `collect/__main__.py`(SEED에 오피스텔 원본 · 기준시가 · 좌표, `steps`에 `officetel_trade` · `officetel_rent` · `officetel_geocode`), `refresh.py`(`WEEKLY`에 `officetel_trade` · `officetel_geocode`, `forget_weekly`에 `raw/officetel_trade`), `backend/pipeline/Dockerfile.dockerignore`; Test `backend/pipeline/tests/test_collect.py`

**Interfaces — Produces:** `collect(snap, kind: "trade" | "rent", end) -> failed`, `assemble(snap, kind, end)`, `geocode(snap)`. 파일 자리는 저장소와 같은 `data/officetel_seoul/...`

- [x] **Step 1: 실패 테스트** — `test_officetel_assemble_matches_repo`: 저장소의 구 × 월 CSV를 합치면 커밋된 `officetel_trade_raw.parquet`과 같다. `test_empty_month_is_kept`: 거래 0건 달도 '받음'으로 남는다. `test_forget_weekly_drops_officetel_trades`
- [x] **Step 2:** FAIL → **Step 3:** `molit.fetch_month`와 `places._kakao`를 그대로 쓰고 노트북 01의 저장 규칙을 옮긴다. 시작 2021-01. 새 건물만 좌표를 찾는다 → **Step 4:** PASS
- [x] **Step 5: 실제 한 달 확인** — `collect --only officetel_trade`를 구 1곳 · 최근 2개월만 돌려 행 수 확인(무료 API). 하루 호출 한도와 걸린 시간을 적는다. 기준시가 파일은 사람이 1년에 한 번(3월) 받아 커밋한다 — 할 일을 v4-design에 날짜와 함께 남긴다

### Task 4: DB — 유형마다 판 하나

**Files:** Modify `schema.sql`, `serving.py`(`publish`), `gates.py`(`check`), `refresh.py`(`served`), `serving_current`를 한 줄로 보는 곳(`backend/ai-service/eval/build_items.py` · `infrastructure/scripts/db-load.sh` · 분석 API 시험); Test `backend/analysis-service/tests/test_publish.py` · `test_migrate.py`

**Interfaces — Produces:**
- `serving.complex.kind text NOT NULL DEFAULT 'apartment'`, `serving.serving_current(kind PRIMARY KEY, version, base_date)`. 이미 있는 DB는 `id` 열 · 기본 키를 걷고 `kind='apartment'` 한 줄이 된다. 두 번 적용해도 같다
- `publish(..., kind: str = "apartment")`: `flow` · `events` · `schools`는 `None`이면 그 표를 건드리지 않는다. 오피스텔 판 이름 = `2026-12-officetel`
- `gates.check(conn, trades, fair, kind)`, `refresh.served(kind)`

- [x] **Step 1: 실패 테스트** — `test_publish_keeps_other_kind`: 아파트 → 오피스텔 → 아파트 순으로 쓴 뒤 두 유형의 거래 · 비슷한 단지 · 판이 모두 남고, 아파트 흐름 · 학교 표가 그대로. `test_editions_are_kept_per_kind`: 유형마다 `KEEP`개. `test_old_database_is_upgraded`: `id` 열이 있는 옛 DB에 적용해도 지금 판이 그대로 읽힌다
- [x] **Step 2:** FAIL → **Step 3:** `DELETE`(거래 · 비슷한 단지 · 오래된 판 정리 두 표) 네 곳에 유형 조건을 넣는다 → **Step 4:** PASS
- [x] **Step 5:** 되돌리는 법을 v4-design에 적는다: 옛 API로 돌아갈 때는 `serving_current`에서 오피스텔 줄을 지운다(옛 코드는 한 줄만 있다고 본다)

### Task 5: 판 만들기와 매주 갱신

**Files:** Create `backend/pipeline/jegap_pipeline/officetel.py`(`python -m jegap_pipeline.officetel --day … [--no-publish] [--force]`); Modify `refresh.py`(아파트 공개 뒤 실행); Test `backend/pipeline/tests/test_officetel.py` · `test_refresh.py`

**Interfaces — Consumes:** Task 1 ~ 4. **Produces:** `grid(trades, files) -> DataFrame`(보여 줄 층), `fair_rows(...) -> DataFrame`(`fair_price` 표 모양), `building_rows(...) -> DataFrame`(`complex` 표 모양)

`fair_price`의 설명 칸: `last_price` = 직전 거래의 실제 금액, `last_price_adjusted` = 같은 값, `index_change` = NULL(오피스텔은 지수 보정을 하지 않는다). `households` = 기준시가의 호수, 도로명 · 학교 · 주차 · 재건축은 비운다.

- [x] **Step 1: 실패 테스트** — `test_floors_follow_base_price`: 상가뿐인 1 ~ 2층은 안 나오고, 거래된 층은 기준시가에 없어도 나온다. `test_judgeable_is_one_year`: 365일은 비교함, 366일은 안 함, 1년 안 거래가 직거래뿐이면 안 하고 오피스텔 문구가 나온다. `test_officetel_failure_keeps_apartment_edition`: 오피스텔 단계가 실패하면 알림 한 줄, 아파트 판은 새 날짜, 종료 코드 1(다시 실행하면 오피스텔만 이어서). `test_officetel_runs_when_only_apartment_is_current`
- [x] **Step 2:** FAIL → **Step 3: 구현** → **Step 4:** PASS
- [x] **Step 5: 실제 판** — 저장소 자료로 2026-12-18 판을 만들어 건물 수 · 행 수 · 비교 가능 비율 · 걸린 시간 · 최대 메모리를 적는다. 오피스텔은 아파트와 다른 프로세스로 돌아 최대 메모리가 더해지지 않는다(한도 4.5GiB, 아파트 실측 3.89GiB)

**결과 (Task 3 ~ 5, 2026-12-21):** 실제 판은 v4-design 1-6. 계획과 달라진 것 — ① 수집은 `--kind officetel`로 따로 부른다(아파트 공개를 기다리게 하지 않으려고) ② `trade` · `model_version`에도 `kind`(단지 표에 없는 옛 거래까지 정확히 지우고, 오래된 판을 유형마다 세려고) ③ `refresh --only <유형>`(검사에 걸린 유형만 `--force`하려고) ④ 이름이 `(2-3)`처럼 지번뿐인 건물은 "등촌동 2-3"으로 보여 준다 ⑤ 이름으로 찾은 좌표는 그 법정동 안일 때만

### Task 6: 분석 API

**Files:** Modify `backend/analysis-service/app/main.py`, `tests/test_api.py`, `.github/workflows/ci-analysis-service.yml`(아파트 뒤에 `jegap_pipeline.officetel --day 2026-08-07`)

**Interfaces — Produces:**
- `current(kind="apartment")`, `current_of(cid)` — `complex.kind`로 판을 고른다
- `GET /api/map?kind=officetel`(판마다 따로 캐시), `GET /api/meta?kind=`, 검색 줄 · 프로필의 `complex`에 `kind`. 모르는 유형은 400
- 오피스텔 `trades[].not_in_model` = 계약일이 기준일 − 30일보다 늦거나 직거래. 아파트 규칙은 그대로
- `explain.index_change_pct`는 `index_change`가 NULL이면 `null`

- [x] **Step 1: 실패 테스트** — `test_map_by_kind`: 두 지도의 번호가 겹치지 않고 5단계 경계가 유형마다 다르다. `test_search_returns_both_kinds`, `test_officetel_profile`(비슷한 건물 5곳, 모두 같은 구), `test_officetel_recent_trades_marked`, `test_officetel_judgment`(범위 안 · 밖, 설명의 지수 칸 `null`), `test_unknown_kind_is_400`
- [x] **Step 2:** FAIL → **Step 3: 구현** → **Step 4:** PASS, 아파트 시험은 고치지 않고 모두 PASS

**결과 (Task 6, 2026-12-21):** API 시험 42개 통과(오피스텔 5개 새로, 아파트 시험은 유형 칸을 붙인 것 말고 그대로). 계획과 달라진 것 — ① 검색 줄의 유형 칸 이름은 `kind` ② 지역 · 학교 검색과 `/api/regions` · `/api/schools`는 아파트 판 그대로(오피스텔에는 시세 흐름 · 학구도가 없다) ③ CI는 수집 폴더가 없어 `jegap_pipeline.officetel --repo`(저장소 자료, 3분 17초) ④ 시험 하나가 개발 DB의 두 유형 줄을 함께 덮어쓰던 것을 찾아 `WHERE kind = 'apartment'`로 고침

### Task 7: 화면

**Files:** Modify `api.ts`, `route.ts`, `App.tsx`, `SearchBox.tsx`, `screens/{Home,ListPanel,ComplexPanel}.tsx`, `map/MapView.tsx`, `copy.ts`, `app.css`; Test `route.test.ts`, `e2e/flow.spec.ts` + 오피스텔 응답 파일

- 위 막대에 **아파트 | 오피스텔** 단추(둘 중 하나, `aria-pressed`). 지도 · 목록 · 범례가 함께 바뀐다
- 주소: `#/?kind=officetel`, `#/region/강서구?kind=officetel`. 건물 주소는 지금 그대로 `#/c/{번호}`이고, 열면 그 건물의 유형으로 지도가 바뀐다
- 검색 줄에 유형 표시. "세대" → 오피스텔은 "실"(처음 계획은 "호", 2026-12-22 바꿈). "아파트 N곳" 같은 문구는 유형에 맞게
- 건물 패널: 시세 흐름 · 배정 초등학교 · AI 단추는 아파트일 때만, 설명의 지수 줄은 값이 있을 때만

- [x] **Step 1: 실패 테스트** — `route.test.ts`: `kind`가 붙은 주소 왕복, 없으면 아파트. e2e: 오피스텔로 바꾸면 지도 · 목록이 오피스텔, 패널에 AI · 초등학교 · 시세 흐름 없음, 비슷한 건물 5곳, 뒤로 가기로 아파트 복귀, 접근성 검사 통과
- [x] **Step 2:** FAIL → **Step 3: 구현** → **Step 4:** `npm test` · e2e 전체 PASS
- [x] **Step 5:** 밝은 · 어두운 화면, 휴대폰 너비 화면을 찍어 사용자에게 보여 준다

**결과 (Task 7, 2026-12-21):** `npm test` 15개 · 브라우저 시험 144개 통과(4개는 원래 건너뜀, 오피스텔 시험 2개 × 화면 4가지 새로). 단위 시험은 실패를 먼저 봤고, 새 브라우저 시험은 구현 뒤에 처음 돌렸다. 계획과 달라진 것 — ① 주소의 유형 칸은 경로 객체에서 `type`(경로 종류 `kind`와 겹쳐서), 주소에는 `?kind=officetel` ② 유형 단추는 아파트 · 오피스텔 두 개, 학교 화면은 아파트 지도 ③ 계산 설명은 오피스텔이면 지수 줄 없이 ①②③ ④ 녹화 응답에 오피스텔 7개를 더하고 아파트 응답도 지금 API로 다시 녹화(옛 녹화는 최근 거래 보정 B 전 값이었다) ⑤ 접근성 자동 검사 도구는 저장소에 없어 단추의 `aria-pressed`만 확인
- 면적 고르기: 면적이 7개 이상인 건물(아파트 221곳 · 오피스텔 153곳)은 단추 대신 목록 상자, 6개 이하는 단추(줄을 바꿈). 넓은 화면에서 단추가 두 줄을 넘으면 가격이 밀려서. 옆으로 넘기는 줄은 불편하다는 사용자 의견으로 쓰지 않는다(2026-12-22). 브라우저 시험 152개 통과
- 단위 · 태그 표기: 오피스텔은 '실', 아파트는 '세대'. 규모 태그 '150호 이상' → '150실 이상'(호라는 말이 이상하다는 사용자 의견, 2026-12-22). 아파트 태그(대단지 · 소규모 단지)는 그대로 — 오피스텔엔 대단지 같은 흔한 말이 없고(1,000실 이상 7곳), 아파트 판을 건드리지 않으려고. 오피스텔 판만 다시 만듦: 3,015곳 중 659곳 '150실 이상', 아파트 complex 표 해시 전후 같음

### Task 8: 끝까지 확인 · 기록

- [x] **Step 1:** 리눅스 컨테이너(CPU 2개 · 메모리 4.5GiB)에서 DB 복사본으로 `refresh`를 처음부터 끝까지 돌린다. 시간 · 최대 메모리 · 아파트 판이 이 작업 전과 한 행도 다르지 않은지 확인
- [x] **Step 2:** 오피스텔 건물 10곳을 골라 화면 값 ↔ DB ↔ 노트북 방식 계산을 맞대 본다
- [x] **Step 3:** v4-design 1-6 · 2-5 · 3-2, web-design 4-8, README(로드맵의 'V6 주택 유형'은 12-04 결정 전 내용)를 고치고 노션에 적는다
- [x] **Step 4:** 파이프라인 · API · apt-core · 화면 시험 전체와 ruff → 사용자 승인 뒤 커밋

**결과 (2026-12-22):** v4-design 1-6 '끝까지 확인'. 갱신 처음부터 끝까지 35분(아파트 14 · 오피스텔 20분) · 컨테이너 최대 메모리 4.06GiB(파일 캐시 포함), 아파트 판은 오피스텔 작업 전 코드(3a46f3b)가 같은 자료로 만든 것과 거래의 '처음 본 날짜' 말고 모두 같음, 오피스텔 10곳 1,487줄 · API 654줄 · 화면 10곳 같음. 계획과 달라진 것 — ① 비교 기준을 '작업 전 DB'가 아니라 '작업 전 코드가 같은 수집 자료로 만든 판'으로(12-04 판과 12-18 판은 자료가 달라 비교가 안 된다) ② 탭 제목을 고침 ③ CI에서 다시 학습한 오피스텔 모델이 CPU에 따라 갈려 시험을 '다른 CPU는 같은 정확도'로 바꿈(0caf771)

## 순서와 멈추는 곳

Task 1 · 2(계산) → 3(수집) → 4(DB) → 5(판) → 6(API) → 7(화면) → 8. **2, 5, 7이 끝날 때 멈춰 결과를 보여 준다.** Task 1 · 2에서 노트북과 값이 다르면 까닭을 찾기 전에는 다음으로 가지 않는다.

## 아직 확인하지 못한 것

- 서버(m7i-flex.large)에서 오피스텔 단계가 걸리는 시간 — 서버가 꺼져 있어 같은 조건의 컨테이너로만 잼(20분, 8단계)
- 오피스텔 수집 호출(유형마다 25개 구 × 72개월 = 1,800번)이 아파트 수집과 같은 날 돌 때의 하루 한도 — Task 3 Step 5
- 좌표를 못 찾은 건물 2곳은 지도에 나오지 않는다
