# 오피스텔 모델 실험 (노트북 04)

`04_model.ipynb`가 읽는 실험 결과와 그 결과를 만든 스크립트. 중간 결과는 `work/officetel04/`(커밋 안 함), 요약은 이 폴더의 csv.

| 순서 | 명령 | 내용 |
|---|---|---|
| 1 | `python o4_feat.py` · `serve` · `nobulk` | 입력 표 (계약일 기준 · 판 기준일 기준 · 일괄 매매 뺀 것), 각 40초 |
| 2 | `python o4_blocks.py` | 입력 묶음 고르기 |
| 3 | `python o4_form.py A` · `B` | 맞히는 값의 형태 · 손실 |
| 4 | `python o4_tune.py 0` · `1` | 설정 무작위 탐색 44개 → `o4_tune.csv` |
| 5 | `python o4_wf.py C` · `2023-09_2025-06` | 새 시드로 확인 · 달마다 다시 배우기 |
| 6 | `python o4_b.py` | 최근 거래 보정 B → `o4_recent.csv` |
| 7 | `python o4_final.py 2025-07_2025-12` · `2026-01_2026-06`, `python o4_judge.py 검증` · `시험` | 검증 · 시험 |
| 8 | `python o4_bulk.py now` · `drop` | 일괄 매매 빼기 시험 (시험 결과를 본 뒤, 학습 기간 안에서만) |
| 9 | `python o4_report.py` | 2 ~ 5 · 8을 `o4_select.csv`로 |

## 80% 범위 (노트북 05)

위 5 · 7이 만든 달별 예측(`o4_wf_2023-09_2025-06` · `o4_fin_*` · `o4_serve_*`)을 쓴다. 기준은 `o5_lib.py` 맨 위.

| 순서 | 명령 | 내용 |
|---|---|---|
| 1 | `python o5_pick.py` | 구간 4가지 × 기간 3가지 × 양끝 3가지 + 오차 크기 모델 → `o5_pick.csv` |
| 2 | `python o5_judge.py 검증` · `시험` | 고른 규칙 확인 → `o5_검증.csv` · `o5_시험.csv` |

## 비슷한 건물 (노트북 06)

`python o6_similar.py` — 군집 · 좌표 · 조건으로 5곳 뽑기 비교 → `o6_similar.csv` (6초). 기준은 파일 맨 위.

## 공용 코드 비교용 표본

`python o7_expected.py 2023-09_2024-08` · `2024-09_2025-07` · `2025-08_2026-06`(달별 예측, 나란히 돌려 3분쯤) → `python o7_expected.py`(성적 비교 · `packages/apt-core/tests/officetel_*.parquet` 저장). 같은 날 전세가 여러 건일 때의 정렬을 고친 값이다.

## 기준시가가 늦게 올라올 때

`python o4_lag.py 2025` · `2026` — 1 ~ 3월 거래에 전년도 기준시가를 붙였을 때의 오차 (각 1분 반). 결과는 [v4-design](../../../docs/v4-design.md) 1-6.
