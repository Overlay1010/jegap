"""적정가 대비 등급 (11 8장, model_config "grade"): 범위 안 = 적정, 밖이면 벗어난 양이 그 방향 반폭 이하 → 다소, 넘으면 고 · 저평가.
신규 단지는 등급 없이 참고용. r = log(가격 / 적정가) — 거래 평가에는 실거래, 호가 판정(S3)에는 호가를 넣는다."""

from __future__ import annotations

import numpy as np

NO_GRADE = "등급 없음(참고용)"


def grade(r, lo, hi, kind) -> np.ndarray:
    r, lo, hi, kind = (np.asarray(x) for x in (r, lo, hi, kind))
    if (bad := (kind != "신규") & np.isnan(r.astype(float))).any():  # 11 함수는 r 결측을 '저평가'로 돌려준다 → 조용히 틀리지 않게 실패
        raise ValueError(f"등급 계산에 가격 비율(r) 결측 {int(bad.sum())}건")
    return np.select(
        [kind == "신규", (lo <= r) & (r <= hi), (r > hi) & (r - hi <= hi), r > hi, lo - r <= -lo],
        [NO_GRADE, "적정", "다소 고평가", "고평가", "다소 저평가"],
        "저평가",
    )


# 참고용 사유 (설계 3-5 · 6-4 문구 그대로). fair_price.판정가능 · 참고용사유를 파이프라인이 이 함수로 채운다 → 화면 · 판정 API · AI가 같은 규칙
REASON_NEW = "거래 이력이 적은 새 단지라 비교하지 않아요"
REASON_STALE = "이 평형은 최근 1년 거래가 없어 예상 거래가가 덜 정확해요"
REASON_CHEAP = "직전 거래가 시세보다 많이 싸서 예상 거래가가 덜 정확해요"  # 이런 집의 80% 범위 포함률 34.4% (노트북 capital_apartment/11)
STALE_DAYS = 365  # 같은 면적 직전 거래 1년 넘음 · 없음 → 채택 범위 규칙에서도 Test 포함률 67.4% (설계 6-6 ①)


def reference_reason(kind, last_trade_days, cheap_last=False) -> np.ndarray:
    """판정할 수 있으면 "" , 참고용이면 사유. last_trade_days = 직전거래_경과일 (없으면 결측), cheap_last = last_trade.cheap_last."""
    kind, days = np.asarray(kind), np.asarray(last_trade_days, float)
    return np.select([kind == "신규", ~(days <= STALE_DAYS), np.broadcast_to(cheap_last, kind.shape)], [REASON_NEW, REASON_STALE, REASON_CHEAP], "")
