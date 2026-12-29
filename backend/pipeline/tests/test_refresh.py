"""자동 갱신 (refresh · gates): 기준일 정하기, 같은 달 수집 물려받기, 공개 전 검사. 네트워크 · DB 없이."""

import json

import numpy as np
import pandas as pd
import pytest
from jegap_pipeline import gates, refresh


@pytest.mark.parametrize(
    ("today", "day"),
    [
        ("2026-12-18", "2026-12-18"),  # 금요일
        ("2026-12-23", "2026-12-18"),  # 서버가 수요일에 켜짐 → 지난 금요일 판
        ("2027-01-01", "2027-01-01"),  # 1일
        ("2027-01-03", "2027-01-01"),  # 새 달 첫 금요일 전이면 1일 판
        ("2027-02-03", "2027-02-01"),
        ("2026-12-31", "2026-12-25"),  # 달의 마지막 날 (다음 달 1일로 넘어가지 않는다)
    ],
)
def test_edition_is_last_friday_or_first_of_month(today, day):
    assert refresh.edition(pd.Timestamp(today)) == pd.Timestamp(day)


def _collected(work, day, steps, **files):
    d = work / day
    (d / "data").mkdir(parents=True)
    for name, text in files.items():
        (d / "data" / name).write_text(text)
    (d / "manifest.json").write_text(json.dumps({"day": day, "steps": {s: {"seconds": 1} for s in steps}}))


def test_weekly_run_keeps_the_months_other_sources(tmp_path):
    _collected(tmp_path, "2026-12-11", ["trade", "geocode", "official_price", "weekly", "rent", "kosis"], rent="이번 달")
    refresh.carry(tmp_path, pd.Timestamp("2026-12-18"))
    assert (tmp_path / "2026-12-18/data/rent").read_text() == "이번 달"
    assert set(json.loads((tmp_path / "2026-12-18/manifest.json").read_text())["steps"]) == {"rent", "kosis"}  # 주간 넷은 다시 받는다


def test_new_month_collects_everything(tmp_path):
    _collected(tmp_path, "2026-12-25", ["trade", "rent"])
    refresh.carry(tmp_path, pd.Timestamp("2027-01-01"))
    assert not (tmp_path / "2027-01-01").exists()


def test_retry_does_not_drop_finished_steps(tmp_path):
    _collected(tmp_path, "2026-12-11", ["rent"])
    _collected(tmp_path, "2026-12-18", ["rent", "trade"])
    refresh.carry(tmp_path, pd.Timestamp("2026-12-18"))
    assert set(json.loads((tmp_path / "2026-12-18/manifest.json").read_text())["steps"]) == {"rent", "trade"}


def test_failed_calculation_collects_weekly_sources_again(tmp_path):
    """검사에 걸린 까닭이 늦거나 덜 온 자료면, 같은 파일로 다시 계산해도 또 실패한다."""
    _collected(tmp_path, "2026-12-18", ["trade", "weekly", "rent"], rent="그대로")
    snap = tmp_path / "2026-12-18"
    for kind in ("trade", "rent"):
        (snap / "raw" / kind).mkdir(parents=True)
    refresh.forget_weekly(snap, refresh.WEEKLY["apartment"])
    assert set(json.loads((snap / "manifest.json").read_text())["steps"]) == {"rent"}
    assert [p.name for p in (snap / "raw").iterdir()] == ["rent"] and (snap / "data/rent").exists()


def _counts(**n):
    return pd.Series(n, dtype=int)


def test_trade_gate_allows_small_corrections_but_not_missing_months():
    old = _counts(a=100, b=400, c=3)
    gates.trades(old, _counts(a=99, b=400, c=3, d=5))  # 정정으로 1건 줄어드는 일은 실제로 있다
    with pytest.raises(gates.Stop, match="b"):
        gates.trades(old, _counts(a=100, b=370, c=3))
    with pytest.raises(gates.Stop, match="b"):
        gates.trades(old, _counts(a=100, c=3))


def _fair(**price):
    return pd.DataFrame({"complex_id": list(price), "area_m2": 84.0, "floor": 1, "fair_price": np.array(list(price.values()))})


def test_price_gate_stops_a_market_wide_jump():
    old = _fair(a=100_000, b=100_000, c=100_000)
    gates.prices(old, _fair(a=101_000, b=99_500, c=150_000, d=1))  # 한 단지가 크게 바뀌는 것은 막지 않는다
    with pytest.raises(gates.Stop, match="%"):
        gates.prices(old, _fair(a=110_000, b=111_000, c=100_000))
    with pytest.raises(gates.Stop, match="행"):
        gates.prices(old, _fair(a=100_000, b=100_000))


def test_old_collect_folders_and_models_are_removed(tmp_path):
    for d in ["2026-12-11", "2026-12-18"]:
        (tmp_path / "collect" / d).mkdir(parents=True)
    for m in ["2026-08", "2026-09", "2026-10", "2026-11", "2026-12"]:
        (tmp_path / "models" / m).mkdir(parents=True)
    refresh.clean(tmp_path / "collect", tmp_path / "models", pd.Timestamp("2026-12-18"))
    assert [p.name for p in sorted((tmp_path / "collect").iterdir())] == ["2026-12-18"]
    assert [p.name for p in sorted((tmp_path / "models").iterdir())] == ["2026-09", "2026-10", "2026-11", "2026-12"]


def test_message_hides_keys(monkeypatch):
    sent = []
    monkeypatch.setenv("DISCORD_WEBHOOK_URL", "https://discord.example/x")
    monkeypatch.setenv("SEOUL_API_KEY", "secret-key-1")
    monkeypatch.setattr(refresh.requests, "post", lambda url, json, timeout: sent.append(json["content"]))
    refresh.tell("실패: http://x/secret-key-1/json https://discord.example/x")
    assert "secret-key-1" not in sent[0] and "discord.example" not in sent[0]


CAPITAL = ["collect:capital", "capital", "collect:capital_officetel", "capital_officetel"]


# ---- 유형마다 따로 (오피스텔은 아파트 다음, 경기 · 인천은 맨 뒤)
@pytest.fixture
def steps(monkeypatch, tmp_path):
    """refresh.main이 부른 단계와 알림. fail에 단계 이름을 넣으면 그 단계가 실패한다."""
    s = {"run": [], "told": [], "fail": set(), "served": {}, "cleaned": 0}

    def run(module, *args):
        kind = args[args.index("--kind") + 1] if "--kind" in args else ""
        name = module.rsplit(".", 1)[-1] + (f":{kind}" if kind else "")
        s["run"].append(name)
        if name in s["fail"]:
            raise RuntimeError(f"{name} 실패")

    monkeypatch.setattr(refresh, "WORK", tmp_path)
    monkeypatch.setattr(refresh, "run", run)
    monkeypatch.setattr(refresh, "tell", s["told"].append)
    monkeypatch.setattr(refresh, "retire", lambda today: None)
    monkeypatch.setattr(refresh, "served", lambda kind: s["served"].get(kind))
    monkeypatch.setattr(refresh, "forget_weekly", lambda snap, steps: None)
    monkeypatch.setattr(refresh, "clean", lambda *a: s.update(cleaned=s["cleaned"] + 1))
    monkeypatch.setattr("sys.argv", ["refresh"])
    return s


def test_officetel_runs_after_apartment(steps):
    refresh.main()
    assert steps["run"] == ["collect", "monthly", "collect:officetel", "officetel", *CAPITAL]
    assert len(steps["told"]) == 4 and "오피스텔" in steps["told"][1] and "경기 · 인천" in steps["told"][2] and steps["cleaned"] == 1


def test_officetel_failure_keeps_apartment_edition(steps):
    """오피스텔이 실패해도 아파트는 이미 공개됐다. 다시 실행되게 종료 코드 1."""
    steps["fail"] = {"officetel"}
    with pytest.raises(SystemExit):
        refresh.main()
    assert steps["run"][:2] == ["collect", "monthly"] and "완료" in steps["told"][0]
    assert "오피스텔" in steps["told"][1] and "실패" in steps["told"][1]
    assert steps["cleaned"] == 1  # 오피스텔이 몇 주 실패해도 옛 수집 폴더가 쌓이지 않게


def test_retry_runs_only_the_kind_that_failed(steps):
    steps["served"] = {"apartment": refresh.edition(pd.Timestamp.now())}
    refresh.main()
    assert steps["run"] == ["collect:officetel", "officetel", *CAPITAL]


def test_apartment_failure_does_not_stop_officetel(steps):
    steps["fail"] = {"monthly"}
    with pytest.raises(SystemExit):
        refresh.main()
    assert steps["run"] == ["collect", "monthly", "collect:officetel", "officetel", *CAPITAL]
    assert "실패" in steps["told"][0] and "완료" in steps["told"][1]
