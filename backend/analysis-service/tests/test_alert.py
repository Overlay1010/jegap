"""앱 오류 알림: 무엇이 났는지는 알리고, 방문자가 넣은 값은 내보내지 않는다. 두 앱이 같은 파일을 쓴다."""

from pathlib import Path

import pytest
from app import alert
from fastapi import FastAPI
from fastapi.testclient import TestClient


@pytest.fixture
def sent(monkeypatch):
    out = []
    monkeypatch.setenv("KUBERNETES_SERVICE_HOST", "x")
    monkeypatch.setenv("DISCORD_WEBHOOK_URL", "https://discord.example/x")
    monkeypatch.setattr(alert, "_post", lambda url, text: out.append(text))
    monkeypatch.setattr(alert, "_seen", {})
    return out


@pytest.fixture
def client():
    app = FastAPI()
    alert.install(app, "analysis")

    @app.get("/homes/{cid}")
    def homes(cid: str, address: str = ""):
        raise ValueError(f"비밀 {cid} {address}")

    @app.get("/other")
    def other():
        raise KeyError("x")

    return TestClient(app, raise_server_exceptions=False)


def test_error_is_told_in_korean_and_english_without_visitor_values(client, sent):
    r = client.get("/homes/11110-100?address=서울시청")
    assert r.status_code == 500 and r.json() == {"detail": "잠시 문제가 생겼습니다. 다시 시도해 주세요."}
    alert.wait()
    (text,) = sent
    assert "GET /homes/{cid}" in text and "ValueError" in text and "test_alert.py" in text and "logs deploy/analysis" in text
    assert "오류" in text and "Error" in text
    assert "11110-100" not in text and "서울시청" not in text and "비밀" not in text


def test_same_error_is_told_once_an_hour_with_the_count(client, sent, monkeypatch):
    now = [1000.0]
    monkeypatch.setattr(alert.time, "monotonic", lambda: now[0])
    for _ in range(3):
        client.get("/homes/1")
    client.get("/other")
    alert.wait()
    assert len(sent) == 2
    now[0] += 3601
    client.get("/homes/1")
    alert.wait()
    assert len(sent) == 3 and "2번" in sent[2] and "2 more" in sent[2]


def test_nothing_is_sent_outside_the_server(client, sent, monkeypatch):
    monkeypatch.delenv("KUBERNETES_SERVICE_HOST")
    assert client.get("/homes/1").status_code == 500
    alert.wait()
    assert sent == []


def test_failing_webhook_does_not_break_the_answer(client, sent, monkeypatch, capsys):
    def broken(url, text):
        raise OSError(url)

    monkeypatch.setattr(alert, "_post", broken)
    assert client.get("/homes/1").status_code == 500
    alert.wait()
    assert "discord.example" not in capsys.readouterr().out


def test_both_services_use_the_same_file():
    root = Path(__file__).parents[2]
    assert (root / "analysis-service/app/alert.py").read_text(encoding="utf-8") == (root / "ai-service/jegap_ai/alert.py").read_text(encoding="utf-8")


def test_likely_cause_and_next_step_follow_the_error(sent):
    import psycopg_pool
    from psycopg import errors

    def why(e):
        sent.clear()
        alert._seen.clear()
        alert.tell("analysis", "GET /x", e, ("가", "a"))
        alert.wait()
        return sent[0]

    assert "DB에 연결하지 못함" in why(psycopg_pool.PoolTimeout()) and "database" in sent[0]
    assert "DB 구조" in why(errors.UndefinedColumn())  # 부모(ProgrammingError)가 아니라 자기 종류로
    assert "예상하지 못한 값" in why(KeyError("비밀")) and "비밀" not in sent[0]
    text = why(type("Strange", (Exception,), {})())
    assert "모름" in text and "Unknown" in text
    assert "kubectl" not in text  # 기록이 남지 않는 오류에는 기록을 보라고 하지 않는다
