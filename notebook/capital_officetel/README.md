# 경기 · 인천 오피스텔 노트북 목차

서울 오피스텔 모델([seoul_officetel](../seoul_officetel))을 경기 · 인천에 맞춘 기록. 거래 정리는 [capital_apartment/01](../capital_apartment/01_trades.ipynb)에서 아파트와 함께 했다. 2026-12-30 전의 글에 나오는 "노트북 12 · 13 · 14"는 지금의 01 · 02 · 03이다.

| 노트북 | 물음 | 답 | 스크립트 (`experiments/`) |
|---|---|---|---|
| [01 입력](01_data.ipynb) | 재료가 다 있나 | 있다. 서울과 같은 입력 34개를 만듦 | |
| [02 모델](02_model.ipynb) | 한 모델로 배울까 | 서울 따로, 경기 · 인천은 함께 | `offi_one_vs_region.py` |
| [03 남은 확인](03_checks.ipynb) | 설정값 · 범위 · 이상한 직전 거래 | 설정 그대로, 범위는 시군구마다 크기를 곱함 | `offi_tune.py` · `offi_range.py` · `offi_rest.py` |

## 오차를 더 줄일 수 있나 (2026-12-30, 진행 중)

숫자는 [v4-design](../../docs/v4-design.md)의 "약한 곳의 오차를 줄일 수 있나". 스크립트는 [experiments/weak_spots](experiments/weak_spots)에 있고 번호 순서대로 돌린다(1 · 4번이 만든 표를 나머지가 쓴다).

| 스크립트 | 물음 | 답 |
|---|---|---|
| `offi_1_rows` | (다른 스크립트가 쓰는 표) | |
| `offi_2_floor` | 다른 실제 거래로 맞혀도 이만큼 틀리나 | 0.1 ~ 0.2%p 차이로 비슷하다 |
| `offi_3_recent_fix` | 최근 틀린 만큼 고치면 | 탈락 |
| `offi_4_near_apartment_rows` · `offi_5_near_apartment` | 근처 아파트 시세를 넣으면 | 탈락 |
| `offi_6_place_market` | 역 · 점포 · 일자리 · 금리 · 인구를 넣으면 | 탈락 |
| `offi_7_predictable` | 틀릴 집을 미리 가를 수 있나 | 된다 |
| `offi_8_odd_deals` | 크게 틀린 거래는 비정상 거래인가 | 절반쯤만 흔적이 있다 |
| `offi_9_input_check` | 입력값이 맞나 | 1,500건 다시 세어 틀린 것 없음 |
