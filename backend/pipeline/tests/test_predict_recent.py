"""최근 거래 보정 B를 판에 넣는 부분: 지금 판은 받은 거래 모두, 범위표는 그때 보였을 거래로 보정한 잔차."""

import json

import numpy as np
import pandas as pd
import pytest
from jegap_pipeline import monthly, predict
from jegap_pipeline.run import MODEL_DIR

CFG = json.loads((MODEL_DIR / "model_config.json").read_text(encoding="utf-8"))
DAY = pd.Timestamp("2026-12-18")


def _oof(rows):
    o = pd.DataFrame(rows, columns=["단지일련번호", "전용면적", "계약일자", "거래유형", "r"])
    o["계약일자"] = pd.to_datetime(o["계약일자"])
    return o.assign(월=o["계약일자"].dt.to_period("M"), p=11.0, y=11.0 + o["r"], 가격대="6억 미만", 단지="기존", 흐름="±3%")


def test_todays_edition_uses_every_received_broker_trade():
    q = pd.DataFrame({"단지일련번호": ["11110-1", "11680-1"], "전용면적": [84.9, 84.9], "층": [1, 1], "기준일": DAY})
    o = _oof(
        [
            ("11110-1", 84.9, "2026-12-17", "중개거래", 0.1),
            ("11680-1", 84.9, "2026-12-17", "직거래", -0.5),
            ("11680-1", 84.9, "2026-12-18", "중개거래", 0.1),
        ]
    )
    p, _ = predict.apply_recent(DAY, q, np.array([11.0, 11.0]), o, CFG)
    assert p[0] > 11.03  # 어제 계약이 오늘 자료에 있으면 쓴다
    assert p[1] == 11.0  # 직거래 · 판 날 계약은 쓰지 않는다


def test_range_table_is_built_from_corrected_residuals():
    # 8 ~ 10월 거래가 모두 예측보다 5% 높으면: 보정 뒤 잔차는 줄고, 창(m-4 ~ m-2월) 밖 달은 범위표에 들어가지 않는다
    days = pd.date_range("2026-05-01", "2026-12-10", freq="D")
    o = _oof([("11110-1", 84.9, d, "중개거래", 0.05) for d in days for _ in range(3)])
    q = pd.DataFrame({"단지일련번호": ["11110-1"], "전용면적": [84.9], "층": [1], "기준일": DAY})
    p, table = predict.apply_recent(DAY, q, np.array([11.0]), o, CFG)
    assert 11.04 < p[0] < 11.05
    assert set(table["월"].astype(str)) == {"2026-08", "2026-09", "2026-10"}
    assert (table["r"] < 0.02).all() and (table["r"] > 0).all()
    assert set(table["가격대"]) == {"6~9억"}  # exp(11.05)만원 = 6.3억 → 보정한 예측으로 다시 나눈다


def test_old_residual_file_without_area_is_rebuilt(tmp_path, monkeypatch):
    f = tmp_path / "oof_served.parquet"
    monkeypatch.setattr(monthly, "SERVED_OOF", f)
    assert monthly.load_served() is None
    pd.DataFrame({"월": ["2026-07"], "r": [0.1]}).to_parquet(f)
    assert monthly.load_served() is None  # 전용면적이 없던 때 만든 파일 → 다시 계산
    pd.DataFrame({"월": ["2026-07"], "r": [0.1], "전용면적": [84.9]}).to_parquet(f)
    assert len(monthly.load_served()) == 1


def test_recent_months_are_skipped_when_empty(monkeypatch):
    # 1일 판: 그달 거래가 아직 없다
    h = pd.DataFrame({"거래월일자": pd.to_datetime(["2026-11-01", "2026-10-01"])})
    monkeypatch.setattr(monthly, "model_for", lambda m, rows, cfg: str(m))
    monkeypatch.setattr(monthly, "served_oof", lambda m, src, b, cfg, cols: (str(m), b))
    assert monthly.recent_oof(pd.Period("2026-12", "M"), {"history": h}, None, {}, []) == [("2026-11", "2026-11")]


@pytest.mark.parametrize("col", ["전용면적", "단지일련번호", "계약일자", "y", "p"])
def test_v2_residuals_have_columns_for_recent(col):
    assert col in monthly.v2_oof().columns
