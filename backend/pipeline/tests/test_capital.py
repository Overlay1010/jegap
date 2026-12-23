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
    def ask(api, params, xml=False):
        if params.get("sigunguCode") == "41111":
            raise RuntimeError("HTTP_ERROR")
        return {"totalCount": "1", "items": [{"kaptCode": "A1"}], "item": {"kaptCode": "A1"}}

    monkeypatch.setattr(capital, "ask", ask)
    assert capital.sweep("kapt", ["2818510600", "4111110100"], tmp_path) == ["41111"]
    assert (tmp_path / "A1.json").exists()


def deals_xml(total, rows, code="000"):
    item = "".join("<item>" + "".join(f"<{k}>{v}</{k}>" for k, v in r.items()) + "</item>" for r in rows)
    return f"<response><header><resultCode>{code}</resultCode></header><body><items>{item}</items><totalCount>{total}</totalCount></body></response>"


class Xml:
    status_code = 200

    def __init__(self, text):
        self.text, self.content = text, text.encode()


def test_deal_month_keeps_text_as_is_and_checks_the_count(monkeypatch, tmp_path):
    asked = []
    first = {"jibun": "0012", "excluUseAr": "84.90", "dealAmount": "120,000", "rgstDate": " "}

    def get(url, params, timeout):
        asked.append((url.rsplit("/", 1)[1], params["LAWD_CD"], params["DEAL_YMD"], params["pageNo"], "_type" in params))
        return Xml(deals_xml(1001, [first] * 1000 if params["pageNo"] == 1 else [first]))

    monkeypatch.setattr(capital.requests, "get", get)
    assert capital.deals("apt_trade", "41135_202610", tmp_path) == 1001
    assert asked == [("getRTMSDataSvcAptTradeDev", "41135", "202610", n, False) for n in (1, 2)]
    d = pd.read_parquet(tmp_path / "41135_202610.parquet")
    assert d.iloc[0][["jibun", "excluUseAr", "dealAmount"]].tolist() == ["0012", "84.90", "120,000"]
    assert d["rgstDate"].isna().all()  # 빈 칸은 글자 'None'이 아니라 빈 값
    capital.deals("apt_trade", "41135_202610", tmp_path)
    assert len(asked) == 2

    monkeypatch.setattr(capital.requests, "get", lambda *a, **k: Xml(deals_xml(3, [first])))
    with pytest.raises(RuntimeError, match="3건 중 1건"):
        capital.deals("apt_trade", "41135_202609", tmp_path)
    assert not (tmp_path / "41135_202609.parquet").exists()


def test_deal_limits_are_told_apart(monkeypatch, tmp_path):
    over = "<OpenAPI_ServiceResponse><errMsg>LIMITED_NUMBER_OF_SERVICE_REQUESTS_{}EXCEEDS_ERROR</errMsg></OpenAPI_ServiceResponse>"
    monkeypatch.setattr(capital.requests, "get", lambda *a, **k: Xml(over.format("")))
    with pytest.raises(capital.DailyLimit):
        capital.deals("offi_rent", "41135_202610", tmp_path)
    replies = [Xml(over.format("PER_SECOND_")), Xml(deals_xml(0, []))]  # 초당 한도는 잠깐 쉬고 다시
    monkeypatch.setattr(capital.requests, "get", lambda *a, **k: replies.pop(0))
    assert capital.deals("offi_rent", "41135_202610", tmp_path) == 0
    assert (tmp_path / "41135_202610.parquet").exists()


def test_deal_jobs_cover_every_current_district_until_last_month():
    jobs = capital.deal_jobs("offi_rent", ["2811010100", "4113510100", "4113510200"], "2026-12")
    assert jobs[0] == "28110_202101" and jobs[-1] == "41135_202611"
    assert len(jobs) == 2 * 71
