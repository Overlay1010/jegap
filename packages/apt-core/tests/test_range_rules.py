"""경기 · 인천 80% 범위의 두 규칙 (노트북 capital_apartment/10): 거래가 적은 칸은 넓은 칸으로, 유독 갈리는 단지는 넓게."""

import numpy as np
import pandas as pd
from apt_core.models import interval as iv

SEG, WIDE = ["단지", "가격대", "흐름"], ["단지", "흐름"]


def cell(kind, band, flow, r):
    return pd.DataFrame({"단지": kind, "가격대": band, "흐름": flow, "r": r})


def test_small_cells_borrow_the_wider_cell_then_everything():
    w = pd.concat(
        [
            cell("기존", "3~6억", "±3%", np.linspace(-0.1, 0.1, 100)),
            cell("신규", "3~6억", "±3%", np.linspace(-0.3, 0.3, 40)),
            cell("신규", "6~9억", "±3%", [0.0]),  # 한 건으로 만들면 폭이 0이다
            cell("신규", "3~6억", "값 없음", [0.5] * 3),
        ]
    )
    rows = pd.DataFrame(
        {"단지": ["기존", "신규", "신규", "신규"], "가격대": ["3~6억", "3~6억", "6~9억", "3~6억"], "흐름": ["±3%"] * 3 + ["값 없음"]}, index=[7, 8, 9, 3]
    )
    got = iv.attach_filled(rows, w, SEG, WIDE, alpha=0.08, min_rows=30)
    want = lambda x: x["r"].quantile([0.08, 0.92]).tolist()  # noqa: E731
    new = w[w["단지"].eq("신규") & w["흐름"].eq("±3%")]
    assert got.index.tolist() == [7, 8, 9, 3]
    np.testing.assert_allclose(got, [want(w[:100]), want(w[100:140]), want(new), want(w)])


def test_only_scattered_complexes_get_a_wider_range():
    past = pd.DataFrame({"단지일련번호": ["가"] * 100 + ["나"] * 20 + ["다"] * 19, "r": [0.04, -0.04] * 50 + [0.12, -0.12] * 10 + [0.12] * 19})
    mean = past["r"].abs().mean()
    got = iv.spread(pd.Series(["가", "나", "다", "처음"], index=[5, 6, 7, 8]), past, min_rows=20, ratio=1.5, pull=20)
    want = (20 * 0.12 + 20 * mean) / 40 / mean  # 전체 평균 쪽으로 20건만큼 당긴다
    np.testing.assert_allclose(got, [1, want, 1, 1])  # 다: 20건이 안 된다
    assert got.index.tolist() == [5, 6, 7, 8] and want > 1
