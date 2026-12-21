"""새 판을 공개하기 전 검사 (설계 2-6). 걸리면 공개하지 않고 전 판을 그대로 둔다. 원인을 확인한 뒤에는 monthly --force로 넘어간다."""

from __future__ import annotations

import numpy as np
import pandas as pd
import psycopg

BUNDLE_LOSS = (3, 0.05)  # (구, 월) 묶음에서 거래가 이보다(건 · 비율 모두) 줄면 덜 받은 것. 1건씩 주는 정정은 흔하다 (3개월 사이 1,500묶음 중 12개)
PRICE_MOVE = 0.05  # 전 판 대비 적정가 변화의 가운데 값
MIN_ROWS = 0.98  # 전 판 대비 행 수


class Stop(RuntimeError):
    """사람이 봐야 하는 값 — 공개하지 않는다."""


def bundles(complex_id: pd.Series, contract_date: pd.Series) -> pd.Series:
    """거래 수 (구 코드 · 계약월)."""
    return pd.Series(1, index=complex_id.astype(str).str[:5] + " " + pd.to_datetime(contract_date).dt.strftime("%Y-%m")).groupby(level=0).sum()


def trades(old: pd.Series, new: pd.Series) -> None:
    lost = old - new.reindex(old.index).fillna(0)
    bad = lost[(lost > BUNDLE_LOSS[0]) & (lost > old * BUNDLE_LOSS[1])]
    if len(bad):
        raise Stop(f"거래가 줄어든 (구, 월) {len(bad)}개 — 덜 받았을 수 있음: " + ", ".join(f"{k} {old[k]}→{old[k] - n:.0f}" for k, n in bad.head(5).items()))


def prices(old: pd.DataFrame, new: pd.DataFrame) -> None:
    if len(new) < len(old) * MIN_ROWS:
        raise Stop(f"예상 가격 행이 줄어듦: {len(old):,}행 → {len(new):,}행")
    key = ["complex_id", "area_m2", "floor"]
    m = old[key + ["fair_price"]].merge(new[key + ["fair_price"]], on=key, suffixes=("_old", "_new"))
    move = float(np.median(m["fair_price_new"] / m["fair_price_old"] - 1))
    if not abs(move) <= PRICE_MOVE:  # 겹치는 행이 없으면 NaN → 멈춘다
        raise Stop(f"전 판 대비 예상 가격 변화 가운데 값 {move:+.1%} (기준 ±{PRICE_MOVE:.0%}, 겹치는 {len(m):,}행)")


def check(conn: psycopg.Connection, new_trades: pd.DataFrame, fair: pd.DataFrame, kind: str = "apartment") -> None:
    """지금 서비스 중인 같은 유형의 판과 맞댄다. 아직 판이 없으면(첫 설치) 넘어간다."""
    if conn.execute("SELECT to_regclass('serving.serving_current')").fetchone()[0] is None:
        return
    read = lambda q: pd.DataFrame(conn.execute(q, (kind,)).fetchall(), columns=["complex_id", "a", "b", "c"])  # noqa: E731
    old = read("""SELECT complex_id, area_m2::float8, floor, fair_price FROM serving.fair_price JOIN serving.serving_current c USING (version, base_date)
                  WHERE c.kind = %s""")
    if old.empty:
        return
    prices(old.set_axis(["complex_id", "area_m2", "floor", "fair_price"], axis=1), fair.astype({"area_m2": float}))
    t = read("SELECT complex_id, contract_date, 0, 0 FROM serving.trade WHERE kind = %s")
    trades(bundles(t["complex_id"], t["a"]), bundles(new_trades["complex_id"], new_trades["contract_date"]))
