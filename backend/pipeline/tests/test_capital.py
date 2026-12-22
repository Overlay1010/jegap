"""수도권 월간 저장: 빠진 동 · 덜 받은 동을 완성본으로 착각하지 않는다."""

import pandas as pd
import pytest
from jegap_pipeline.collect import capital


class Reply:
    def __init__(self, body=None, text=None, code="00"):
        self.body, self.code = body, code
        self.text = text or "{}"
        self.status_code = 200

    def json(self):
        if self.body is None:
            raise ValueError("JSON 아님")
        return {"response": {"header": {"resultCode": self.code}, "body": self.body}}


def body(total, items):
    return {"totalCount": str(total), "items": {"item": items[0] if len(items) == 1 else items} if items else ""}


@pytest.fixture(autouse=True)
def quick(monkeypatch):
    monkeypatch.setattr(capital.time, "sleep", lambda s: None)
    monkeypatch.setattr(capital, "key", lambda name: "비밀")


def test_towns_are_current_gyeonggi_and_incheon_only():
    t = pd.DataFrame(
        [
            ("1111010100", "서울특별시 종로구 청운동", "존재"),
            ("2826010100", "인천광역시 서구 백석동", "폐지"),
            ("2827510100", "인천광역시 서해구 검암동", "존재"),
            ("4159100000", "경기도 화성시 만세구", "존재"),
            ("4182025000", "경기도 가평군 가평읍", "존재"),
            ("4182025021", "경기도 가평군 가평읍 읍내리", "존재"),
        ],
        columns=["법정동코드", "법정동명", "폐지여부"],
    )
    assert capital.towns(t) == ["2827510100", "4182025000", "4182025021"]
    assert capital.towns(t, closed=True) == ["2826010100", "2827510100", "4182025000", "4182025021"]


def test_all_pages_are_saved_and_not_asked_again(monkeypatch, tmp_path):
    asked = []

    def get(url, params, timeout):
        asked.append(params["pageNo"])
        n = {1: 100, 2: 100, 3: 5}[params["pageNo"]]
        return Reply(body(205, [{"pk": f"{params['pageNo']}-{i}"} for i in range(n)]))

    monkeypatch.setattr(capital.requests, "get", get)
    assert capital.town("title", "4111710100", tmp_path) == 205
    assert asked == [1, 2, 3]
    assert pd.read_parquet(tmp_path / "4111710100.parquet")["pk"].nunique() == 205
    capital.town("title", "4111710100", tmp_path)
    assert asked == [1, 2, 3]


def test_empty_town_is_remembered(monkeypatch, tmp_path):
    monkeypatch.setattr(capital.requests, "get", lambda *a, **k: Reply(body(0, [])))
    assert capital.town("permit", "4182025021", tmp_path) == 0
    assert (tmp_path / "4182025021.parquet").exists()


def test_short_answer_is_not_saved(monkeypatch, tmp_path):
    monkeypatch.setattr(capital.requests, "get", lambda *a, **k: Reply(body(3, [{"pk": "1"}])))
    with pytest.raises(RuntimeError):
        capital.town("title", "4111710100", tmp_path)
    assert not list(tmp_path.iterdir())


def test_gateway_error_is_not_an_empty_town(monkeypatch, tmp_path):
    monkeypatch.setattr(capital.requests, "get", lambda *a, **k: Reply(text='{"OpenAPI_ServiceResponse": "HTTP_ERROR 비밀"}'))
    with pytest.raises(RuntimeError) as e:
        capital.town("title", "4111710100", tmp_path)
    assert "비밀" not in str(e.value)
    assert not list(tmp_path.iterdir())


def test_daily_limit_stops_but_per_second_limit_retries(monkeypatch):
    replies = [Reply(text="LIMITED_NUMBER_OF_SERVICE_REQUESTS_PER_SECOND_EXCEEDS_ERROR"), Reply(body(1, [{"pk": "1"}]))]
    monkeypatch.setattr(capital.requests, "get", lambda *a, **k: replies.pop(0))
    assert capital.ask("x", {})["totalCount"] == "1"
    monkeypatch.setattr(capital.requests, "get", lambda *a, **k: Reply(text="LIMITED_NUMBER_OF_SERVICE_REQUESTS_EXCEEDS_ERROR"))
    with pytest.raises(capital.DailyLimit):
        capital.ask("x", {})


def test_one_broken_district_does_not_stop_the_others(monkeypatch, tmp_path):
    def ask(api, params):
        if params.get("sigunguCode") == "41111":
            raise RuntimeError("HTTP_ERROR")
        return {"totalCount": "1", "items": [{"kaptCode": "A1"}], "item": {"kaptCode": "A1"}}

    monkeypatch.setattr(capital, "ask", ask)
    assert capital.sweep("kapt", ["2818510600", "4111110100"], tmp_path) == ["41111"]
    assert (tmp_path / "A1.json").exists()
