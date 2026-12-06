# 웹 화면 (지도 + 흰 패널) 구현 계획

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 설계 문서대로 실제 배경지도 위 흰 패널 화면(첫 화면 · 지역 · 학교 검색 · 단지 패널 · 개인정보 안내)을 만들고, 그 화면이 쓰는 서빙 표 · API를 더한다.

**Architecture:** 파이프라인이 판을 쓸 때 평형 표(`serving.area_version`) · 학교 표(`serving.school`) · 단지 법정동 코드를 함께 쓴다. API는 평형 계산을 요청마다 하지 않고 이 표만 읽으며(`_groups` 제거), `/api/map` 한 번으로 지도 · 목록 데이터를 준다. 프런트는 Leaflet + 브이월드 타일 위에 말풍선 · 패널을 그리고, 화면 상태는 해시 주소로만 바뀐다.

**Tech Stack:** Python 3 · pandas · shapely · psycopg (파이프라인), FastAPI (API), React 19 · Vite 8 · TypeScript · Leaflet (프런트), Playwright (브라우저 테스트).

**Spec:** [docs/web-design.md](../../web-design.md) (초안 2판, 2026-12-06 사용자 승인). 용어 = [docs/glossary.md](../../glossary.md).

## Global Constraints

- 화면 말은 glossary "화면에 쓰는 말"만, 문구는 `frontend/web/src/copy.ts` 한 곳. 금지어: 고평가 · 저평가 · 싸다 · 비싸다 · 사세요
- 화면은 계산하지 않는다 — 예외는 층 묶음 최저 · 최고, 목록 정렬 · 거르기, 금액 표기
- 평형 = `round(area_m2)` (파이썬 · pandas 짝수 반올림, 지금 `_key`와 같음). 3.3㎡당 = `total ÷ area_exact × 3.3058`
- 색: 남색 `#13306b` · 파랑 `#1f5eff` · 노랑 `#ffc533`(목록 강조 바탕 `#fff6d6`) · 5단계 `#cfe2ff #8db8ff #4d8dff #1f5eff #13306b`(앞 둘 남색 글자, 뒤 셋 흰 글자). 보라색 쓰지 않음
- 글꼴 IBM Plex Sans KR 하나, 직접 호스팅(외부 CDN 요청 없음). 쿠키 · 외부 분석 도구 없음, 테마는 `localStorage`
- 배경지도 = 브이월드 WMTS `Base`(밝게) · `midnight`(어둡게), 키는 `VITE_VWORLD_KEY`(`.env`, 저장소에 넣지 않음), 출처 표시 "배경지도 · 경계: 국토교통부 (브이월드)"
- 다른 주택 유형 규칙(설계 4-8): 지도는 `?kind=apartment`(그 밖은 400), 유형 표시 자리, API가 준 칸만 그림, 단지 번호를 해석하지 않음
- `data/` 원본 파일은 덮어쓰지 않는다(apt-core 완전 일치 시험이 읽음). 키 값을 출력 · 커밋하지 않는다
- **커밋은 이 단계 끝에 한 번**(사용자 규칙 "단계 결과마다 커밋 하나") — 과제마다 커밋하지 않는다. 커밋 메시지에 Claude 표기 넣지 않음. 브랜치 develop
- 프런트 단위 테스트는 `node --test`(의존성 없음, Node 24.21.0): 테스트하는 모듈(`route.ts` · `list.ts` · `theme.ts` · `format.ts` · `map/pins.ts`)은 DOM · `window` · Leaflet을 import하지 않고, import 경로에 `.ts` 확장자를 붙인다(지금 `format.test.ts`와 같음)
- 측정값(응답 크기 · 표시 시간 · 테스트 수)은 `docs/web-design.md` · `docs/v4-design.md`에 남긴다 (사용자 규칙: 평가 · 테스트 지표는 문서로)

## Review Focus

1. **판을 되돌린 뒤** 같은 단지의 지도 값 · 패널 값 · 판정 평형이 모두 옛 판 값이어야 한다 → Task 2 `test_rollback_reads_old_area_version`
2. **평형이 하나뿐이거나 거래가 하나도 없는 단지**(새 단지)도 첫 평형 · 지도 값이 나와야 한다(가장 작은 평형) → Task 1 `test_area_rows_no_trades_picks_smallest`
3. **공동통학구역 단지**(배정 학교 `"A초 · B초"`)는 두 학교 검색 모두에 나와야 한다 → Task 3 `test_school_search_joint_zone`
4. **배경지도 타일이 실패**(키 없음 · 도메인 미등록)해도 경계 · 말풍선 · 목록 · 검색이 된다 → Task 7 `tiles fail → boundaries still drawn`
5. **옛 주소** `#/c/{id}/judge?area=&floor=`로 들어와도 새 단지 패널로 열린다 → Task 4 `parse('#/c/X/judge?area=85&floor=3')`

---

### Task 1: 파이프라인 — 평형 표 · 학교 표 · 단지 법정동 코드

**Files:**
- Create: `backend/pipeline/jegap_pipeline/areas.py`
- Modify: `backend/pipeline/jegap_pipeline/schema.sql`, `serving.py` (`publish`), `complexes.py` (`build`), `run.py:84`, `monthly.py:175`
- Test: `backend/pipeline/tests/test_serving_rows.py`, `backend/pipeline/tests/test_collect.py`(boundary)

**Interfaces:**
- Produces:
  - `areas.area_rows(fair: pd.DataFrame, trades: pd.DataFrame, base_date: date) -> pd.DataFrame` — 열: `complex_id, pyeong:int, area_exact:float, members:list[float], n1:int, total:int, judgeable:bool, is_default:bool`. 평형마다 한 행
  - `areas.school_rows(schools: pd.DataFrame) -> pd.DataFrame` — 열 `name, kind, lat, lon, year`
  - `complexes.dong_codes(cx: pd.DataFrame, dong_geojson: Path) -> pd.Series` (index = complex_id, 값 = `emd_cd` 또는 None)
  - 표 `serving.area_version(version, base_date, complex_id, pyeong smallint, area_exact numeric(8,4), members numeric(8,4)[], n1 int, total int, judgeable bool, is_default bool, PRIMARY KEY (version, base_date, complex_id, pyeong))` — 외래 키 `(version)` → model_version, `complex_id` → complex
  - 표 `serving.school(name text PRIMARY KEY, kind text, lat double precision, lon double precision, year int)` — 판마다 통째 교체
  - 열 `serving.complex.dong_code text` (`ALTER TABLE ... ADD COLUMN IF NOT EXISTS`)
  - `serving.publish(..., events, schools: pd.DataFrame)` — 마지막 인자 추가. 같은 (version, base_date)의 `area_version`은 지우고 다시 쓴다(멱등)

- [ ] **Step 1: 실패하는 테스트 쓰기** (`test_serving_rows.py`)

```python
def test_area_rows_groups_by_rounded_m2_and_picks_most_traded_exact():
    fair = pd.DataFrame({"complex_id": ["A"] * 6, "area_m2": [84.94, 84.94, 84.97, 84.97, 59.9, 59.9],
                         "floor": [1, 2, 1, 2, 1, 2], "fair_price": [100, 110, 101, 111, 70, 72], "judgeable": [True] * 4 + [False] * 2})
    trades = pd.DataFrame({"complex_id": ["A"] * 3, "area_m2": [84.97, 84.97, 84.94], "cancelled": [False] * 3,
                           "contract_date": [date(2026, 10, 1), date(2026, 9, 1), date(2026, 8, 1)]})
    r = areas.area_rows(fair, trades, date(2026, 12, 4)).set_index("pyeong")
    assert r.loc[85, "area_exact"] == 84.97 and sorted(r.loc[85, "members"]) == [84.94, 84.97]
    assert r.loc[85, "total"] == 106 and r.loc[85, "n1"] == 3 and r.loc[85, "is_default"]   # total = 84.97 층별 중앙값 (101, 111)
    assert not r.loc[60, "judgeable"] and not r.loc[60, "is_default"]

def test_area_rows_no_trades_picks_smallest():
    fair = pd.DataFrame({"complex_id": ["B"] * 2, "area_m2": [84.9, 59.9], "floor": [1, 1], "fair_price": [100, 70], "judgeable": [True, True]})
    r = areas.area_rows(fair, fair.iloc[:0].assign(cancelled=False, contract_date=None), date(2026, 12, 4))
    assert r.loc[r["is_default"], "pyeong"].tolist() == [60]

def test_area_rows_ignores_cancelled_and_future_trades():
    # 59.9에 해제 거래 3건 + 기준일 뒤 거래 2건, 84.9에 정상 거래 1건 → 첫 평형 85, 60의 n1 == 0

def test_dong_codes_uses_polygon_containment():
    # 경계 파일 data/external/boundary/seoul_dong.geojson, 좌표 (37.4972, 127.1083) → '11710107'(송파구 가락동), 서울 밖 (37.3, 127.5) → None
```

- [ ] **Step 2: 실행해 실패 확인** — `cd backend/pipeline && uv run pytest tests/test_serving_rows.py -q` → `ModuleNotFoundError: jegap_pipeline.areas`

- [ ] **Step 3: `areas.py` 구현** — 대표 면적 · 첫 평형 규칙은 지금 `app/main.py`의 `_groups` · `complex_profile`과 **똑같이** 옮긴다: n1 = 기준일 전 365일 안(`contract_date > base_date - 365`, `<= base_date`) 해제 아닌 거래 수. 대표 = 묶음 안 `(n1, n, last)` 최대, **동률이면 작은 면적**(지금 `max`가 면적 오름차순 첫째를 고름 — 12-04 판 8,018곳 전부 이 규칙으로 API와 일치 확인, 2026-12-06). 첫 평형 = `(n1, n, last, -pyeong)` 최대(거래 없으면 가장 작은 평형). `total` = 대표 면적의 층별 `fair_price` 중앙값을 반올림한 정수, `judgeable` = 대표 면적 행 중 하나라도 judgeable. `school_rows` = `schools.compute`와 같은 거르기(최근 기준연도 · 초등학교 · 학교명 중복 제거)

- [ ] **Step 4: `complexes.dong_codes` · `build`에 `dong_code` 열(publish의 `ON CONFLICT ... DO UPDATE SET` 목록에도 더함), `schema.sql` 표 · 열(새 `CREATE TABLE`은 파일 끝 `GRANT SELECT ON ALL TABLES ... TO jegap_api` **위에** — 아래에 두면 API 계정이 못 읽음), `publish`에 `area_rows` · `school` 쓰기, `run.py` · `monthly.py`에 `areas.school_rows(src["schools"])` 넘기기.** `publish` 안에서 `area_rows(fair, trades, base_date)`를 부른다(호출부가 계산하지 않음)

- [ ] **Step 5: `boundary.simplify` 테스트 추가** (`test_collect.py`) — 정사각형 피처 하나 → 좌표 소수 5자리, `properties`가 keep 열만, `attribution` = `boundary.ATTRIBUTION`

- [ ] **Step 6: 실행해 통과 확인** — `uv run pytest backend/pipeline -q` → 기존 9개 + 새 테스트 모두 PASS, `uv run ruff check backend/pipeline`
- [ ] **Step 7: 같은 결과 확인** — 로컬 DB를 다시 쓴 뒤(`uv run python -m jegap_pipeline.monthly --day 2026-12-04` — `work/models/2026-12`의 저장 모델 · `oof_served.parquet`를 다시 써서 재학습 없음, 입력 `work/collect/2026-12-04` 있음 확인됨) 모든 단지의 `area_version` 첫 평형 · 대표 면적이 지금 API `_groups`와 같은지 한 번 비교(Task 2에서 `_groups`를 지우기 전에). 다르면 멈춘다

### Task 2: API — 평형은 `area_version`만 읽기 (`_groups` 제거)

**Files:**
- Modify: `backend/analysis-service/app/main.py` (`_groups` · `_group_or_404` · `complex_profile` · `fair_price` · `trades` · `judge`)
- Test: `backend/analysis-service/tests/test_api.py`

**Interfaces:**
- Consumes: Task 1의 `serving.area_version`
- Produces: `_areas(cur: dict, cid: str) -> dict[int, dict]` (pyeong → 행 dict: `area_exact, members, n1, total, judgeable, is_default`). 응답 모양은 지금과 같고 **fair-price에 `total`(그 평형 `area_version.total`)과 `value`(`total ÷ area_exact × 3.3058`)를 더한다** — 단지 패널의 평형 요약 값은 이것만 쓴다(지도 · 목록과 같은 열에서 나와 값이 같다)

- [ ] **Step 1: 실패하는 테스트 쓰기**

```python
def test_profile_default_area_comes_from_area_version(client): # 프로필 default_area == area_version is_default 행 pyeong
def test_fair_price_uses_area_version_exact(client):           # area_exact · total == area_version 행 값, value == total / area_exact * 3.3058
def test_rollback_reads_old_area_version(client):
    # OWNER로 지금 판의 area_version 한 단지 행을 복사해 가짜 옛 판(version '1999-01', 같은 단지, 다른 is_default · area_exact)을 넣고
    # serving_current를 그 판으로 바꾼 뒤: 프로필 default_area · fair-price area_exact · judge area_m2가 가짜 판 값. 끝나면 되돌리고 지운다
```

- [ ] **Step 2: 실행해 실패 확인** — (Task 1 Step 7에서 다시 쓴 DB로) `cd backend/analysis-service && uv run pytest -q` → 새 테스트 FAIL

- [ ] **Step 3: 구현** — `_groups`를 지우고 `_areas`가 `SELECT ... FROM serving.area_version WHERE version, base_date, complex_id`를 읽는다. trades의 `members`도 이 행에서. 판정에서 평형이 없으면 지금처럼 `_area(body.area)`로 넘어간다

- [ ] **Step 4: 실행해 통과 확인** — 기존 12개 + 새 3개 PASS

### Task 3: API — `/api/map` · 검색 넓히기 · 학교 단지

**Files:**
- Modify: `backend/analysis-service/app/main.py`
- Test: `backend/analysis-service/tests/test_api.py`

**Interfaces:**
- Consumes: `serving.area_version`(is_default) · `serving.complex.dong_code` · `serving.school` · `serving.region_flow_weekly`
- Produces (프런트 Task 4가 그대로 타입으로 씀):
  - `GET /api/map?kind=apartment` → `{version, base_date, confirmed_month, kind, breaks: {gu, dong, complex: number[4]}, gu: [{gu, value, n, sale_4w_pct}], dong: [{code, gu, dong, value, n}], complexes: [[complex_id, name, gu, dong, lat, lon, households, built_year, area, total, value, judgeable]]}` · 헤더 `ETag: "apartment-{version}-{base_date}"`, `If-None-Match` 같으면 304
  - `GET /api/complexes?q=` → 지금 `items` + `regions: [{gu, dong|null}]` (구 · 동 이름에 단어가 들어가는 것, 최대 5) + `schools: [{name, lat, lon}]` (최대 5)
  - `GET /api/schools/{name}/complexes` → `{..cur, school: {name, lat, lon}, zone_date, complex_ids: string[]}` · 없는 학교 404

- [ ] **Step 1: 실패하는 테스트 쓰기**

```python
def test_map_counts_and_values(client):
    m = client.get("/api/map?kind=apartment").json()
    # 단지 수 = 지금 판 fair_price 단지 수, 각 단지 total == 프로필 default_area의 fair-price 층별 중앙값(반올림),
    # value == total / area * 3.3058 (1e-6), breaks 각 4개 오름차순, gu 25개
def test_map_gu_value_is_median_of_complex_values(client):  # 송파구 value == 송파구 단지 value 중앙값
def test_map_rejects_other_kinds(client):                    # ?kind=officetel → 400
def test_map_etag_304(client):                               # 같은 ETag로 다시 요청 → 304
def test_search_returns_regions_and_schools(client):
    # q='송파' → regions에 {'gu': '송파구', 'dong': None}; serving.school에서 이름 하나를 골라 앞 3글자로 검색 → schools에 그 이름
def test_school_search_joint_zone(client):
    # assigned_school에 ' · '가 있는 단지 하나를 골라, 두 학교 이름 각각의 /api/schools/{name}/complexes에 그 단지가 있다
```

- [ ] **Step 2: 실행해 실패 확인** — `uv run pytest -q` → 404 · KeyError로 FAIL

- [ ] **Step 3: 구현** — 지도 응답은 판(`version, base_date`)별로 모듈 사전에 담아 둔다(판이 바뀌면 새로 만듦). 분위수 = `numpy.quantile([...], [.2, .4, .6, .8])`. 구 `sale_4w_pct` = 그 구의 `published <= base_date` 마지막 주. 학교 단지 = `%(name)s = ANY(string_to_array(assigned_school, ' · '))`. 지도 · 학교 단지는 지금 판 `area_version`에 있는 단지만

- [ ] **Step 4: 실행해 통과 확인 + 응답 크기 측정** — 모두 PASS. `curl -s -H 'Accept-Encoding: gzip' localhost:8000/api/map?kind=apartment | wc -c`와 압축 전 크기를 적어 둔다(Task 9 문서용)

### Task 4: 프런트 기반 — 주소 · 목록 · 금액 · 테마 순수 함수, 타입, Leaflet · 경계 파일

**Files:**
- Create: `frontend/web/src/route.ts`, `src/list.ts`, `src/theme.ts`, `src/route.test.ts`, `src/list.test.ts`, `src/theme.test.ts`, `frontend/web/scripts/copy-boundary.mjs`, `src/app.css`(토큰), `public/fonts/`(IBM Plex Sans KR woff2 400 · 500 · 700)
- Modify: `src/api.ts`(타입 · 호출), `src/format.ts` + `format.test.ts`, `package.json`(`leaflet`, `@types/leaflet`, `"predev"`/`"prebuild": "node scripts/copy-boundary.mjs"`), `.gitignore`(`frontend/web/public/boundary/`)

**Interfaces:**
- Produces:
  - `type Route = {kind: 'home'} | {kind: 'region', gu: string, dong?: string} | {kind: 'school', name: string} | {kind: 'complex', id: string, area?: number, floor?: number} | {kind: 'privacy'}`; `parse(hash: string): Route`; `href(r: Route): string`
  - `type MapComplex = {id, name, gu, dong, lat, lon, households, builtYear, area, total, value, judgeable}`; `api.map(): Promise<MapData>` (배열 행 → `MapComplex`로 바꾸는 것은 `api.ts` 안에서), `api.school(name)`, `api.search` 응답에 `regions` · `schools`
  - `list.ts`: `type Sort = 'households' | 'value_desc' | 'value_asc' | 'name'`; `type Band = 'all' | 'le60' | '60to85' | 'gt85'`; `sortFilter(rows: MapComplex[], sort: Sort, band: Band): MapComplex[]` (band는 `area` 기준: ≤60 · 60<a≤85 · >85)
  - `format.ts`: `eok(man: number): string` (`284939 → '28억 4,939만'`, `10000 → '1억'`, `4527 → '4,527만'`), `eokShort(man): string` (`284939 → '28.5억'`, `4527 → '4,527만'`); `step(value: number, breaks: number[]): 0|1|2|3|4`
  - `theme.ts`: `initialTheme(saved: string | null, prefersDark: boolean): 'light' | 'dark'`; 저장 키 `'jegap_theme'`

- [ ] **Step 1: 실패하는 테스트 쓰기** — `parse('#/c/X/judge?area=85&floor=3')` → `{kind:'complex', id:'X', area:85, floor:3}`; `parse('#/region/송파구')`(인코딩된 한글 포함) · `parse('#/school/가락초등학교')` · `parse('')` → home; `href(parse(h)) === h` 왕복; `eok` · `eokShort` 위 값; `step(3000, [2402,3186,4173,6004]) === 1`, 경계값은 위 단계(`step(3186, …) === 2`); `sortFilter` 세대수 내림차순 · band `60to85`가 85는 넣고 60은 뺌; `initialTheme(null, true) === 'dark'`, `initialTheme('light', true) === 'light'`

- [ ] **Step 2: 실행해 실패 확인** — `cd frontend/web && npm test` → import 실패

- [ ] **Step 3: 구현 + `npm i leaflet @types/leaflet`** — `copy-boundary.mjs`는 `../../data/external/boundary/seoul_{gu,dong}.geojson`을 `public/boundary/`로 복사(없으면 실패). 글꼴은 `@font-face`로 `public/fonts/`에서

- [ ] **Step 4: 실행해 통과 확인** — `npm test` · `npm run lint` · `npm run build` 통과

### Task 5: 지도 컴포넌트 — 타일 · 경계 · 말풍선

**Files:**
- Create: `frontend/web/src/map/MapView.tsx`, `src/map/pins.ts`, `src/map/pins.test.ts`

**Interfaces:**
- Consumes: Task 4 `MapData`, `step`, `eok`, `eokShort`, 테마
- Produces: `<MapView data={MapData} theme focus={{gu?: string, dong?: string, ids?: string[]} | null} selected={string | null} onSelect={(id: string) => void} onRegion={(gu: string, dong?: string) => void} />`; `pins.ts`: `level(zoom: number): 'gu' | 'dong' | 'complex'`, `visiblePins(rows: MapComplex[], bounds, max: number): MapComplex[]` (세대수 큰 순으로 `max`개 — 겹침 숨김의 기본)

- [ ] **Step 1: 실패하는 테스트** — `level(11) === 'gu'`, `level(13) === 'dong'`, `level(15) === 'complex'` (경계 = 12 · 14 미만/이상 — 빌더가 화면 보고 바꿀 수 있으나 테스트도 같이 바꿈); `visiblePins`가 bounds 밖 제외 · `max` 넘으면 세대수 큰 것만

- [ ] **Step 2: 실패 확인** — `npm test`

- [ ] **Step 3: 구현** — 타일 URL `https://api.vworld.kr/req/wmts/1.0.0/${VITE_VWORLD_KEY}/${theme==='dark'?'midnight':'Base'}/{z}/{y}/{x}.png` (줄 · 칸 순서 `{y}/{x}` — 2026-12-06 `12/1585/3493`이 서울 타일로 옴 확인, 출처 헤더 없이도 200). 키가 없거나 타일 오류가 나면 타일 층을 빼고 바탕색 + 경계만(설계 4-6). 서울 밖 흰 막(55%), 구 경계 남색 2px, 지역 초점이면 그 구 점선 3px + 동 경계 얇게. 말풍선 = `L.divIcon`(구 · 동: 이름 + 3.3㎡당 `eok`, 단지: 이름 + `eokShort(total)`), 색 = `step(value, breaks.<level>)`, 비교하기 어려운 단지 = 흰 바탕 + 단계 색 테두리 + "비교 어려움", 선택 = 노랑. 말풍선은 `<button>`으로 키보드 · 화면 낭독기 이름표("헬리오시티, 예상 거래가 28억 4,939만"). `prefers-reduced-motion`이면 `flyTo` 대신 `setView`

- [ ] **Step 4: 통과 확인** — `npm test` · `npm run build`

### Task 6: 화면 — 첫 화면 · 지역 · 학교 · 단지 패널 · 개인정보 안내

**Files:**
- Create: `src/screens/Home.tsx`, `src/screens/RegionPanel.tsx`, `src/screens/SchoolPanel.tsx`, `src/screens/ComplexPanel.tsx`, `src/screens/Privacy.tsx`, `src/SearchBox.tsx`
- Modify: `src/App.tsx`(틀 · 라우팅만 남김 — 지금의 `ProfileCard` · `FloorRanges` · `TradesView` · `FlowCard` · `SimilarCard` · `JudgePage` · `JudgmentCard`는 `ComplexPanel.tsx`로 옮김), `src/copy.ts`

**Interfaces:**
- Consumes: Task 3 API, Task 4 `Route` · `sortFilter`, Task 5 `MapView`
- Produces: 화면 동작 — 아래 단계의 각 항목이 Task 7 브라우저 테스트의 기대값

- [ ] **Step 1: `App.tsx` 틀** — 지도는 모든 화면 뒤에 하나(`MapView`), 위 막대(로고 · "서울 아파트 · ○월 ○일 기준" · 테마 버튼), 960px 이상 = 왼쪽 패널 380px + 오른쪽 단지 패널 400px, 좁으면 아래 시트. `#/privacy`는 지도 없이 문서 화면. 하단 안내 3줄 · 출처 표시

- [ ] **Step 2: `Home` · `SearchBox`** — 가운데 카드(제목 "보고 있는 호가, 실거래 기준으로 어디쯤일까요?", 자리 표시 "아파트, 지역 또는 학교 이름으로 검색", 예시 칩 헬리오시티 · 송파구 · 잠실초등학교), 자동완성은 단지 / 지역 / 학교 묶음 최대 10, 위아래 · Enter · Esc, 최근 4주 상위 3개 구 칩(`gu`의 `sale_4w_pct` 큰 순). 지도를 움직이기 시작하면 카드를 위로 접음

- [ ] **Step 3: `RegionPanel` · `SchoolPanel`** — 요약(단지 수 · 3.3㎡당 가운데 값 · 4주 변화), 정렬 · 평형 거르기 칩(이름에 "첫 화면 평형 기준"), 목록 줄(이름 · 동 · 세대수 · 준공 | `전용 ○㎡` · `eok(total)` · `3.3㎡당 eok(value)` · 비교하기 어려우면 표시). 줄에 마우스 · 포커스 → 지도 말풍선 노랑. 학교: 안내 "학구도 ○년 ○월 기준 · 최종 배정은 교육청", 학교 위치 표시. 단지 없음 문구(`copy.ts`)

- [ ] **Step 4: `ComplexPanel`** — 설계 4-5 순서: 이름 · 주소 · 태그 · 배정 학교 / 평형 버튼 / `전용 ○㎡ 예상 거래가 eok(total)` + `3.3㎡당 약 eok(value)` — 둘 다 fair-price 응답의 `total` · `value`(Task 2), 첫 평형이면 지도 `MapComplex`와 같은 값 / 도면 층 그림(모눈 · 치수선 · 저 · 중 · 고, "층별 전체 보기", 고른 층 "이 집") / 호가 비교(지금 `JudgePage` 동작 그대로, 결과 카드 노란 호가 표시) / 최근 거래 · 구 집값 변화 · 정책 · 비교해 볼 만한 단지. AI 버튼 없음. 옛 주소 `/judge`는 `parse`가 이미 complex로 바꿈

- [ ] **Step 5: `Privacy`** — v4-design 6-6 ④ 보관 표 + "지도 그림은 국토교통부 브이월드에서 받아 옵니다(접속 IP가 브이월드에 전달됨)". 호가 입력란 아래 안내가 이 페이지로 연결

- [ ] **Step 6: 확인** — `npm test` · `npm run lint` · `npm run build`; 로컬 API(`uvicorn app.main:app`) + `npm run dev`로 첫 화면 → 송파구 → 헬리오시티 → 층 · 호가 비교가 되는지 직접 본다(넓은 · 좁은 화면, 두 테마). **어두운 테마 화면을 사용자에게 보여 주고 확인받는다**(설계 6장 열린 질문)

### Task 7: 브라우저 테스트 (Playwright, CI `ci-web`)

**Files:**
- Create: `frontend/web/e2e/flow.spec.ts`, `frontend/web/e2e/fixtures/*.json`, `frontend/web/playwright.config.ts`, `frontend/web/scripts/record-fixtures.mjs`
- Modify: `frontend/web/package.json`(`@playwright/test`, `"e2e": "playwright test"`), `.github/workflows/_web.yml`(빌드 뒤 `npx playwright install --with-deps chromium` · `npm run e2e`)

**Interfaces:**
- Consumes: Task 6 화면. API는 **녹화한 응답**(`record-fixtures.mjs`가 로컬 API에서 meta · map · search(송파 · 헬리오 · 가락초) · 헬리오시티 profile · fair-price · trades · flow · judge 하나 · school을 저장)으로 `page.route('/api/**')`에 끼우고, 타일은 1×1 PNG로. CI에 DB · 키가 필요 없다

- [ ] **Step 1: 테스트 쓰기** — 두 크기(1280×800, 390×844) × 두 테마에서:
  - 첫 화면 카드 제목 보임 → "송파" 입력 → 자동완성 지역 "송파구" → 목록 첫 줄 · 요약 단지 수 = 녹화한 map의 송파구 단지 수
  - 목록 "헬리오시티" → 단지 패널: 패널 첫 평형 `전용 85㎡`, **패널 · 목록 · 말풍선의 전체 예상 거래가 글자가 같다**
  - 층 선택 · 호가 `28억` 입력 → 비교하기 → 결과 카드에 녹화한 judge 문구(`copy.ts` 매핑) · 노란 표시
  - 하단 "개인정보" 링크 → `#/privacy` 보관 표
  - `#/c/{헬리오시티}/judge?area=85&floor=12` 직접 열기 → 단지 패널 · 층 12 선택됨
  - 타일 요청을 실패시킴 → 구 경계 SVG 경로가 그려지고 검색 · 목록이 된다
  - 키보드만: Tab · 글자 · Enter로 첫 화면 → 결과 카드까지
  - 모든 경우 콘솔 오류 0
- [ ] **Step 2: 실행** — `npm run e2e` → 모두 PASS (먼저 일부러 기대값 하나를 틀려 실패하는 것을 한 번 확인)
- [ ] **Step 3: CI 넣기** — `_web.yml`에 단계 추가, `ci-web` 경로에 `data/external/boundary/**` 추가(경계 파일을 복사해 빌드하므로)

### Task 8: 접근성 · 성능 점검

**Files:** 고칠 곳은 Task 5 · 6 파일

- [ ] **Step 1:** `design:accessibility-review` 점검 목록으로 두 테마 대비(말풍선 글자 포함 — 5단계 앞 둘 남색 글자 · 뒤 셋 흰 글자가 AA인지 계산), 키보드, 화면 낭독기 이름표 확인 → 못 미치는 곳 고침
- [ ] **Step 2:** 성능 — Chrome DevTools 저사양 휴대폰 흉내(CPU 4× 느리게, Fast 4G)로 첫 화면 표시 시간 · 송파구 확대 때 말풍선 수와 지도 끌기 끊김을 재서 적는다. 끊기면 `visiblePins`의 `max`를 줄임

### Task 9: 문서 · 기록 · 커밋 (단계 끝)

**Files:**
- Modify: `docs/web-design.md`(측정값: `/api/map` 크기 · 첫 화면 표시 시간 · 말풍선 수 · 테스트 수, [제안] 중 바뀐 것), `docs/v4-design.md`(5-10 진행 · 6-2 화면 구성이 지도 + 패널로 바뀐 점 · 테스트 지표), `docs/glossary.md`(새 화면 말 — "비교 어려움" 말풍선 등), `infrastructure/README.md`(`VITE_VWORLD_KEY`, 브이월드 도메인 등록), `.env.example`이 있으면 키 이름만

- [ ] **Step 1:** 전체 테스트 — `uv run pytest backend packages -q`(느린 시험 제외 기본), `cd frontend/web && npm test && npm run lint && npm run build && npm run e2e`, `uv run ruff check` → 모두 통과한 출력을 확인
- [ ] **Step 2:** 문서 갱신(위 파일) · 메모리 `next-session-todo.md` · 노션 프로젝트 페이지 진행 기록
- [ ] **Step 3:** 커밋 하나 (develop, Claude 표기 없음) — 스테이징 전 `git status`로 `.env` · `data/snapshots/` · `.superpowers/` · `public/boundary/`가 빠졌는지 확인

```bash
git add backend/ frontend/web docs/ data/external/boundary data/external/school_assignment_cache.csv packages/apt-core .github .gitignore uv.lock infrastructure/README.md
git commit -m "웹 화면: 실제 지도 + 흰 패널 (첫 화면 · 지역 · 학교 · 단지 패널), 평형 표 판마다 · 지도 API"
```
- [ ] **Step 4:** push 전에 사용자에게 확인 (push는 사용자 확인 뒤)
