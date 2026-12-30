"""서빙 표 쓰기 (설계 3-2). 한 트랜잭션으로 쓰고 마지막에 serving_current의 그 유형 줄만 바꾼다 (2-5: 실패하면 전 판이 그대로 서빙된다)."""

from __future__ import annotations

import hashlib
import os
from pathlib import Path

import numpy as np
import pandas as pd
import psycopg
from apt_core import capital as core
from apt_core import region_flow as rf
from apt_core.models import interval as iv
from psycopg import sql

from jegap_pipeline import areas
from jegap_pipeline.collect import ROOT

SCHEMA = Path(__file__).with_name("schema.sql")
# 2-4: 나중에 바뀌는 열은 행 키 해시에서 뺀다
KEEP = 4  # 보관하는 판 수 (지금 판 포함) — 되돌릴 수 있게. 판 하나가 약 37만 행이라 매주 쌓아 두지 않는다
OWN_AREAS = {"apartment": ["seoul"], "capital": ["gyeonggi", "incheon"]}  # 4주 집값 · 학교를 쓰는 판. 다른 지역 행은 건드리지 않는다
EXTENDED = {"2026-12-18": "https://www.intn.co.kr/news/articleView.html?idxno=3001106"}  # 연장 발표 기사 (정책 표 P215와 같은 출처)
MUTABLE = ["해제여부", "해제사유발생일", "등기일자"]


def apply_schema(conn: psycopg.Connection) -> None:
    conn.execute(SCHEMA.read_text(encoding="utf-8"))
    # API 계정 비밀번호는 저장소에 두지 않고 환경 변수에서 (5-3). 없으면 로그인할 수 없는 계정으로 남는다
    if pw := os.environ.get("JEGAP_API_DB_PASSWORD"):
        conn.execute(sql.SQL("ALTER ROLE jegap_api PASSWORD {}").format(sql.Literal(pw)))
    if pw := os.environ.get("JEGAP_AI_DB_PASSWORD"):  # ai-service 계정 (ai-design 7장)
        conn.execute(sql.SQL("ALTER ROLE jegap_ai PASSWORD {}").format(sql.Literal(pw)))


def _nan_none(v):
    return None if v is None or (isinstance(v, float) and np.isnan(v)) or v is pd.NA or v is pd.NaT else v


def copy(conn: psycopg.Connection, table: str, df: pd.DataFrame) -> int:
    """table: 'serving.x' 또는 임시 표 이름."""
    cols = ", ".join(df.columns)
    with conn.cursor() as cur, cur.copy(f"COPY {table} ({cols}) FROM STDIN") as cp:
        for row in df.astype(object).itertuples(index=False, name=None):
            cp.write_row([_nan_none(v) for v in row])
    return len(df)


def _date(s: pd.Series) -> pd.Series:
    """원본의 'nan' 문자열 · YY.MM.DD 표기 → date (없으면 None)."""
    s = s.astype(str).str.strip().replace({"nan": None, "": None, "None": None})
    return pd.to_datetime(s, format="mixed", yearfirst=True, errors="raise").dt.date.astype(object).where(s.notna(), None)


def trade_rows(raw: pd.DataFrame, first_seen) -> pd.DataFrame:
    """원본 실거래 → trade 표. 행 키 = 해시(바뀌지 않는 열) + 같은 해시 안 순번 (2-4)."""
    stable = raw.drop(columns=MUTABLE).astype(str)
    h = stable.apply(lambda r: hashlib.sha1("\x1f".join(r).encode("utf-8")).hexdigest()[:20], axis=1)
    key = h + "-" + h.groupby(h).cumcount().astype(str)
    tt = raw["거래유형"].astype(str).str.strip()
    return pd.DataFrame(
        {
            "trade_key": key,
            "complex_id": raw["단지일련번호"].astype(str),
            "area_m2": raw["전용면적"].astype(float),
            "floor": pd.to_numeric(raw["층"]).astype(int),
            "building": raw["아파트동명"].astype(str).str.strip().replace({"nan": None, "": None}),
            "contract_date": pd.to_datetime(dict(year=raw["계약년도"], month=raw["계약월"], day=raw["계약일"])).dt.date,
            "price": pd.to_numeric(raw["거래금액"].astype(str).str.replace(",", "")).astype(int),
            "trade_type": tt.where(~tt.isin(["nan", "", "-"]), None),
            "cancelled": raw["해제여부"].astype(str).str.strip().eq("O"),
            "cancel_date": _date(raw["해제사유발생일"]),
            "registered_date": _date(raw["등기일자"]),
            "first_seen": first_seen,
        }
    )


def flow_rows(sale: pd.DataFrame, jeonse: pd.DataFrame, supply_demand: pd.DataFrame, **kw) -> pd.DataFrame:
    t = rf.compute(sale, jeonse, supply_demand, **kw)
    return pd.DataFrame(
        {
            "week": t["주"].dt.date,
            "gu": t["자치구"],
            "region": t["권역"],
            "published": t["공표일"].dt.date,
            "sale_4w_pct": t["매매_4주_%"],
            "sale_13w_pct": t["매매_13주_%"],
            "jeonse_4w_pct": t["전세_4주_%"],
            "rank_4w": t["4주순위"],
            "top_rising": t["최근많이오른구"],
            "sale_supply_demand": t["매매수급"],
            "jeonse_supply_demand": t["전세수급"],
        }
    )


def event_rows(events: pd.DataFrame) -> pd.DataFrame:
    d = lambda c: pd.to_datetime(events[c], errors="raise").dt.date.astype(object).where(events[c].notna(), None)  # noqa: E731
    return pd.DataFrame(
        {
            "event_id": events["event_id"],
            "announce_date": d("announce_date"),
            "effective_date": d("effective_date"),
            "end_date": d("end_date"),
            "category": events["policy_category"],
            "name": events["policy_name"],
            "direction": events["direction"],
            "target_scope": events["target_scope"],
            "target_gu": events["target_gu"],
            "target_dong": events["target_dong"],
            "source_org": events["source_org"],
            "source_url": events["source_url"],
            "verified": events["verified"].astype(int).eq(1),
        }
    )


def zone_event_rows(root: Path = ROOT) -> pd.DataFrame:
    """경기 · 인천 지정 표(data/capital/permit_zones.csv) → 정책 목록 줄 (지정 · 해제 · 연장). event_rows와 같은 칸."""
    dates = ["announce_date", "start_date", "end_announce_date", "end_date"]
    z = pd.read_csv(root / "data/capital/permit_zones.csv", parse_dates=dates)
    gus = sorted({n.split(" ", 1)[1] for n in pd.read_parquet(root / "data/capital/gu.parquet").query("있음")["이름"]})
    every = core.permit_table(z, gus)
    zones = every[every["end_date"].isna() | every["end_date"].ge(core.TRADES_FROM)]
    n = core.zone_changes(every, zones).assign(end_date=pd.NaT, verified=1)
    n["policy_category"] = n["policy_category"].replace({"토허구역_구전역": "토지거래허가구역", "분양가상한제_일부동": "분양가상한제"})
    n["policy_name"] = n["policy_category"] + n["direction"].map({"강화": " 지정", "완화": " 해제"})
    first = lambda s: s.dropna().str.split(" | ", regex=False).str[0].iloc[0]  # noqa: E731
    start, end = (z.groupby(["designation", d])[u].agg(lambda s: first(s) if s.notna().any() else None).to_dict()
                  for d, u in [("announce_date", "source_url_start"), ("end_announce_date", "source_url_end")])  # fmt: skip
    n["source_url"] = [(start if d == "강화" else end).get((c, a)) for c, a, d in zip(n["policy_category"], n["announce_date"], n["direction"], strict=True)]
    # 연장은 지정 기간이 그대로 이어져 표에서는 비고에만 있다
    m = z["note"].astype(str).str.extract(r"(\d{4}-\d\d-\d\d) 발표로 (\d{4}-\d\d-\d\d)~(\d{4}-\d\d-\d\d) 연장").dropna()
    for (day, a, b), q in z.loc[m.index].groupby([m[0], m[1], m[2]]):
        target = ";".join(sorted(core.permit_table(q, gus)["자치구"]))
        row = {"announce_date": day, "effective_date": a, "end_date": b, "policy_category": "토지거래허가구역", "direction": "중립(연장)", "target_gu": target}
        n.loc[len(n)] = row | {"policy_name": "토지거래허가구역 연장", "source_url": EXTENDED[day], "verified": 0}
    n = n.sort_values("announce_date", kind="stable", key=pd.to_datetime).reset_index(drop=True)
    return event_rows(n.assign(event_id=[f"G{i:03d}" for i in range(len(n))], target_scope="특정구", target_dong=None, source_org="국토교통부"))


def retire_judgments(conn: psycopg.Connection, today, edges_eok: list[float], keep_months: int = 12) -> int:
    """12개월(6-6 ④)이 지난 달의 판정 원본 → judgment_monthly 건수로 모으고 원본은 지운다. 같은 탭 · 단지 · 면적 · 층 · 호가는 한 건 (돌려주는 값 = 그 건수)."""
    cutoff = (pd.Timestamp(today).to_period("M") - keep_months).start_time.date()
    where = "e.hour < %s::timestamp AT TIME ZONE 'Asia/Seoul'"
    with conn.transaction():
        old = pd.DataFrame(
            conn.execute(
                f"""SELECT DISTINCT ON (month, e.session_id, e.complex_id, e.area_m2, e.floor, e.asking_price)
                           date_trunc('month', e.hour AT TIME ZONE 'Asia/Seoul')::date AS month, coalesce(c.gu, '') AS gu,
                           e.asking_price, e.fair_price, e.judgment
                    FROM serving.judgment_events e LEFT JOIN serving.complex c USING (complex_id)
                    WHERE {where} ORDER BY month, e.session_id, e.complex_id, e.area_m2, e.floor, e.asking_price, e.hour""",
                (cutoff,),
            ).fetchall(),
            columns=["month", "gu", "asking", "fair", "judgment"],
        )
        if old.empty:
            return 0
        r = old["asking"] / old["fair"]
        old["ratio"] = np.where(r < 0.5, 0.49, np.where(r > 2, 2.01, r.round(2)))
        old["price_band"] = iv.price_band(np.log(old["fair"].astype(float)), edges_eok)  # 만원 → exp(log)/1e4 = 억
        agg = old.groupby(["month", "gu", "price_band", "judgment", "ratio"]).size().reset_index(name="n")
        with conn.cursor() as cur:
            cur.executemany(
                """INSERT INTO serving.judgment_monthly (month, gu, price_band, judgment, ratio, n) VALUES (%s, %s, %s, %s, %s, %s)
                   ON CONFLICT (month, gu, price_band, judgment, ratio) DO UPDATE SET n = serving.judgment_monthly.n + EXCLUDED.n""",
                [(m, g, b, j, float(x), int(n)) for m, g, b, j, x, n in agg.itertuples(index=False)],
            )
        conn.execute(f"DELETE FROM serving.judgment_events e WHERE {where}", (cutoff,))
    return len(old)


def publish(
    conn: psycopg.Connection,
    version: dict,
    base_date,
    complexes: pd.DataFrame,
    similar: pd.DataFrame,
    fair: pd.DataFrame,
    trades: pd.DataFrame,
    flow: pd.DataFrame | None,
    events: pd.DataFrame | None,
    schools: pd.DataFrame | None,
    supply: pd.DataFrame,
    kind: str = "apartment",
) -> dict:
    """한 판을 쓴다. 같은 (version, 기준일)을 다시 쓰면 덮어쓴다 (멱등). 단지 · 거래 · 흐름 · 정책 · 학교는 통째 교체 (거래의 처음 본 날짜는 남긴다).
    평형 표(area_version)는 이 판의 fair · trades로 여기서 계산한다 (규칙 한 곳 — areas.area_rows).
    supply = 단지 × 평형의 공급면적 (complex_id · pyeong · supply_m2, 아는 곳만).
    kind = 유형. 다른 유형의 단지 · 거래 · 판은 건드리지 않는다. 흐름 · 학교는 자기 지역(OWN_AREAS) 행만 바꾸고,
    정책은 통째로 바꾼다(쓰는 곳이 서울 아파트 판 하나). None이면 그대로 둔다."""
    counts = {}
    apply_schema(conn)
    conn.commit()  # 칸 추가는 표를 잠근다 — 판을 쓰는 수십 초 동안 화면 조회가 기다리지 않게 먼저 끝낸다
    with conn.transaction():
        conn.execute(
            """INSERT INTO serving.model_version (version, confirmed_month, train_rows, model_file, note, kind)
                        VALUES (%(version)s, %(confirmed_month)s, %(train_rows)s, %(model_file)s, %(note)s, %(kind)s)
                        ON CONFLICT (version) DO UPDATE SET confirmed_month = EXCLUDED.confirmed_month, train_rows = EXCLUDED.train_rows,
                        model_file = EXCLUDED.model_file, note = EXCLUDED.note, published_at = now()""",
            {**version, "kind": kind},
        )
        conn.execute("DELETE FROM serving.area_version WHERE version = %s AND base_date = %s", (version["version"], base_date))
        conn.execute("DELETE FROM serving.fair_price WHERE version = %s AND base_date = %s", (version["version"], base_date))
        # 단지 표는 지우지 않고 갱신한다 — 보관 중인 다른 판의 fair_price가 가리키는 단지를 외래 키가 지킨다
        conn.execute("DELETE FROM serving.similar_complex WHERE complex_id IN (SELECT complex_id FROM serving.complex WHERE kind = %s)", (kind,))
        conn.execute("CREATE TEMP TABLE new_complex (LIKE serving.complex) ON COMMIT DROP")
        complexes = complexes.assign(kind=kind)
        counts["complex"] = copy(conn, "new_complex", complexes)
        cols = ", ".join(complexes.columns)  # 열 이름으로 옮긴다 (ALTER로 더한 열은 표 끝에 붙어 순서가 DataFrame과 다를 수 있다)
        conn.execute(f"""INSERT INTO serving.complex ({cols}) SELECT {cols} FROM new_complex
                        ON CONFLICT (complex_id) DO UPDATE SET (name, gu, dong, address_jibun, address_road, lat, lon, households, top_floor,
                        built_year, tags, rebuild_stage, main_complex, station_exit_m, elementary_school, elementary_m,
                        assigned_school, assigned_school_m, school_zone_date, dong_code, parking_per_household, index_region) =
                        (EXCLUDED.name, EXCLUDED.gu, EXCLUDED.dong, EXCLUDED.address_jibun, EXCLUDED.address_road, EXCLUDED.lat, EXCLUDED.lon,
                        EXCLUDED.households, EXCLUDED.top_floor, EXCLUDED.built_year, EXCLUDED.tags, EXCLUDED.rebuild_stage,
                        EXCLUDED.main_complex, EXCLUDED.station_exit_m, EXCLUDED.elementary_school, EXCLUDED.elementary_m,
                        EXCLUDED.assigned_school, EXCLUDED.assigned_school_m, EXCLUDED.school_zone_date, EXCLUDED.dong_code,
                        EXCLUDED.parking_per_household, EXCLUDED.index_region)""")
        counts["similar_complex"] = copy(conn, "serving.similar_complex", similar)
        counts["fair_price"] = copy(conn, "serving.fair_price", fair.assign(version=version["version"]))
        av = areas.area_rows(fair, trades, base_date).assign(version=version["version"], base_date=base_date)
        av = av.merge(supply, on=["complex_id", "pyeong"], how="left", validate="one_to_one")
        counts["area_version"] = copy(conn, "serving.area_version", av)
        conn.execute("CREATE TEMP TABLE seen ON COMMIT DROP AS SELECT trade_key, first_seen FROM serving.trade")
        conn.execute("DELETE FROM serving.trade WHERE kind = %s", (kind,))
        counts["trade"] = copy(conn, "serving.trade", trades.assign(kind=kind))
        for table, df in [("region_flow_weekly", flow), ("policy_event", events), ("school", schools)]:
            if df is not None:
                own = "" if table == "policy_event" else " WHERE area = ANY(%(areas)s)"
                conn.execute(f"DELETE FROM serving.{table}{own}", {"areas": OWN_AREAS.get(kind)})
                counts[table] = copy(conn, f"serving.{table}", df)
        conn.execute("UPDATE serving.trade t SET first_seen = s.first_seen FROM seen s WHERE s.trade_key = t.trade_key AND s.first_seen < t.first_seen")
        conn.execute(
            """INSERT INTO serving.serving_current (kind, version, base_date) VALUES (%s, %s, %s)
                        ON CONFLICT (kind) DO UPDATE SET version = EXCLUDED.version, base_date = EXCLUDED.base_date""",
            (kind, version["version"], base_date),
        )
        for table in ("area_version", "fair_price"):
            conn.execute(
                f"""WITH v AS (SELECT version FROM serving.model_version WHERE kind = %(kind)s)
                    DELETE FROM serving.{table} WHERE version IN (SELECT version FROM v) AND base_date < (SELECT min(base_date) FROM
                    (SELECT DISTINCT base_date FROM serving.area_version WHERE version IN (SELECT version FROM v) AND base_date <= %(day)s
                     ORDER BY 1 DESC LIMIT {KEEP}) k)""",
                {"kind": kind, "day": base_date},
            )
    return counts
