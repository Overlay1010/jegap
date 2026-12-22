# apt-core

V2 노트북에서 검증한 계산을 그대로 옮긴 패키지 (설계: [docs/v4-design.md](../../docs/v4-design.md) 1장).

- **순수 함수:** DataFrame + 기준일을 받아 DataFrame을 돌려준다. 네트워크 · 파일 쓰기 · 환경변수 읽기 없음
- **노트북은 기록:** 노트북은 고치지 않는다. 계산이 바뀌면 여기서만 바꾸고 테스트 기준값도 같이 바꾼다
- **일치 테스트:** 기준값은 커밋된 노트북 산출물(`data/v2_5year_seoul/processed/`, `models/regression/v2/`)

```bash
uv sync --all-packages      # 저장소 루트에서, 잠금 파일(uv.lock) 그대로
cd packages/apt-core && uv run pytest
```

| 모듈 | 노트북 출처 | 테스트 |
|---|---|---|
| `registry.py` | 06 레지스트리 (`v2_feature_registry.csv`) | T8 |
| `features/last_trade.py` | 06 직전 거래 · 시세 보정 (셀 22 · 24) | T1 |
| `features/base.py` | V1 정제(해제만 제외) · 기본 Feature 10개 (V1 01 노트북) | T1 + 경과월 기준 고정 |
| `features/complex.py` | 05b 대장 물리 속성 · 공시가격 · 면적 구성 · 재건축 단계 (원본 → 중간 산출물 → 거래 21열) | T1 + 공시 7월 경계 · 미래 고시일 제외. 공시 원본(gitignore)이 없으면 공시 테스트는 건너뜀 |
| `features/school.py` | 02b 학교 23개 (EDSS 학교 표 → 좌표 × 학교기준연도, 6월 공시 경계) | T1 + 학교명 · 기준연도 일치 |
| `features/academy.py` | 02c 학원 6개 (상가정보 교육 업종 → 결손 분기 제외 · 기준월+3개월, 학원가 DBSCAN) | T1 + 학원가 목록 · 스냅샷 일치 |
| `features/policy.py` | 03 정책 41개 (구 × 월 32 · 거래 9, 예상가격 포함). 토허 단지명 정규식은 `data/external/policy_permit_complex_rules.csv`로 옮김 | T1 + 기준월 · 계약일 이후 발표 제외 · 잘못 넣은 구간을 잡는 시험의 시험 · `check_zone_links`(이벤트 ↔ 구간 표 연결, 만료됐는데 열린 구간은 **오늘 날짜로** 실패) |
| `features/supply.py` | 04 공급 14개(공식 인허가 · 준공, 미분양, 청약홈 분양공고) + 06 재고 대비 6개 | T1 + m-2월 · 공고일 이후 제외 · 시차 1이면 실패 |
| `features/demographics.py` | 05 인구 15개 + 구별 재고 (KOSIS 원본 표 7개부터) | T1 + 데이터월 m-2 이후 제외 · 시차 1이면 실패. 매입자 4열만 M+3(공표가 M+2월 초, R20) — 노트북 값의 한 달 뒤와 완전 일치 · M+2면 실패 |
| `features/market_leading.py` | 01 시장 선행 16개 (R-ONE 수급 · 가격지수 CSV, 한국은행 CSI · CCSI 엑셀 원본부터) | T1 + 공표 전 값 제외 · 시차 줄이면 실패 · 월이 빠지면 실패 · 서빙 달(부동산원 m-2 · 한국은행 m-1까지)로 이어도 같은 값 (R18) |
| `features/market.py` | 06 구 · 서울 매매 시장 (확정월, 셀 3 · 5) | T1 + V1 재현(시차 1) · 잘라내기 · m-2월 자료로 질의 달까지 이어도 같은 값, 자료가 모자라면 실패 (R18) |
| `features/rent.py` | 06 전세 · 월세 15개(+ 출처 3개 ablation) · 구 × 월 15열 (국토부 전월세 원본부터, 셀 8 · 9) | T1 + m-2월까지만 남기고 질의 달까지 패널을 이어도 같은 값 · 시차 1이면 실패 · 자료가 m-2월에 못 미치면 실패. V1 재현은 노트북에서만 한다 — V1 방식(전체 기간 패널)이 미래 정보가 섞이는 방식이라 패키지에 넣지 않았고, 노트북 셀 9를 지금 데이터로 다시 돌려 V1 오차 0.0 · 패키지 = 노트북 18열 일치를 확인 (2026-11-29) |
| `features/location.py` | 06 위치 4개 (역 · 역 출입구 개통일, 계약월 1일 영업 대규모점포, 분기별 직장인구 상위 10개 행정동, 셀 14 ~ 16). 유치원(ablation)은 옮기지 않음 | T1 + 개통일 당일 경계 · 개통일 · 분기 시차 무시하면 실패 · 새 역 ID · 멈춘 직장인구 · 점포 목록 · 좌표 없는 영업 점포는 실패 (R15) |
| `features/rate.py` | 06 금리 (기준금리 m-1 · 대출금리 m-2, 셀 12) | T1 + 잘라내기 · 마지막 달 대출금리 공표 전에도 질의 달 값이 같음 (outer join + 월 달력, R18) |
| `merge.py` | 06 병합: 모듈 Feature → 모델 입력 201열 (레지스트리 순서 · dtype), 서빙 질의 행(`query_rows`: 단지 · 면적 · 층 · 기준일 → 중개거래 가상 행, 단지 고정 속성은 다수 표기 `complex_table`), 그날 걸려 있는 판의 기준일(`serving_date`: 이전 마지막 금요일, 1일보다 앞이면 1일) | T2 (234,302행 × 201열 완전 일치 — 2026-12-04부터 매입자 4열은 R20으로 한 달 늦춰 197열 비교 + 4열은 test_demographics) · T3 (Test 중개 37,923건 중 37,922건, 1건은 원본 구 표기 오류 R17) · 시점 검사(그날 공표분 원본만으로 만든 질의 행 = 그날 계약 학습 행, 평소 1개 · `APT_CORE_SLOW=1`이면 5개 날짜 + 한 단계 일찍 자르면 실거래 · 인구는 실패, 나머지는 값이 달라짐) · 서빙 달(2026-08-07) 공표분 = 전체 원본, 필수 165열 · 주간 서빙(Valid 중개 32,193건을 금요일 판으로: 다른 열은 직전 거래 · 지수 8개와 금요일 뒤 시행 정책 · 재건축뿐, '8개만 갱신'이면 정책 열 1,888행 차이 → 전체 재계산, `APT_CORE_SLOW=1`이면 주간 백테스트 MAPE 4.557 · 4.609 · 4.777 재현) |
| `sources.py` | 원본 파일 → merge 입력 표: `read`(원본 읽기) · `build`(표 만들기) — 시점 검사가 그 사이에서 원본을 자른다. 공시가격 원본(gitignore)이 없으면 커밋된 공시 중간 표를 읽는다(CI) | T2 · T3가 함께 검증, 중간 표 = 원본 계산은 test_complex (R13 `official`) |
| `models/regression.py` | 11 학습(`train`, 최종 학습 셀 그대로) · 저장 모델 추론 | T4 · T5 (다시 학습한 모델 트리 텍스트 = 저장 모델, 스레드만 다르면 예측 차 ≤ 1e-9는 `APT_CORE_SLOW=1`) |
| `models/interval.py` · `models/grade.py` | 80% 범위(최근 3개월 OOF 잔차 분위수, 단지 × 가격대 × 흐름) · 등급 · 참고용 사유 | T6 (2026-08 범위표 · Test 등급 완전 일치, 흐름 구간 = r11_interval5, 참고용 Test 2,674건 67.4%) |
| `region_flow.py` · `tags.py` · `similar.py` | 구 × 주 4주 흐름 순위 · 권역 수급 / 단지 규칙 태그 13종 / 유사 단지 KNN(같은 구 · 서울 전체 5개) | T9 (gu_trend_weekly · complex_tags · similar_complexes 완전 일치, 원본 → 단지 표 → 태그 · 유사 단지 끝까지) |
| `profile.py` | 06 9장 단지 표(v2_complex): 고정 속성 + 기준일 값(위치 · 학원 수 · 공시 · 재건축 단계), 시점별 `{열}_{시점}` | R19 (77열 완전 일치, 대규모점포 `_최신`만 06의 '현재 영업' 목록 대신 날짜 규칙 — 그 목록이면 일치, 유치원 · 응급의료기관 제외) |
| `guards.py` | 서빙 행 검사: 학습 최근 12개월 결측 없던 165개 열 (`required_non_null.json`) | R11 |

원본 → 중간 산출물 단계도 옮겼다: 미분양 엑셀(`supply.parse_unsold`) · EDSS(`school.merge_edss` · `edss_school_table`) · 상가정보(`academy.extract_education`) · 공시가격(`complex.official_units` · `official_tables` · `unit_mix`). 원본은 gitignore라 CI에서는 건너뛰고, 전체 대조는 `APT_CORE_SLOW=1 pytest packages/apt-core`. 대조가 통과하면 `tests/raw_verified.json`에 코드 지문 · 원본 목록이 기록되고, 원본이나 파싱 코드가 바뀌었는데 다시 안 돌리면 평소 테스트가 실패한다 (기록 파일도 같이 커밋).
