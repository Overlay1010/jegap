# JeGap (제값) — ML 적정가 예측 · LLM 상담 서울 아파트 B2C 서비스

> **JeGap(제값)**: "제값 주고 사는 건가?"에 답하는 서비스. 영문 이름의 Gap은 적정가 대비 거래가 차이(저평가 등급 판정 기준)를 뜻합니다.

서울 아파트 실거래 5년치(2021-07~2026-06, 약 23만 건)로 **이 집의 적정가는 얼마이고, 지금 거래가가 싼지 비싼지**를 ML로 계산하고, LLM이 그 근거를 설명 · 상담하는 B2C 웹 서비스를 목표로 하는 엔드투엔드 프로젝트입니다.

현재는 데이터 수집 · Feature · 모델링(V2)과 집 단위 재점검(V3)까지 완료했습니다. V3에서 모델을 바꿀 근거가 나오지 않아 적정가 모델은 V2 그대로이고, 다음 단계(V4)는 웹 서비스입니다.
설계 · 결정 근거 · 로드맵 전체는 [portfolio-architecture.md](portfolio-architecture.md)에 있습니다.

## V2 결과 요약

공통 Feature 레이어 위에 단위가 다른 세 모델을 두고, 검증된 연결만 씁니다.

| 모델 | 단위 | 결과 | 서비스에서 보여줄 값 |
|---|---|---|---|
| **11 회귀** | 거래 | LightGBM, Feature 201개, 매달 재학습. **Test(2026 상반기) 중개거래 MAPE 5.35%, 오차 중앙값 3.95%, 10% 이내 87.4%** | 적정가, 80% 범위, 적정가 대비 등급 |
| **21 군집** | 단지 | 주택 특성은 군집이 뚜렷하지 않아(Silhouette 0.09) 웹 태그는 법령 · 조례 · 관행 기준 **규칙 태그 13종**으로 대체. 입지 · 교육 군집은 분석용으로 유지 | 단지 태그, 유사 단지 |
| **31 분류** | 구 × 월 | 3개월 뒤 상승 구 예측은 어떤 모델도 **최근 4주 흐름 기준선을 넘지 못함** (Test 상위 8개 구 적중 52%, 무작위 33%) → 확률은 보여주지 않음 | 4주 흐름 순위, 기회 신호, 정책 타임라인, 권역 수급 |

**11 회귀 세부 (Test 2026-01~06, 중개거래 37,923건)**

| 구분 | MAPE | 비고 |
|---|---:|---|
| 모델 전체 | 5.35% | 오차 20% 초과 거래 2.0% |
| 기존 단지 | 5.27% | 80% 범위 실제 포함률 81.8% |
| 신규 단지 (학습에 없던 단지) | 13.61% | 332건, 등급 표시 안 함 |
| 비교: 같은 단지 · 면적 직전 실거래가 그대로 | 6.67% | 사용자가 이미 보는 값 |

- 모든 Feature는 **그 거래 시점에 알 수 있던 값만** 씁니다 (공시일 · 신고 시차 · 주간 지수 공표일 기준).
- 후보 Feature와 학습 방법은 **결과를 보기 전에 정한 채택 규칙**으로 판정합니다. 보완 3~5에서 6개 후보를 시험했고 모두 불채택이라 모델을 바꾸지 않았습니다 ([실험 기록](notebook/v2_5year_notebook/model/regression/v2_experiments/README.md)).
- 31에서 확인한 **기회 신호**: 적정가보다 5% 넘게 싸게 거래된 집은 다음 거래에서 시장보다 평균 5.8~6.0%p 더 올랐습니다.

## V3 결과 요약 — 집 단위 재점검 (모델 유지)

11 회귀 오차의 72%는 같은 단지 · 면적 거래가 6개월 안에 있는 거래에서 나옵니다. 남은 오차가 **같은 단지 안 어느 동 · 어느 집인지**에서 생기는지, 공개 데이터로 줄일 수 있는지 확인했습니다. 판정 기준은 모두 결과를 보기 전에 정했습니다.

| 점검 | 결과 | 판정 |
|---|---|---|
| 동 · 호별 공시가격을 그 집에 연결 | 2023년 이후 거래의 92~95% 연결, 하지만 같은 층 · 면적이면 동별 차이가 없는 거래가 80%, 오차 개선 0.014%p | 후보 제외 |
| 오차 20% 초과 거래 · 등기 | 대부분 직전 비교 거래에서 크게 벗어난 거래(소규모 · 비교 거래 희소 단지), 데이터 오류 유형 없음, 미등기 0.24% | 처리 없음 |
| 신규 단지 (분양권 · 분양가) | 신규 단지 거래의 82%는 처음 거래된 오래된 소규모 단지, 신축 첫 거래는 전체의 0.13% | 후보 제외 |
| 단지 단위 1년 상승 예측 | 정답은 안정적(신뢰도 0.60~0.69)이지만 미리 정한 예측 단서가 기준 미달 | 단지 분류 만들지 않음 |
| 단지 최근 모델 오차 Feature | 시간 구간 평균 +0.084%p, 2024 상반기 악화 | 불채택 |

같은 단지 안 집 차이(향 · 조망 · 수리 상태)는 공개 데이터에 거의 담겨 있지 않습니다. 다음 정보는 서비스에서 사용자가 입력하는 호가입니다 ([V3 노트북](notebook/v2_5year_notebook/eda/v3)).

## V4 서비스 데이터 (진행 중)

### 서빙 DB (Postgres `serving` 스키마)

파이프라인이 미리 계산해 쓰고, analysis API는 읽기만 합니다 (API 계정이 쓸 수 있는 표는 `events_daily` · `judgment_events` 두 개뿐). 원본: [schema.sql](backend/pipeline/jegap_pipeline/schema.sql), 설계: [v4-design.md](docs/v4-design.md) 3-2.

```mermaid
erDiagram
    model_version ||--o| serving_current : "현재 공개 판"
    model_version ||--o{ fair_price : "판 버전"
    complex ||--o{ fair_price : "단지"
    complex ||--o{ similar_complex : "기준 단지"
    complex ||--o{ similar_complex : "비교 단지"
    complex ||..o{ trade : "단지 (FK 없음)"
    complex ||..o{ judgment_events : "단지 (FK 없음)"

    model_version {
        text version PK "YYYY-MM"
        text confirmed_month "학습 확정월 m-2"
        int train_rows
        text model_file
        timestamptz published_at
    }
    serving_current {
        bool id PK "1행"
        text version FK
        date base_date "기준일 금요일 또는 1일"
    }
    complex {
        text complex_id PK "국토부 단지일련번호"
        text name
        text gu
        text dong
        text address_road
        float lat
        float lon
        int households
        int top_floor
        int built_year
        text tags "규칙 태그"
        text rebuild_stage
    }
    similar_complex {
        text complex_id PK,FK
        text scope PK "same_gu 또는 seoul"
        int rank PK
        text similar_id FK
        float distance
    }
    fair_price {
        text version PK,FK
        date base_date PK
        text complex_id PK,FK
        numeric area_m2 PK
        int floor PK
        int fair_price "만원"
        int range_low "80% 범위"
        int range_high
        bool judgeable
        text reference_reason "참고용 사유"
        float last_price "설명 근거"
    }
    trade {
        text trade_key PK "해시 + 순번"
        text complex_id
        numeric area_m2
        int floor
        date contract_date
        int price "만원"
        bool cancelled
        date first_seen "처음 본 날짜"
    }
    region_flow_weekly {
        date week PK
        text gu PK
        float sale_4w_pct
        int rank_4w
        float sale_supply_demand
    }
    policy_event {
        text event_id PK
        date announce_date
        date effective_date
        text name
        text target_gu
        text source_url
    }
    events_daily {
        date day PK
        text kind PK
        text complex_id PK
        int count
    }
    judgment_events {
        bigint id PK
        timestamptz hour "시 단위"
        text session_id "탭 단위 무작위, 쿠키 아님"
        text complex_id
        int asking_price "호가, 12개월 보관"
        text judgment
        text version
    }
```

- `fair_price`는 판(버전 × 기준일)마다 단지 × 전용면적 × 층 약 36만 행입니다. 화면이 보는 판은 `serving_current` 한 줄이 정하고, 새 판은 한 트랜잭션으로 쓴 뒤 마지막에 이 줄만 바꿉니다.
- 아직 없는 표 (설계에 있음): `pipeline_runs`(실행 기록) · `monitoring_monthly`(포함률 · MAPE 감시)는 ② 파이프라인 자동화, `llm_daily`(AI 비용 · 품질)는 AI 상담 단계에서 추가합니다.
- `judgment_events`에는 IP · 대화 내용 · 기기 정보를 넣지 않습니다.

### 데이터를 어디에 두나

| 데이터 | 지금 (개발) | 서버 운영 | 백업 |
|---|---|---|---|
| 코드 · 정책 CSV · 노트북 산출물(`data/`의 커밋분) · 모델 | GitHub | 같은 저장소에서 받음 | Git |
| 서빙 DB (적정가 · 거래 · 판정 기록) | PC의 Docker Postgres | 서버 Postgres (볼륨 10Gi) | 매일 `pg_dump` → 객체 저장소 (AWS 단계 S3, Oracle 단계 OCI Object Storage) |
| 날짜별 수집 원본 · 학습한 모델 파일 | PC | 서버 작업 볼륨 (20Gi) | 매달 객체 저장소로 복사 |
| 월 스냅숏 (학구도 · 대규모점포 등 최신판만 받을 수 있는 자료) | PC (`data/snapshots`, gitignore) | 서버 `snapshot-monthly` 작업 | 매달 객체 저장소로 복사 |
| 공시가격 호 단위 원본 (gitignore) | PC | 두지 않음 — 커밋된 중간 표를 씀 | — |

## 폴더 구조

```text
notebook/v2_5year_notebook/
├─ 01_data_collection.ipynb       실거래 수집
├─ eda/v2/                        V2 Feature (01 시장 → 02 학교·학원 → 03 정책 → 04 공급 → 05 인구·단지 속성 → 06 병합)
│   └─ 0Nx_*.py                   외부 데이터 수집 스크립트
├─ model/clustering/21_*.ipynb    군집 · 규칙 태그 · 유사 단지
├─ model/regression/11_*.ipynb    적정가 회귀 (+ v2_experiments/ 실험 스크립트 · 결과)
├─ model/classification/31_*.ipynb 지역 흐름 (+ v2_experiments/)
├─ eda/v3/                        V3 집 단위 재점검 (01 동 · 호별 공시가격 → 02 신규 단지 → 03 단지 가격 변화)
└─ eda/v1/ · model/*/[123]0_*     V1 기록
data/
├─ v2_5year_seoul/raw · processed  실거래 원본, Feature 테이블 (v2_trade · v2_complex · v2_region_month)
└─ external/                       외부 데이터 (대용량 원본은 .gitignore, 추출 결과만 커밋)
models/{clustering,regression,classification}/v1 · v2   모델 산출물
packages/apt-core/                 V4: 노트북 계산을 옮긴 학습 · 서빙 공용 패키지 (노트북 일치 테스트 T1~T9)
backend/pipeline/                  V4: 일괄 예측 → 서빙 표 쓰기
backend/analysis-service/          V4: analysis API (FastAPI, 서빙 표 읽기만)
frontend/web/                      V4: 웹 화면 (React + Vite)
infrastructure/                    V4: 로컬 서빙 DB(compose) · 실행 안내
docs/                              V4 설계서 · 서비스 기획서
```

## 실행 방법

```bash
python -m venv .venv && .venv\Scripts\activate    # Python 3.13
pip install -r requirements.txt
```

프로젝트 루트에 `.env`를 만들고 아래 키를 넣습니다 (수집 단계에서만 필요하고, 커밋된 `processed` 데이터로 모델 노트북은 바로 실행됩니다).

| 키 | 발급처 | 쓰임 |
|---|---|---|
| `DATA_GO_KR_API_KEY` | 공공데이터포털 | 국토부 실거래가 · 건축물대장 등 |
| `MOLIT_RENT_API_KEY` | 공공데이터포털 | 전월세 실거래 |
| `KAKAO_REST_API_KEY` | Kakao Developers | 주소 → 좌표 |
| `KSKILL_KOSIS_API_KEY` | KOSIS | 부동산원 주간 지수 · 인구 통계 |
| `KSKILL_BOK_ECOS_API_KEY` | 한국은행 ECOS | 기준금리 등 |
| `ODSAY_API_KEY` | ODsay LAB | 대중교통 통근 시간 |

실행 순서는 `01_data_collection` → `eda/v2` 01~06 → `21` → `11` → `31` → `eda/v3` 01~03입니다 (`eda/v3/01`은 호별 공시가격 원본이 필요해 `eda/v2/05b_download_official_price.py`를 먼저 실행).
11 · 31의 탐색 · 매달 재학습은 수 시간이 걸려 `v2_experiments/` 스크립트로 돌렸고, 노트북은 저장된 결과를 불러와 해석합니다.

## 데이터 원칙

- 공식 공개 데이터만 씁니다: 국토부 실거래가 · 건축물대장 · 공동주택 공시가격, 한국부동산원 주간 지수(KOSIS), 한국은행 ECOS, 학교 · 학원 · 상가 공공데이터, 청약홈 등.
- 민간 매물 사이트(호가)는 크롤링하지 않습니다. 호가는 서비스에서 사용자 입력으로 받습니다.

## 버전

| 태그 | 내용 |
|---|---|
| `v1.0` | V1: 5년치 데이터 군집 · 회귀 · 분류 |
| `v2.0-features` · `v2.1-clustering` · `v2.2-regression` | V2 Feature, 군집, 회귀 |
| `v2.3-classification` | **V2 Release**: 회귀 보완 2 + 31 분류 ([Release](https://github.com/Overlay1010/jegap/releases/tag/v2.3-classification)) |
| `v2.4-regression-review` | V2 마무리: 회귀 보완 3~5 점검 (모델 변경 없음) |
| `v3.0-unit-review` | **V3 Release**: 집 단위 재점검 EDA 1~3 + 추가 회귀 시험 1회, 모델 유지 |

다음 계획:

| 버전 | 내용 |
|---|---|
| V4 | 서비스: `apt-core` 모듈화 · 데이터 갱신 파이프라인 · 웹 MVP · AI 레이어 |
| V5 | 아파트 지역 확장: 수도권(경기 · 인천) → 광역시 · 전국 |
| V6 | 오피스텔 · 빌라 등 주택 유형 확장 |

## 라이선스

[GPL-3.0](LICENSE)
