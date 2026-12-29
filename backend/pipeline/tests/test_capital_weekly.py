"""경기 · 인천 매주 수집: 이어 받기, 최근 달만 다시 받기, 새 단지 채우기, 공급 표 잇기. 네트워크 없이."""

import json

import numpy as np
import pandas as pd
import pytest
from jegap_pipeline import refresh
from jegap_pipeline.collect import capital, capital_weekly
from jegap_pipeline.collect.__main__ import seed

END = pd.Period("2026-12", "M")
GU = pd.DataFrame(
    [
        ("4111000000", "경기도 수원시", True),  # 구가 있는 시: 거래는 구 코드로만 나온다
        ("4111100000", "경기도 수원시 장안구", True),
        ("2826000000", "인천광역시 서구", False),  # 없어진 구
        ("2827500000", "인천광역시 서해구", True),
    ],
    columns=["법정동코드", "이름", "있음"],
)


def deal(seq="41111-1", gu="41111", day=("2026", "12", "3"), **more):
    base = {"aptSeq": seq, "aptNm": "가나", "sggCd": gu, "umdCd": "12900", "umdNm": "정자동", "bonbun": "0010", "bubun": "0002", "jibun": "10-2"}
    base |= {"dealYear": day[0], "dealMonth": day[1], "dealDay": day[2], "excluUseAr": "84.9", "dealAmount": "50,000", "cdealType": None}
    return base | {"roadNm": "정자로", "roadNmBonbun": "00007", "roadNmBubun": "0"} | more


@pytest.fixture
def snap(tmp_path, monkeypatch):
    monkeypatch.setattr(capital, "key", lambda name: "비밀")
    tables = tmp_path / "data" / "capital"
    tables.mkdir(parents=True)
    GU.to_parquet(tables / "gu.parquet")
    pd.DataFrame({"단지일련번호": ["41111-1"], "lot": ["4111112900" + "0001" + "0000"]}).to_parquet(tables / "complex.parquet")
    return tmp_path


def test_asks_only_current_districts_that_have_deals(snap):
    assert capital_weekly.districts(snap) == ["28275", "41111"]


def test_interrupted_run_continues_and_daily_limit_says_so(snap, monkeypatch):
    asked, limit = [], 5

    def pages(api, params, size, xml=False):
        if len(asked) >= limit:
            raise capital.DailyLimit
        asked.append((params["LAWD_CD"], params["DEAL_YMD"]))
        return [deal(gu=params["LAWD_CD"])]

    monkeypatch.setattr(capital, "pages", pages)
    with pytest.raises(RuntimeError, match="하루 한도"):
        capital_weekly.deals(snap, "apt_trade", END)
    limit = 10_000
    capital_weekly.deals(snap, "apt_trade", END)
    months = len(pd.period_range("2020-01", "2026-12", freq="M"))
    assert len(asked) == len(set(asked)) == 2 * months  # 받은 것을 다시 묻지 않고 이달까지 다 받았다
    assert len(pd.read_parquet(snap / capital_weekly.RAW / "merged" / "apt_trade.parquet")) == 2 * months


def test_failed_months_stop_the_step_but_keep_the_rest(snap, monkeypatch):
    def pages(api, params, size, xml=False):
        if params["DEAL_YMD"] == "202405":
            raise RuntimeError("서버 오류")
        return [deal(gu=params["LAWD_CD"])]

    monkeypatch.setattr(capital, "pages", pages)
    with pytest.raises(RuntimeError, match="2건"):
        capital_weekly.deals(snap, "apt_trade", END)
    assert not (snap / capital_weekly.RAW / "merged" / "apt_trade.parquet").exists()
    assert (snap / capital_weekly.RAW / "apt_trade" / "41111_202612.parquet").exists()


def test_district_that_lost_all_its_deals_stops(snap, monkeypatch):
    """행정구역이 바뀌면 옛 코드는 오류 없이 0건을 준다. 그 구가 통째로 사라진 채 지나가면 안 된다. 옹진군처럼 원래 아파트 거래가 없는 곳은 괜찮다."""
    monkeypatch.setattr(capital, "pages", lambda api, params, size, xml=False: [deal(gu="41111")] if params["LAWD_CD"] == "41111" else [])
    capital_weekly.deals(snap, "apt_trade", END)
    pd.DataFrame({"단지일련번호": ["28275-1"], "lot": ["2827510100" + "0001" + "0000"]}).to_parquet(snap / "data" / "capital" / "complex.parquet")
    with pytest.raises(ValueError, match="28275"):
        capital_weekly.deals(snap, "apt_trade", END)


def test_weekly_run_asks_only_recent_months_again(tmp_path):
    first = tmp_path / "2026-12-18"
    folder = first / capital_weekly.RAW / "apt_trade"
    folder.mkdir(parents=True)
    for ym in ("202511", "202512", "202612"):
        (folder / f"41111_{ym}.parquet").write_text("x")
    (first / capital_weekly.RAW / "apt_rent").mkdir()
    (first / capital_weekly.RAW / "apt_rent" / "41111_202612.parquet").write_text("x")
    steps = ["trade", "capital_trade", "capital_rent", "capital_complex", "capital_rone", "capital_kosis"]
    (first / "manifest.json").write_text(json.dumps({"day": first.name, "steps": {s: {} for s in steps}}))
    refresh.carry(tmp_path, pd.Timestamp("2026-12-25"))
    now = tmp_path / "2026-12-25"
    assert [p.name for p in (now / capital_weekly.RAW / "apt_trade").iterdir()] == ["41111_202511.parquet"]  # 최근 13개월만 지운다
    assert (now / capital_weekly.RAW / "apt_rent" / "41111_202612.parquet").exists()  # 전월세는 한 달에 한 번
    assert set(json.loads((now / "manifest.json").read_text())["steps"]) == {"capital_rent", "capital_kosis"}
    assert (folder / "41111_202612.parquet").exists()  # 앞 판 폴더는 그대로


# ---------------- 새 단지 ----------------
def tables(snap):
    known = {"단지일련번호": ["41111-1"], "lot": ["4111112900" + "0001" + "0000"], "위도": [37.3], "경도": [127.0], "세대수": [500.0], "전용_중위": [84.0]}
    pd.DataFrame(known).to_parquet(snap / "data" / "capital" / "complex.parquet")
    mix = {"lot": ["4111112900" + "0010" + "0002"], "전용_중위": [59.9], "공시_호수_최근": [120.0]}
    pd.DataFrame(mix).to_parquet(snap / "data" / "capital" / "mix_lot.parquet")


def write_trades(snap, rows):
    out = snap / capital_weekly.RAW / "merged"
    out.mkdir(parents=True, exist_ok=True)
    pd.DataFrame(rows, dtype="string").to_parquet(out / "apt_trade.parquet")


TITLE = {"sigunguCd": "41111", "bjdongCd": "12900", "bun": "0010", "ji": "0002", "mainPurpsCdNm": "공동주택", "hhldCnt": "60", "grndFlrCnt": "15",
         "ugrndFlrCnt": "2", "rideUseElvtCnt": "2", "emgenUseElvtCnt": "0", "vlRat": "0", "bcRat": "0", "useAprDay": "19950301", "indrAutoUtcnt": "30",
         "oudrAutoUtcnt": "30", "indrMechUtcnt": "0", "oudrMechUtcnt": "0"}  # fmt: skip


def test_new_complex_gets_place_register_and_price(snap, monkeypatch):
    tables(snap)
    canceled, old = deal("41111-8", cdealType="O"), deal("41111-7", day=("2020", "5", "1"))
    write_trades(snap, [deal("41111-1"), deal("41111-9"), deal("41111-9", aptNm="새 이름"), canceled, old])
    located, asked = [], []
    monkeypatch.setattr(capital_weekly, "locate", lambda b: located.append(b) or (37.31, 127.01, "지번"))

    def pages(api, params, size, xml=False):
        asked.append((api.rsplit("/", 1)[1], params["sigunguCd"], params["bjdongCd"], params["bun"], params["ji"]))
        return [TITLE, TITLE] if "Recap" not in api else []

    monkeypatch.setattr(capital, "pages", pages)
    capital_weekly.complexes(snap)
    d = pd.read_parquet(snap / "data" / "capital" / "complex.parquet").set_index("단지일련번호")
    assert list(d.index) == ["41111-1", "41111-9"]  # 해제된 거래뿐이거나 학습 기간 앞 거래뿐인 단지는 묻지 않는다
    new = d.loc["41111-9"]
    assert (new["위도"], new["경도"], new["동수"], new["세대수"], new["최고층"], new["세대당_주차"]) == (37.31, 127.01, 2, 120, 15, 1.0)
    assert (new["전용_중위"], new["공시_호수_최근"]) == (59.9, 120)
    assert set(d.drop(columns="lot").dtypes.astype(str)) == {"float64"}  # 빈칸이 섞여도 숫자 칸은 숫자
    assert d.loc["41111-1", "세대수"] == 500 and np.isnan(d.loc["41111-1", "동수"])
    assert (located[0]["gu"], located[0]["road"], located[0]["name"]) == ("경기도 수원시 장안구", "정자로 7", "새 이름")
    assert asked == [("getBrTitleInfo", "41111", "12900", "0010", "0002"), ("getBrRecapTitleInfo", "41111", "12900", "0010", "0002")]
    capital_weekly.complexes(snap)
    assert len(located) == 1  # 다음 주에는 다시 묻지 않는다


def test_new_complex_without_register_or_price_stays_blank(snap, monkeypatch):
    tables(snap)
    write_trades(snap, [deal("41111-9", bonbun="0099")])
    monkeypatch.setattr(capital_weekly, "locate", lambda b: (None, None, "실패"))
    monkeypatch.setattr(capital, "pages", lambda *a, **k: [])
    capital_weekly.complexes(snap)
    new = pd.read_parquet(snap / "data" / "capital" / "complex.parquet").set_index("단지일련번호").loc["41111-9"]
    assert new[["위도", "세대수", "전용_중위"]].isna().all()


# ---------------- 공급 ----------------
def test_supply_tables_continue_from_the_last_month(snap, monkeypatch):
    folder = snap / "data" / "capital"
    u = pd.DataFrame({"ref_month": ["2026-09"], "시도": ["경기"], "구": ["계"], "미분양": [7], "준공후미분양": [1]})
    u.to_parquet(folder / "unsold.parquet")
    o = pd.DataFrame({"시도": ["경기", "경기"], "kind": ["인허가", "준공"], "ref_month": ["2026-10", "2026-09"], "apartment": [5, 6], "total": [8, 9]})
    o.to_parquet(folder / "supply_official.parquet")
    asked = []

    def file(name, last):
        def fetch(atts, ref, meta):
            asked.append((name, str(ref)))
            return (".xlsx", b"x") if ref <= pd.Period(last) else None

        return fetch

    monkeypatch.setattr(capital_weekly.supply, "_attachments", lambda meta: [])
    monkeypatch.setattr(capital_weekly.supply, "unsold_file", file("unsold", "2026-11"))
    monkeypatch.setattr(capital_weekly.supply, "month_file", file("official", "2026-10"))

    # 11월 파일의 그달 열이 비어 있다 → 12월 파일이 나올 때까지 11월은 넣지 않는다
    def sheet(ref):
        return pd.DataFrame(
            {"시도": ["경기"] * 2, "구": ["계", "수원시"], "이달": [np.nan if ref == "2026-11" else 9.0] * 2, "앞달": [7.0] * 2, "준공후미분양": [2.0] * 2}
        )  # noqa: E731, E501

    monkeypatch.setattr(capital_weekly, "unsold_month", lambda path: sheet(f"{path.stem[-6:-2]}-{path.stem[-2:]}"))
    monkeypatch.setattr(capital_weekly, "official_month", lambda kind, ref, content: [("경기", kind, ref, 1, 2)])
    capital_weekly.supplies(snap, END)
    u = pd.read_parquet(folder / "unsold.parquet")
    assert u["ref_month"].tolist() == ["2026-09", "2026-10", "2026-10"] and u["미분양"].tolist() == [7, 9, 9]
    o = pd.read_parquet(folder / "supply_official.parquet")
    assert o.groupby("kind")["ref_month"].max().to_dict() == {"인허가": "2026-10", "준공": "2026-10"} and len(o) == 3
    assert ("official", "2026-10") in asked and ("unsold", "2026-09") not in asked


def test_seed_brings_the_committed_tables(tmp_path):
    seed(tmp_path)
    have = {p.name for p in (tmp_path / "data" / "capital").iterdir()}
    assert {"gu.parquet", "complex.parquet", "mix_lot.parquet", "price_lot.parquet", "permit_zones.csv", "unsold.parquet"} <= have


# ---------------- 오피스텔 ----------------
def officetel_tables(snap):
    folder = snap / capital_weekly.TABLES
    pd.DataFrame({"건물": ["41111-O1"] * 30 + ["28275-O1"]}).to_parquet(folder / "offi_past.parquet")
    known = {"sggCd": ["41111"], "umdNm": ["정자동"], "jibun": ["1"], "offiNm": ["옛 건물"], "위도": [37.3], "경도": [127.0]}
    pd.DataFrame(known).to_parquet(folder / "offi_coords.parquet")


def test_officetel_deals_start_after_the_kept_table(snap, monkeypatch):
    """2020년까지는 저장소 표를 쓴다. 옛 거래가 거의 없던 시군구는 0건이어도 된다."""
    officetel_tables(snap)
    asked = set()

    def pages(api, params, size, xml=False):
        asked.add(params["DEAL_YMD"])
        return [deal(gu="41111")] if params["LAWD_CD"] == "41111" else []

    monkeypatch.setattr(capital, "pages", pages)
    capital_weekly.deals(snap, "offi_trade", END)
    assert (min(asked), max(asked)) == ("202101", "202612")


def test_only_new_officetels_are_located(snap, monkeypatch):
    officetel_tables(snap)
    merged = snap / capital_weekly.RAW / "merged"
    merged.mkdir(parents=True, exist_ok=True)
    one = lambda name, jibun="1": {"sggCd": "41111", "umdNm": "정자동", "jibun": jibun, "offiNm": name}  # noqa: E731
    pd.DataFrame([one("옛 건물"), one("새 건물", "2"), one("새 건물", "2"), one("못 찾음", None)], dtype="string").to_parquet(merged / "offi_trade.parquet")
    asked = []

    def locate(b):
        asked.append((b["gu"], b["name"]))
        return (37.4, 127.1, "지번") if b["name"] == "새 건물" else (None, None, "실패")

    monkeypatch.setattr(capital_weekly, "locate", locate)
    capital_weekly.offi_geocode(snap)
    capital_weekly.offi_geocode(snap)  # 못 찾은 건물도 다시 묻지 않는다
    assert [n for _, n in asked] == ["새 건물", "못 찾음"] and asked[0][0].endswith("장안구")
    g = pd.read_parquet(snap / capital_weekly.TABLES / "offi_coords.parquet")
    assert g["offiNm"].tolist() == ["옛 건물", "새 건물", "못 찾음"] and g["위도"].tolist()[:2] == [37.3, 37.4] and pd.isna(g["위도"][2])


def test_weekly_officetel_run_keeps_apartment_files(tmp_path):
    for kind in ("apt_trade", "offi_trade"):
        (tmp_path / "2026-12-25" / capital_weekly.RAW / kind).mkdir(parents=True)
        (tmp_path / "2026-12-25" / capital_weekly.RAW / kind / "41111_202612.parquet").write_text("x")
    snap = tmp_path / "2026-12-25"
    (snap / "manifest.json").write_text('{"day": "2026-12-25", "steps": {"capital_trade": {}, "capital_offi_trade": {}, "capital_offi_rent": {}}}')
    refresh.forget_weekly(snap, refresh.WEEKLY["capital_officetel"])
    left = [p.parent.name for p in (snap / capital_weekly.RAW).rglob("*.parquet")]
    assert left == ["apt_trade"] and set(json.loads((snap / "manifest.json").read_text())["steps"]) == {"capital_trade", "capital_offi_rent"}
