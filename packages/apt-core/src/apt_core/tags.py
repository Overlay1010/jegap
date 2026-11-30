"""단지 규칙 태그 13종 (21 3장, 설계 1-4 T9). 기준 · 근거는 models/clustering/v2/tag_rules.json.

- 입력 단지 표 = v2_complex 형식(시점이 있는 값은 `_학습기준` · `_최신` 열). view()가 한 시점 열을 접미사 없는 이름으로 꺼내고,
  05b 결측(건축물대장 · 공시 미매칭)은 같은 단지 거래 기록(가격 제외 물리 속성)으로 채운다 (21 셀 3)
"""

from __future__ import annotations

import numpy as np
import pandas as pd

MAIN_MIN_HOUSEHOLDS = 150   # 공동주택관리법 제2조제1항제2호 (의무관리 대상 최소 규모)
FALLBACK = {"전용_중위": "전용면적", "소형60이하_비중": "거래_소형비중", "대형85초과_비중": "거래_대형비중",
            "평균층": "층_최대", "최고층": "층_최대"}
TAG_COLS = ["규모", "연식", "재건축", "평형", "교통", "교육_초등", "교육_학원가"]
REBUILD_STAGE_NAMES = {1: "구역지정", 2: "추진위원회", 3: "조합설립", 4: "사업시행인가", 5: "관리처분인가", 6: "이주", 7: "착공"}


def trade_profile(trades: pd.DataFrame) -> pd.DataFrame:
    """단지별 거래 기록 요약 (결측 보정용): 전용면적 중위 · 최고층 · 60㎡ 이하 / 85㎡ 초과 비중."""
    g = trades.groupby("단지일련번호")
    out = g.agg(전용면적=("전용면적", "median"), 층_최대=("층", "max"))
    out["거래_소형비중"] = g["전용면적"].apply(lambda x: (x <= 60).mean())
    out["거래_대형비중"] = g["전용면적"].apply(lambda x: (x > 85).mean())
    return out


def complex_table(cx: pd.DataFrame, trades: pd.DataFrame, train_end: pd.Timestamp) -> pd.DataFrame:
    """v2_complex + 거래 요약(학습 구간 거래 우선, 없으면 그 뒤 거래) → 결측 보정 · 기준연식 · 주요단지 · 학습단지."""
    t = trades.assign(거래월일자=pd.to_datetime(trades["거래월일자"]))
    early, late = trade_profile(t[t["거래월일자"] < train_end]), trade_profile(t[t["거래월일자"] >= train_end])
    profile = pd.concat([early, late[~late.index.isin(early.index)]])
    out = cx.join(profile, on="단지일련번호", validate="one_to_one")
    if out["전용면적"].isna().any():
        raise ValueError(f"거래 기록이 없는 단지 {int(out['전용면적'].isna().sum())}곳 — 결측 보정 불가")
    out["학습단지"] = out["첫거래월"] < train_end
    out["기준연식"] = (2025 - out["건축년도"]).clip(lower=0)   # 21 정의 그대로 (분석용 군집 · 유사도 Feature, 시점과 무관하게 2025)
    out["주택특성_보정"] = out[list(FALLBACK) + ["세대수"]].isna().any(axis=1)
    for col, src in FALLBACK.items():
        out[col] = out[col].fillna(out[src])
    out["주요단지"] = out["세대수"] >= MAIN_MIN_HOUSEHOLDS
    return out


def view(table: pd.DataFrame, snapshot: str) -> pd.DataFrame:
    """한 시점(학습기준 · 최신) 열을 접미사 없는 이름(= v2_trade 열 이름)으로 꺼낸다."""
    out = table.copy()
    for col in [c for c in table.columns if c.endswith(f"_{snapshot}")]:
        out[col.removesuffix(f"_{snapshot}")] = table[col]
    return out.set_index("단지일련번호")


def rebuild_age_required(built_year, floors) -> int:
    """서울 정비조례 별표1: 철근콘크리트 등 공동주택 노후 · 불량건축물 기준 연수."""
    if built_year <= 1981:
        return 20
    if floors >= 5:
        return {1982: 22, 1983: 24, 1984: 26, 1985: 28}.get(int(built_year), 30)
    return {1982: 21, 1983: 22, 1984: 23, 1985: 24, 1986: 25, 1987: 26, 1988: 27, 1989: 28, 1990: 29}.get(int(built_year), 30)


def rule_tags(v: pd.DataFrame, year: int) -> pd.DataFrame:
    age = year - v["건축년도"]
    need = [rebuild_age_required(b, f) for b, f in zip(v["건축년도"], v["최고층"].fillna(5))]
    hh = v["세대수"]
    t = pd.DataFrame(index=v.index)
    t["규모"] = np.select([hh < 150, hh >= 1000], ["소규모 단지", "대단지"], default="")
    t.loc[hh.isna(), "규모"] = ""
    t["연식"] = np.select([age <= 5, age <= 10, age >= np.array(need)], ["신축", "준신축", "재건축 연한 도달"], default="")
    t["재건축"] = np.where(v["재건축_단계"] >= 1, "재건축 추진 중", "")
    t["평형"] = np.select([v["전용_중위"] <= 60, v["전용_중위"] <= 85], ["소형 위주", "중형 위주"], default="대형 위주")
    t["교통"] = np.select([v["역출입구거리_m"] <= 250, v["역출입구거리_m"] <= 500], ["역 출입구 250m 이내", "역 출입구 500m 이내"], default="")
    t["교육_초등"] = np.where(v["최근접초_거리_m"] <= 300, "초등학교 가까움", "")
    t["교육_학원가"] = np.where(v["최근접학원가_거리_m"] <= 1000, "학원가 인접", "")
    t["재건축_단계명"] = v["재건축_단계"].map(REBUILD_STAGE_NAMES).fillna("")
    t["태그"] = t[TAG_COLS].apply(lambda r: " · ".join(x for x in r if x), axis=1)
    return t


def complex_tags(table: pd.DataFrame, snapshot_year: dict[str, int]) -> pd.DataFrame:
    """complex_tags.parquet 형식: 단지 정보 + 시점마다 태그 열 (`{열}_{시점}`)."""
    parts = {snap: rule_tags(view(table, snap), year) for snap, year in snapshot_year.items()}
    out = pd.concat(parts, axis=1)
    out.columns = [f"{col}_{snap}" for snap, col in out.columns]
    return table.set_index("단지일련번호")[["단지명", "시군구명", "법정동", "학습단지", "주요단지", "주택특성_보정"]].join(out).reset_index()
