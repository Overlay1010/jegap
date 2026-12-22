"""일괄 예측 격자 (설계 3-1): 5년간 거래된 (단지, 전용면적) × 1 ~ 최고층."""

import pandas as pd
from jegap_pipeline.predict import grid


def test_grid_floors_and_fallbacks():
    h = pd.DataFrame({"단지일련번호": ["A", "A", "A", "B", "C"], "전용면적": [59.9, 84.9, 84.9, 33.0, 40.0], "층": [3, 7, 12, 5, -1]})
    attrs = pd.DataFrame({"단지일련번호": ["A"], "최고층": [15.0]})
    g = grid(h, attrs)
    # A: 건축물대장 최고층 15 → 면적마다 1 ~ 15층. B: 최고층 없음 → 거래된 최고층 5. C: 지하 거래만 → 0행
    assert g.groupby(["단지일련번호", "전용면적"])["층"].agg(["min", "max", "size"]).to_dict("index") == {
        ("A", 59.9): {"min": 1, "max": 15, "size": 15},
        ("A", 84.9): {"min": 1, "max": 15, "size": 15},
        ("B", 33.0): {"min": 1, "max": 5, "size": 5},
    }
