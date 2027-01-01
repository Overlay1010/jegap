"""경기 · 인천 판 만들기: 잔차를 만들 달, 학습 행 고르기, 범위 규칙, 서빙 표 모양. 네트워크 · DB 없이."""

from datetime import date

import numpy as np
import pandas as pd
import pytest
from jegap_pipeline import capital, refresh

M = lambda s: pd.Period(s, "M")  # noqa: E731


def test_residuals_are_made_only_for_newly_confirmed_months():
    assert capital.missing_oof(None, M("2025-10")) == [M("2025-07"), M("2025-08")]
    have = pd.DataFrame({"월": pd.PeriodIndex(["2025-07", "2025-08", "2025-08"], freq="M")})
    assert capital.missing_oof(have, M("2025-10")) == []
    assert capital.missing_oof(have, M("2025-11")) == [M("2025-09")]


def test_training_uses_both_regions_and_only_confirmed_months(tmp_path, monkeypatch):
    names = ["층", "금리", "거래유형"]

    def rows(who, months, **more):
        d = pd.DataFrame({"층": np.float32(1), "금리": np.float32(2), "거래유형": "중개거래", "거래금액": 1.0, "월": np.array(months, np.int32)})
        path = capital.rows_path(tmp_path, who)
        path.parent.mkdir(exist_ok=True)
        d.assign(**more).to_parquet(path)

    rows("seoul", [202601, 202610, 202611])
    rows("capital", [202510, 202609, 202610, 202612], 금리=np.array([np.nan, 1, 1, np.nan], np.float32))
    got = {}

    class Booster:
        def num_trees(self):
            return 3

    def train(x, cfg):
        got["월"] = sorted(x["월"])
        return Booster()

    monkeypatch.setattr(capital, "MODELS", tmp_path / "models")
    monkeypatch.setattr(capital.regression, "train", train)
    monkeypatch.setattr(capital.regression, "model_text", lambda b: "나무")
    capital.train(tmp_path, M("2026-12"), {"features": names, "params": {"n_estimators": 3}})
    assert got["월"] == [202510, 202601, 202609, 202610, 202610]  # m-2월(10월)까지, 서울 + 경기 · 인천
    info = pd.read_json(tmp_path / "models/2026-12/train.json", typ="series")
    assert info["train_rows"] == 5 and info["confirmed_month"] == "2026-10"
    assert info["required"] == ["층", "금리"]  # 최근 12개월(2025-11 ~ 2026-10)의 경기 · 인천에 빈칸이 없던 입력


def test_model_is_split_finer_than_seoul_and_seoul_stays():
    """잎 288 · 잎마다 100건 이상 (노트북 capital_apartment/14). 나머지 설정과 서울 모델은 그대로."""
    mine, seoul = capital.config()["params"], capital.regression.load_config(capital.MODEL_DIR / "model_config.json")["params"]
    assert (seoul["num_leaves"], seoul["min_child_samples"]) == (72, 24)
    assert mine == seoul | {"num_leaves": 288, "min_child_samples": 100}


def test_range_follows_the_agreed_rules():
    """가격대 1.5 · 3 · 6 · 9 · 15억, 30건 미만 칸은 넓은 칸으로, 유독 갈리는 단지는 넓게 (사용자 결정 2026-12-28)."""
    cfg = capital.config()
    assert cfg["interval"]["price_band_억"] == [1.5, 3, 6, 9, 15] and cfg["interval"]["alpha"] == 0.08
    rng = np.random.default_rng(0)
    r = np.concatenate([rng.normal(0, 0.05, 400), rng.normal(0, 0.2, 40), [0.0]])
    ids = ["가"] * 400 + ["나"] * 40 + ["다"]
    past = pd.DataFrame({"단지일련번호": ids, "r": r, "월": M("2026-09"), "단지": "기존", "흐름": "±3%", "가격대": ["3~6억"] * 440 + ["15억 이상"]})
    old = past.head(50).assign(월=M("2026-05"), r=9.0)  # 석 달 창 밖: 범위표에는 안 들어간다
    seg = pd.DataFrame({"단지": "기존", "가격대": ["3~6억", "3~6억", "15억 이상"], "흐름": "±3%"})
    got = capital.bands(pd.Timestamp("2026-12-25"), seg, pd.Series(["다", "나", "다"]), pd.concat([past, old.iloc[:0]]), cfg)
    assert got["hi"][1] > 1.3 * got["hi"][0]  # 갈리는 단지 '나'
    assert got["hi"][2] > 0.03  # 한 건뿐인 칸도 폭이 0이 되지 않는다
    with_old = capital.bands(pd.Timestamp("2026-12-25"), seg.iloc[:1], pd.Series(["라"]), pd.concat([past, old]), cfg)
    assert with_old["hi"][0] < 1


def deal(**more):
    d = {"aptSeq": "41111-1", "aptNm": "가나", "aptDong": None, "sggCd": "41111", "umdNm": "정자동 ", "jibun": "10-2", "excluUseAr": "84.9", "floor": "-1"}
    d |= {"dealYear": "2026", "dealMonth": "9", "dealDay": "3", "dealAmount": "50,000", "dealingGbn": "중개거래", "buyerGbn": "개인"}
    return d | {"cdealType": None, "cdealDay": None, "rgstDate": None} | more


def test_trade_rows_keep_their_key_when_details_arrive_later():
    first = pd.DataFrame([deal(), deal(), deal(floor="3")], dtype="string")
    a = capital.trade_rows(first, date(2026, 12, 25))
    later = pd.DataFrame([deal(rgstDate="26.12.20"), deal(cdealType="O", cdealDay="26.12.21"), deal(floor="3")], dtype="string")
    b = capital.trade_rows(later, date(2027, 1, 1), chunk=2)  # 나눠 계산해도 같다
    assert a["trade_key"].tolist() == b["trade_key"].tolist() and a["trade_key"].is_unique
    assert b["cancelled"].tolist() == [False, True, False] and b["cancel_date"][1] == date(2026, 12, 21) and b["registered_date"][0] == date(2026, 12, 20)
    assert (a["price"][0], a["floor"][0], a["area_m2"][0], a["contract_date"][0], a["building"][0]) == (50000, -1, 84.9, date(2026, 9, 3), None)


def test_complex_rows_fill_what_is_known():
    src = {
        "history": pd.DataFrame(
            {"단지일련번호": ["41111-1", "41111-1"], "단지명": ["옛 이름", "가나"], "시군구명": "수원시 장안구", "법정동": "안중읍 현화리", "건축년도": 1999.0}
        ),
        "complex": pd.DataFrame(
            {"단지일련번호": ["41111-1"], "lot": ["4122025300100010002"], "위도": [37.3], "경도": [127.0], "세대수": [np.nan], "최고층": [15.0]}
        ),
    }
    raw = pd.DataFrame([deal(roadNm="정자로", roadNmBonbun="00007", roadNmBubun="0")], dtype="string")
    shown = pd.DataFrame({"역출입구거리_m": [120.0], "재건축_단계": [np.nan]}, index=["41111-1"])
    assigned = pd.DataFrame({"complex_id": ["41111-1"], "assigned_school": ["가초등학교"], "assigned_m": [120.0], "zone_date": ["2026-09-20"]})
    r = capital.complex_rows(src, raw, shown, assigned, {"수원시 장안구": "경기"}).iloc[0]
    assert (r["dong"], r["dong_code"], r["index_region"]) == ("안중읍 현화리", "41220253", "경기")  # 리 이름은 그대로, 번호는 읍 · 면 · 동까지
    assert (r["assigned_school"], r["assigned_school_m"], r["school_zone_date"]) == ("가초등학교", 120.0, "2026-09-20")
    assert (r["name"], r["gu"], r["address_jibun"], r["address_road"], r["top_floor"], r["built_year"]) == (
        "가나",
        "수원시 장안구",
        "정자동 10-2",
        "정자로 7",
        15,
        1999,
    )
    assert pd.isna(r["households"]) and not r["main_complex"] and r["rebuild_stage"] == ""


def test_refresh_makes_them_last_and_keeps_four_models(tmp_path):
    assert list(refresh.KINDS)[-2:] == ["capital", "capital_officetel"] and set(refresh.WEEKLY) == set(refresh.KINDS)
    work = tmp_path / "collect"
    work.mkdir()
    for name in ("models", "models_capital"):
        for m in range(1, 7):
            (tmp_path / name / f"2026-{m:02d}").mkdir(parents=True)
    (tmp_path / "models_capital" / "oof_served.parquet").write_text("x")
    refresh.clean(work, tmp_path / "models", pd.Timestamp("2026-06-05"))
    for name in ("models", "models_capital"):
        assert sorted(p.name for p in (tmp_path / name).iterdir() if p.is_dir()) == ["2026-03", "2026-04", "2026-05", "2026-06"]
    assert (tmp_path / "models_capital" / "oof_served.parquet").exists()


def test_clean_works_before_any_capital_model(tmp_path):
    (tmp_path / "collect").mkdir()
    (tmp_path / "models").mkdir()
    refresh.clean(tmp_path / "collect", tmp_path / "models", pd.Timestamp("2026-06-05"))


@pytest.mark.parametrize("name", ["seoul", "capital"])
def test_row_files_live_in_the_edition_folder(tmp_path, name):
    assert capital.rows_path(tmp_path, name).parent.parent == tmp_path  # 판이 끝나면 refresh.clean이 함께 지운다


def test_recollecting_also_drops_the_training_rows(tmp_path):
    """받은 거래를 다시 받게 하면, 옛 거래로 만든 학습 행도 지워야 새 거래로 배운다."""
    capital.rows_path(tmp_path, "seoul").parent.mkdir()
    capital.rows_path(tmp_path, "seoul").write_text("옛 행")
    (tmp_path / "manifest.json").write_text('{"day": "2026-12-25", "steps": {"trade": {}, "rent": {}}}', encoding="utf-8")
    refresh.forget_weekly(tmp_path, refresh.WEEKLY["apartment"])
    assert not capital.rows_path(tmp_path, "seoul").exists()


def test_homes_without_a_place_are_left_out(capsys):
    """좌표를 못 찾은 옛 단지: 지도에 놓을 수 없고 위치 입력이 모두 비어 예측할 수 없다."""
    trades = pd.DataFrame({"단지일련번호": ["가", "나", "다"], "전용면적": [59.9, 84.9, 84.9], "층": [2, 3, 1]})
    places = pd.DataFrame({"단지일련번호": ["가", "나"], "최고층": [3.0, 5.0], "위도": [37.1, np.nan], "경도": [127.1, np.nan]})  # 다: 단지 표에도 없다
    got = capital.homes(trades, places)
    assert got["단지일련번호"].tolist() == ["가"] * 3 and got["층"].tolist() == [1, 2, 3]
    assert "2곳" in capsys.readouterr().out


def test_similar_stays_in_the_same_gu():
    rng = np.random.default_rng(0)
    x = pd.DataFrame(rng.uniform(1, 100, (16, len(capital.SIMILAR))), columns=capital.SIMILAR, index=[f"41-{i}" for i in range(16)])
    cx = pd.DataFrame({"complex_id": x.index, "gu": ["과천시"] * 8 + ["양평군"] * 8, "built_year": 2000})
    s = capital.similar_rows(x, cx, 2026)
    gu = cx.set_index("complex_id")["gu"]
    assert set(s["scope"]) == {"same_gu"} and s.groupby("complex_id")["rank"].agg(list).map(lambda r: r == [1, 2, 3, 4, 5]).all() and len(s) == 80
    assert (s["complex_id"] != s["similar_id"]).all() and (s["complex_id"].map(gu) == s["similar_id"].map(gu)).all()


def test_flow_rows_cover_places_with_an_index(tmp_path):
    weeks = pd.date_range("2026-11-02", periods=6, freq="W-MON").strftime("%Y%m%d")
    paths = ["경기", "경기>경부1권", "경기>경부1권>과천시", "경기>경원권", "경기>경원권>양주시", "인천", "인천>연수구"]
    index = pd.DataFrame([(p, w, 100 + k * i) for k, p in enumerate(paths) for i, w in enumerate(weeks)], columns=["경로", "주", "값"])
    supply = pd.DataFrame([(p, w, 90.0 + k) for k, p in enumerate(["경기>경부1권", "경기>경원권", "인천"]) for w in weeks], columns=["경로", "주", "값"])
    for code, d in zip(capital.FLOW_TABLES, [index, index, supply, supply], strict=True):
        d.to_parquet(tmp_path / f"{code}.parquet")
    areas = pd.DataFrame({"시도": ["경기", "경기", "경기", "인천", "인천"], "시군구명": ["과천시", "양주시", "양평군", "연수구", "강화군"]})
    f = capital.flow_rows(tmp_path, areas)
    last = f[f["week"].eq(f["week"].max())].set_index("gu")
    assert last["rank_4w"].to_dict() == {"과천시": 2, "양주시": 1, "연수구": 1}  # 지수가 없는 양평군 · 강화군은 줄이 없다
    assert last["area"].to_dict() == {"과천시": "gyeonggi", "양주시": "gyeonggi", "연수구": "incheon"}
    assert last["region"].to_dict() == {"과천시": "경기 경부1권", "양주시": "경기 경원권", "연수구": "인천"} and last.loc["연수구", "sale_supply_demand"] == 92
