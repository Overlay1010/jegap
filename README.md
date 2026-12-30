# JeGap (제값) — ML 적정가 예측 · LLM 상담 서울 아파트 · 오피스텔 B2C 서비스

**보고 있는 집 가격이 실거래 기준으로 어디쯤인지 알려 주는 서비스.** 서울 아파트 5년치 실거래로 학습한 모델과 오피스텔 전용 모델이 단지(건물) · 평형 · 층마다 예상 거래가와 예상 가격대를 계산하고, 사용자가 본 매물 가격(호가)을 넣으면 그 가격대 어디쯤인지와 **그 숫자가 나온 과정**(마지막 거래 → 구 집값 변화 → 층 · 단지 특성)을 보여 준다.

> 이름의 Gap은 거래가와 예상 거래가의 차이를 뜻한다. 예상 거래가는 실거래가로 학습한 통계 추정이며 감정평가가 아니다.

![데모: 첫 화면 → '송파' 검색 → 송파구 단지 목록 · 동 말풍선 → 헬리오시티 단지 패널 → 층별 예상 가격대 → 매물 가격 28억 비교](docs/images/demo.gif)

> **V4 (2026-12) — 서비스 완성.** 데이터 수집 → 예측 → 서빙 DB → 분석 API → 웹 화면 → AI 상담까지 이어져 있습니다. 데모 서버는 비용 때문에 필요할 때만 켭니다(2026-12-23 현재 꺼짐). 자동 갱신과 새 버전 자동 배포는 PC에서 서버를 흉내 내 확인했고, 실제 서버에서는 다음에 켤 때 처음 돌아갑니다. 사용성 시험은 아직 하지 않았습니다. 다음은 수도권 확장입니다.

## 한 번의 흐름

1. **찾기** — 첫 화면 한 칸에서 아파트 · 오피스텔 · 지역(구 · 동) · 초등학교 이름으로 검색. 위쪽 '아파트 | 오피스텔'로 유형을 바꾼다. 지도는 넓게 보면 구, 가까이 보면 동, 더 가까이 보면 단지 말풍선(3.3㎡(평)당 예상 거래가, 단지는 전체 가격)
2. **단지 패널** — 평형을 고르면 예상 거래가 · 층별 예상 가격대(도면처럼 층 단면 위 치수선) · 같은 평형 최근 거래 · 구 최근 4주 집값 변화 · 비교해 볼 만한 단지 · 배정 초등학교
3. **매물 가격 비교** — 층과 가격을 넣으면 "예상 가격대 안이에요 / 높은 편이에요 …"와 차이 %, 예상 거래가가 나온 4단계 설명. 거래가 오래됐거나 없는 집은 판정하지 않고 "비교하기 어려워요"

| 첫 화면 | 지역 · 단지 목록 | 단지 패널 |
|---|---|---|
| ![첫 화면: 구 말풍선과 검색 카드](docs/images/home.png) | ![송파구 단지 목록과 동 말풍선](docs/images/region.png) | ![헬리오시티 단지 패널](docs/images/complex.png) |
| **매물 가격 비교 결과** | **어두운 테마** | **휴대폰** |
| ![매물 가격 28억 비교 결과와 4단계 설명](docs/images/judge.png) | ![어두운 테마의 지역 화면](docs/images/dark.png) | ![휴대폰 아래 시트의 단지 패널](docs/images/phone.png) |

화면 그림은 2026-12-04 기준 자료를 녹화한 API 응답(브라우저 테스트와 같은 것)으로 다시 만든다 (`frontend/web/scripts/readme-shots.mjs`, DB 없이).

## 무엇이 다른가

- **사용자가 이미 보는 값과 겨룬다.** 모델은 "같은 단지 · 같은 면적 직전 실거래가"(6.67%)보다 정확해야 의미가 있다 — 2026 상반기 중개거래 MAPE는 V2 모델 5.35%, 지금 서비스는 최근 거래 보정을 더해 **4.99%**다. V2 모델은 직전 거래가 1년 안에 있는 집에서는 "직전 거래가 × 구 시세 변화" 대비 상대 개선 14 ~ 18%(2024-07 ~ 2026-06 중개거래)로, 그 차이가 왜 나는지를 설명 단계로 보여 준다 (아파트 기준)
- **시점을 속이지 않는다.** 모든 Feature는 그 거래 시점에 공표돼 있던 값만 쓰고(신고 기한 30일 · 지수 공표일 · 공시일), 서비스 판도 같은 규칙으로 만든다. 노트북 계산을 서비스 패키지(`apt-core`)로 옮기며 **노트북 산출물과 값이 같음**을 테스트로 확인했다(Windows는 완전히 같음, Linux x64 · arm64 CI는 실수 끝자리 차이만 허용)
- **안 되는 건 안 된다고 남긴다.** 후보 Feature · 학습 방법은 결과를 보기 전에 정한 기준으로만 채택한다. 지금까지 불채택: 보완 3 ~ 5의 후보 6개, V3 집 단위 점검 후보 전부, V4 신규 단지 보정(2026-12, 아래). 지역 상승 예측은 최근 4주 흐름 기준선을 못 넘어 확률을 보여 주지 않는다
- **예상 가격대는 실제로 맞는 폭이다.** 최근 3개월 실제 거래 10건 중 8건이 들어오도록 폭을 매달 다시 정하고(실제 포함률 81.7 ~ 86.7%, 2026-07 ~ 10), 오차가 큰 집단(신규 단지 · 직전 거래 1년+)은 판정하지 않는다

## V4 결과 요약 — 서비스

| 만든 것 | 내용 |
|---|---|
| **최근 거래 보정** | 신고된 지 얼마 안 된 거래의 오차로 지금 예측을 고친다. 2026 상반기 중개거래 MAPE 5.35 → **4.99%**, 마지막 판정 2026-11 4.66 → **4.59%** ([노트북](notebook/seoul_apartment/model/regression/12_recent_trades.ipynb)) |
| **서울 오피스텔** | 전용 모델, 건물 3,015곳. 화면에 있는 집 MAPE 검증 5.28% · 시험 5.90%. 같은 지도에서 '아파트 \| 오피스텔'로 바꿔 본다 ([노트북](notebook/seoul_officetel)) |
| **경기 · 인천** (V5 진행 중) | 아파트 9,970곳 · 오피스텔 4,341곳을 같은 지도에서 본다. 개발 PC에서 확인했고 아직 서버에 올리지 않았다 ([설계](docs/web-design.md)) |
| **AI 상담** | **AI(Claude Haiku 5.5)는 자유 질문에만 쓴다.** 숫자는 분석 API에서만 받고, 답에 나온 숫자를 모두 검사해 근거에 없으면 버린다. 하루 비용 상한. 버튼 3개는 AI가 아니다: '왜 이 가격'과 '신혼부부'는 서버가 규칙으로 쓴 문장, '통근'은 대중교통 경로 검색 ([설계](docs/ai-design.md)). 답의 품질은 채점 AI가 평가하고 Claude가 다시 읽은 뒤, 마지막 평가의 답 90개는 사람이 모두 확인했다 |
| **자동 갱신** | 매주 금요일 다시 계산 · 매달 1일 다시 학습. 결과가 이상하면 공개하지 않고 지금 판을 그대로 둔다. PC에서 확인했고, 실제 서버에서 예약 시각에 돌아간 적은 아직 없다 |
| **자동 배포** | k3s + Helm + Argo CD. `main`에 올리면 새 버전으로 바뀐다. PC에서 서버를 흉내 낸 연습에서 새 버전으로 바뀌는 동안 끊긴 요청 102번 중 0번 |
| **알림 (디스코드)** | 앱 오류(짐작되는 원인 포함) · 갱신과 백업 실패 · 사이트가 안 열림 · 매주 정부와 서울시의 부동산 정책 발표 |

시험했지만 넣지 않은 것: 딥러닝(TabM)을 섞으면 4.364 → 4.278%로 나아지지만 미리 정한 기준 0.1%p에 못 미쳐 불채택([노트북](notebook/seoul_apartment/model/regression/13_deep_learning.ipynb)). 신규 단지 보정은 아래. 자세한 과정은 [v4-design.md](docs/v4-design.md).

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
- 후보 Feature와 학습 방법은 **결과를 보기 전에 정한 채택 규칙**으로 판정합니다. 보완 3~5에서 6개 후보를 시험했고 모두 불채택이라 모델을 바꾸지 않았습니다 ([실험 기록](notebook/seoul_apartment/model/regression/v2_experiments/README.md)).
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

같은 단지 안 집 차이(향 · 조망 · 수리 상태)는 공개 데이터에 거의 담겨 있지 않습니다. 다음 정보는 서비스에서 사용자가 입력하는 호가입니다 ([V3 노트북](notebook/seoul_apartment/eda/v3)).

## V4 신규 단지 시험 (2026-12, 불채택)

신규 단지(그 달 학습 데이터에 거래가 없던 단지) 중개거래는 오차가 기존 단지의 2.5배다 — 5년 매달 재학습 4,049건 MAPE 12.0%(기존 5.0%), 최신 판 128건 13.5%. 전체 0.1%p 기준은 0.8% 집단의 개선을 원리상 못 잡아서 **신규 거래만으로** 판정하는 기준을 미리 정하고 시험했다.

| 후보 | 2024 ~ 2025 반기 4개 평균 | 판정 |
|---|---|---|
| 지금 모델 | 11.28% | — |
| 신규에만 잔차 보정 (이웃 시세 · 공시 · 준공 · 세대수) | 11.85% (반기 4개 · 시드 3개 모두 악화) | 불채택 |
| 이웃 시세와 반반 섞기 | 13.73% | 불채택 |
| 모든 거래 모델에 세대당 대지면적(건축물대장) 추가 | 11.07 → 11.18% (평가 코드 다름, 기준선도 다시 돌림) | 불채택 |
| 분양권 · 입주권 실거래 추가 | 신규 중 분양권 이력 거래 78건(청약홈 분양가 더해도 86건) — 미리 정한 100건 미만 | 판단 보류 |

신규 단지 잔차의 평균이 시장 국면에 따라 부호가 바뀐다(하락기 −1.3 ~ −6.9%, 상승기 +1.9 ~ +3.6%) — 과거 신규 거래로 배운 보정이 다음 국면에서 반대로 작동했다. 신규 단지는 화면에서 '비교하기 어려워요'로 둔다 ([사전 등록 · 결과](notebook/seoul_apartment/model/regression/v2_experiments/r11_newcx_plan.md)).

## V4 서비스 데이터

### 서빙 DB (Postgres `serving` 스키마)

파이프라인이 미리 계산해 쓰고, analysis API는 읽기만 합니다 (API 계정이 쓸 수 있는 표는 `events_daily` · `judgment_events` 두 개뿐). 그림은 주요 칸만 적었습니다. 원본: [schema.sql](backend/pipeline/jegap_pipeline/schema.sql), 설계: [v4-design.md](docs/v4-design.md) 3-2.

```mermaid
erDiagram
    model_version ||--o| serving_current : "현재 공개 판"
    model_version ||--o{ fair_price : "판 버전"
    complex ||--o{ fair_price : "단지"
    complex ||--o{ similar_complex : "기준 단지"
    complex ||--o{ similar_complex : "비교 단지"
    model_version ||--o{ area_version : "판 버전"
    complex ||--o{ area_version : "평형"
    complex ||..o{ trade : "단지 (FK 없음)"
    complex ||..o{ judgment_events : "단지 (FK 없음)"

    model_version {
        text version PK "YYYY-MM, 오피스텔은 YYYY-MM-officetel"
        text confirmed_month "학습 확정월 m-2"
        int train_rows
        text model_file
        timestamptz published_at
    }
    serving_current {
        text kind PK "apartment 또는 officetel"
        text version FK
        date base_date "기준일 금요일 또는 1일"
    }
    complex {
        text complex_id PK "국토부 단지일련번호, 오피스텔은 구 코드 + 해시"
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
    area_version {
        text version PK,FK
        date base_date PK
        text complex_id PK,FK
        int pyeong PK "전용면적 반올림 ㎡"
        int total "대표 면적의 예상 거래가"
        bool is_default "첫 화면 평형"
    }
    school {
        text name PK
        text kind
        float lat
        float lon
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
    judgment_monthly {
        date month PK
        text gu PK
        text price_band PK
        text judgment PK
        numeric ratio PK "호가 / 예상 거래가"
        int n
    }
```

- `fair_price`는 판(버전 × 기준일)마다 단지 × 전용면적 × 층으로 아파트 약 36만 행, 오피스텔 약 8.7만 행입니다. 화면이 보는 판은 `serving_current`가 유형(아파트 · 오피스텔)마다 한 줄로 정하고, 새 판은 한 트랜잭션으로 쓴 뒤 마지막에 이 줄만 바꿉니다.
- 아직 없는 표 (설계에 있음): `pipeline_runs`(실행 기록)는 만들지 않고 디스코드 알림 · Job 기록으로 대신합니다. `monitoring_monthly`(포함률 · MAPE 감시)는 아직 없습니다. `llm_daily`(AI 비용 · 품질)는 하루 요약 뷰 `ai.daily_summary`로 대신합니다.
- AI 상담은 따로 `ai` 스키마를 씁니다(`usage_daily` 한도 · `answer` 답 저장 · `call` 호출 기록 · `feedback`). 호출 기록에는 질문과 답의 원문을 넣지 않습니다.
- `judgment_events`에는 IP · 대화 내용 · 기기 정보를 넣지 않습니다. 12개월이 지난 달은 자동 갱신 때 `judgment_monthly`(월 · 구 · 가격대 · 판정 단계 · 호가/예상 거래가 비율별 건수)로 모으고 원본은 지웁니다.

### 데이터를 어디에 두나

| 데이터 | 지금 (개발) | 서버 운영 | 백업 |
|---|---|---|---|
| 코드 · 정책 CSV · 노트북 산출물(`data/`의 커밋분) · 모델 | GitHub | 같은 저장소에서 받음 | Git |
| 서빙 DB (적정가 · 거래 · 판정 기록) | PC의 Docker Postgres | 서버 Postgres (볼륨 10Gi) | 매일 `pg_dump` → 객체 저장소 (AWS 단계 S3, Oracle 단계 OCI Object Storage) |
| 날짜별 수집 원본 · 학습한 모델 파일 | PC | 서버 작업 볼륨 (20Gi) | 없음 — 없어지면 다시 받고 다시 학습 |
| 월 스냅숏 (학구도 · 대규모점포 등 최신판만 받을 수 있는 자료) | PC (`data/snapshots`, gitignore)에서 매달 직접 실행 | 서버 작업은 아직 없음 | 없음 |
| 공시가격 호 단위 원본 (gitignore) | PC | 두지 않음 — 커밋된 중간 표를 씀 | — |

## 폴더 구조

```text
notebook/seoul_apartment/          서울 아파트
├─ 01_data_collection.ipynb       실거래 수집
├─ eda/v2/                        V2 Feature (01 시장 → 02 학교·학원 → 03 정책 → 04 공급 → 05 인구·단지 속성 → 06 병합)
│   └─ 0Nx_*.py                   외부 데이터 수집 스크립트
├─ model/clustering/21_*.ipynb    군집 · 규칙 태그 · 유사 단지
├─ model/regression/11_*.ipynb    적정가 회귀 (+ v2_experiments/ 실험 스크립트 · 결과)
├─ model/classification/31_*.ipynb 지역 흐름 (+ v2_experiments/)
├─ eda/v3/                        V3 집 단위 재점검 (01 동 · 호별 공시가격 → 02 신규 단지 → 03 단지 가격 변화)
└─ eda/v1/ · model/*/[123]0_*     V1 기록
notebook/seoul_officetel/          서울 오피스텔 (01 수집 → 02 EDA → 03 위치 → 04 모델 → 05 가격대 → 06 비슷한 건물)
notebook/capital_apartment/        경기 · 인천 아파트 (목차 README.md)
├─ 01 ~ 05                         자료 살펴보기 · 입력 만들기 (거래 → 단지 → 지역 → 건물 → 학교)
├─ 06 ~ 12                         모델 비교 · 80% 범위 · 약점 · 더 넣어 본 자료
└─ experiments/                    학습 스크립트 (weak_spots/ = 오차를 더 줄일 수 있나)
notebook/capital_officetel/        경기 · 인천 오피스텔 (목차 README.md, 01 입력 → 02 모델 → 03 남은 확인, experiments/)
notebook/v1_1year_notebook/ · backup/  V1과 그 전 기록
data/
├─ v2_5year_seoul/raw · processed  실거래 원본, Feature 테이블 (v2_trade · v2_complex · v2_region_month)
├─ officetel_seoul/                오피스텔 실거래 · 건물 자료
├─ capital/                        경기 · 인천 서비스가 읽는 중간 표
├─ v1_1year/                       V1 자료
└─ external/                       외부 데이터 (대용량 원본은 .gitignore, 추출 결과만 커밋)
models/{clustering,regression,classification}/v1 · v2   모델 산출물
packages/apt-core/                 V4: 노트북 계산을 옮긴 학습 · 서빙 공용 패키지 (노트북 일치 테스트 T1~T9)
backend/pipeline/                  V4: 자료 수집 · 매달 학습 · 일괄 예측 → 서빙 표 쓰기, 정책 발표 알림
backend/analysis-service/          V4: analysis API (FastAPI, 서빙 표 읽기만)
backend/ai-service/                V4: AI 상담 (FastAPI, Claude Haiku 5.5 · 숫자 검사 · 한도 · Langfuse, eval/ = 평가 세트)
frontend/web/                      V4: 웹 화면 (React + Vite + Leaflet, 브라우저 테스트 Playwright)
infrastructure/                    V4: 로컬 서빙 DB(compose) · 서버(Terraform · k3s · Helm · Argo CD) · 배포 연습 · 실행 안내
docs/                              V4 설계서 · 웹 화면 · AI 상담 설계 · 서비스 기획서 · 용어 (images/ = README 그림)
```

## 실행 방법

서비스(서빙 DB → 일괄 예측 → API → 웹 화면)를 PC에서 켜는 방법은 [infrastructure/README.md](infrastructure/README.md). 아래는 노트북 · 모델 재현용이다.


```bash
python -m venv .venv && .venv\Scripts\activate    # Python 3.13
pip install -r requirements.txt
```

프로젝트 루트에 `.env`를 만들고 아래 키를 넣습니다. 모델 노트북은 커밋된 `processed` 데이터로 키 없이 실행됩니다. 서비스를 켤 때 쓰는 값(DB 비밀번호 등)은 [infrastructure/README.md](infrastructure/README.md)에 있습니다.

| 키 | 발급처 | 쓰임 |
|---|---|---|
| `DATA_GO_KR_API_KEY` | 공공데이터포털 | 국토부 실거래가 · 건축물대장 등 |
| `MOLIT_RENT_API_KEY` | 공공데이터포털 | 전월세 실거래 |
| `KAKAO_REST_API_KEY` | Kakao Developers | 주소 → 좌표, 통근 도착지 찾기 |
| `KSKILL_KOSIS_API_KEY` | KOSIS | 인구 통계 |
| `KSKILL_BOK_ECOS_API_KEY` | 한국은행 ECOS | 기준금리 등 |
| `ODSAY_API_KEY` | ODsay LAB | 대중교통 통근 시간 |
| `RONE_API_KEY` | 한국부동산원 R-ONE | 집값 지수 등 부동산 통계 |
| `SEOUL_API_KEY` | 서울 열린데이터광장 | 서울시 자료 수집 |
| `VWORLD_API_KEY` | 브이월드 | 화면 배경지도, 지역 경계 |
| `SCHOOLINFO_API_KEY` | 학교알리미 | 학교 자료 (노트북) |
| `ANTHROPIC_API_KEY` | Claude Console | AI 자유 질문 (유료) |

실행 순서는 `01_data_collection` → `eda/v2` 01~06 → `21` → `11` → `31` → `eda/v3` 01~03입니다 (`eda/v3/01`은 호별 공시가격 원본이 필요해 `eda/v2/05b_download_official_price.py`를 먼저 실행).
11 · 31의 탐색 · 매달 재학습은 수 시간이 걸려 `v2_experiments/` 스크립트로 돌렸고, 노트북은 저장된 결과를 불러와 해석합니다.

## 데이터 원칙

- 공식 공개 데이터만 씁니다: 국토부 실거래가 · 건축물대장 · 공동주택 공시가격, 한국부동산원 주간 지수, 한국은행 ECOS, 학교 · 학원 · 상가 공공데이터, 청약홈 등.
- 민간 매물 사이트(호가)는 크롤링하지 않습니다. 호가는 서비스에서 사용자 입력으로 받습니다.

## 버전

| 태그 | 내용 |
|---|---|
| `v1.0` | V1: 5년치 데이터 군집 · 회귀 · 분류 |
| `v2.0-features` · `v2.1-clustering` · `v2.2-regression` | V2 Feature, 군집, 회귀 |
| `v2.3-classification` | **V2 Release**: 회귀 보완 2 + 31 분류 ([Release](https://github.com/Overlay1010/jegap/releases/tag/v2.3-classification)) |
| `v2.4-regression-review` | V2 마무리: 회귀 보완 3~5 점검 (모델 변경 없음) |
| `v3.0-unit-review` | **V3 Release**: 집 단위 재점검 EDA 1~3 + 추가 회귀 시험 1회, 모델 유지 |
| `v4.0-service` | **V4 Release**: 서비스(수집 · 예측 · API · 웹 · AI 상담 · 자동 갱신과 배포), 최근 거래 보정, 서울 오피스텔 |

다음 계획:

| 버전 | 내용 |
|---|---|
| V5 | 지역 확장: 수도권(경기 · 인천) 아파트 · 오피스텔 → 광역시 · 전국 |
| V6 | 빌라 등 주택 유형 확장 (오피스텔은 2026-12-04 결정으로 앞당겨 2026-12에 붙임) |

## 라이선스

[GPL-3.0](LICENSE)
