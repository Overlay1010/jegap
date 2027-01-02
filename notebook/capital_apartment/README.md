# 경기 · 인천 아파트 노트북 목차

번호 순서대로 읽는다. 노트북은 결과와 결론을 담고, 오래 걸리는 학습은 `experiments/`의 스크립트가 한다(결과를 보기 전에 정한 규칙은 스크립트 맨 위). 중간 결과는 `data/snapshots/capital/2026-12/`에 쌓이고 저장소에 올리지 않는다. 오피스텔은 [capital_officetel](../capital_officetel/README.md).

## 자료 살펴보기 · 입력 만들기

| 노트북 | 하는 일 |
|---|---|
| [01 거래](01_trades.ipynb) | 거래 합치기, 빠진 것 · 이상한 거래 확인, 넘어야 할 기준선 (오피스텔 거래도 여기서 함께 본다) |
| [02 단지 · 거래마다 붙는 입력](02_deal_features.ipynb) | 직전 거래 · 공시가격 · 전월세 · 역 · 점포 · 일자리 · 학교 거리 · 학원 |
| [03 지역 입력](03_region.ipynb) | 금리 · 심리지수 · 인구 · 공급 · 규제 |
| [04 건물 입력](04_building.ipynb) | 건축물대장 · 재건축 단계 · 토지거래허가 |
| [05 학교 입력](05_school.ipynb) | 학교 이름 잇기 · 학교 통계 |

## 모델

| 노트북 | 물음 | 답 | 스크립트 (`experiments/`) |
|---|---|---|---|
| [06](06_one_vs_region.ipynb) | 수도권을 한 모델로 배울까 | 한 모델 (07에서 서울만 따로로 바뀜) | `one_vs_region.py` |
| [07](07_service_way.ipynb) | 서비스처럼 매달 다시 배우면 | 서울은 지금 모델, 경기 · 인천은 서울 거래까지 배운 모델 | `one_vs_seoul_monthly.py` |
| [08](08_tuning.ipynb) | 설정값을 바꾸면 | 지금 설정 그대로 | `tune_capital.py` |
| [09](09_interval.ipynb) | 80% 범위 | 가격대를 1.5 · 3 · 6 · 9 · 15억으로 나눔 | `range_rows.py` |
| [10](10_weak_points.ipynb) | 남은 약점 | 유독 갈리는 단지만 범위를 넓힘 | `range_rows.py` |
| [11](11_skip_odd.ipynb) | 이상하게 싼 직전 거래를 건너뛰면 | 그대로 두고 참고용으로 표시 | `skip_odd.py` |
| [12](12_area_inputs.ipynb) | 지하철 이용량 · 상권 매출 · 1인 세대를 넣으면 (서울 아파트 · 경기 · 인천 오피스텔도), 새 칸 4개를 넣으면 | 모두 도움이 안 됨 | `area_inputs.py` · `new_columns.py` |
| [13](13_confidence.ipynb) | 많이 틀릴 집을 미리 알 수 있나 (서울 · 오피스텔도) | 가를 수 있다. 화면 표시와 범위 맞추기는 기준에 조금 못 미쳐 2027년 3월 새 거래로 다시 판정 | `confidence.py` |
| [14](14_inputs_and_mix.ipynb) | 입력 201칸 가운데 방해되는 것이 있나, 여러 모델과 딥러닝을 합치면 | 방해되는 것 없음. 합치기 · 딥러닝은 기준 미달. 잎을 288개로 늘린 모델 하나는 2026년 거래로 다시 확인해 통과(0.063%p), 80% 범위도 확인하고 서비스 코드에 넣음. 처음 보는 2026-12월 거래(아직 덜 참)에서도 0.073%p 낮음 | `mix.py` · `mix_tabm.py` · `leaves_range.py` · `new_trades.py` |

## 오차를 더 줄일 수 있나 (2026-12-30, 진행 중)

숫자는 [v4-design](../../docs/v4-design.md)의 "약한 곳의 오차를 줄일 수 있나"와 "경기 · 인천 아파트 오차를 더 줄일 수 있나". 스크립트는 [experiments/weak_spots](experiments/weak_spots)에 있고 번호 순서대로 돌린다(1 · 3번이 만든 표를 나머지가 쓴다).

| 스크립트 | 물음 | 답 |
|---|---|---|
| `apt_1_rows` · `apt_3_dong_rows` | (다른 스크립트가 쓰는 표) | |
| `apt_2_floor` · `apt_5_by_price_gu` | 다른 실제 거래로 맞혀도 이만큼 틀리나 | 모델이 덜 틀린다 (싼 집 · 약한 시군구도) |
| `apt_4_history_fix` | 같은 동 · 비슷한 층의 지난 차이로 고치면 | 0.03%p까지. 틀릴 집을 미리 가르는 것은 된다 |
| `apt_6_compare_capital` · `apt_7_compare_seoul` | 국내 서비스 발표와 견주면 | 우리가 더 틀린다 |

## 그 밖
- `service_tables.py` — 노트북의 표를 서비스가 읽는 `data/capital/`로 옮긴다
- `supply_files.py` — 공급 · 미분양 파일 읽기
