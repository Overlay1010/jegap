"""통근 카드 (ai-design 4-4): AI 없이 카카오 장소 · 주소 검색 → ODsay 대중교통 경로 → 카드.

직장 위치(입력 글 · 좌표 · 장소 이름)는 어디에도 남기지 않는다(ai-design 8장): 로그 · DB · 추적 모두. 그래서 HTTP 클라이언트 로그
(요청 주소에 검색어 · 좌표가 들어감)를 끄고, 오류 메시지에도 주소를 넣지 않는다.
"""

from __future__ import annotations

import logging
import os

import httpx2 as httpx

logging.getLogger("httpx2").setLevel(logging.WARNING)  # INFO 로그가 요청 주소(검색어 · 좌표 · ODsay 키)를 남긴다

KAKAO = "https://dapi.kakao.com/v2/local/search"
ODSAY = "https://api.odsay.com/v1/api/searchPubTransPathT"
NO_ROUTE_CODES = {"-98", "-99"}  # 출 · 도착지가 가까움 / 경로 없음 — ODsay 메시지를 그대로 안내 (ai-design 4-4)


class NotFound(Exception):
    pass


class NoRoute(Exception):
    def __init__(self, message: str):
        super().__init__(message)
        self.message = message


class Failed(Exception):
    """카카오 · ODsay 오류 (키 · IP 미등록 포함). 메시지에 요청 내용을 넣지 않는다."""


class Commute:
    def __init__(self, transport: httpx.BaseTransport | None = None, kakao_key: str | None = None, odsay_key: str | None = None):
        self.http = httpx.Client(transport=transport, timeout=15.0)
        self.kakao_key = kakao_key if kakao_key is not None else os.environ.get("KAKAO_REST_API_KEY", "")
        self.odsay_key = odsay_key if odsay_key is not None else os.environ.get("ODSAY_API_KEY", "")

    def _get(self, url: str, **kw) -> dict:
        try:
            r = self.http.get(url, **kw)
        except httpx.HTTPError:
            raise Failed("연결 실패") from None  # 원래 예외에 요청 주소가 들어 있어 잇지 않는다
        if r.status_code != 200:
            raise Failed(f"상태 {r.status_code}")
        try:
            return r.json()
        except ValueError:
            raise Failed("JSON 아님") from None

    def find_place(self, place: str) -> dict:
        """카카오 키워드 검색 1순위 → 없으면 주소 검색 1순위 (pipeline collect/places.py와 같은 헤더)."""
        h = {"Authorization": f"KakaoAK {self.kakao_key}"}
        for ep in ("keyword", "address"):
            try:
                docs = self._get(f"{KAKAO}/{ep}.json", params={"query": place, "size": 1}, headers=h)["documents"]
                if docs:
                    d = docs[0]
                    name = d.get("place_name") or d["address_name"]
                    return {"name": name, "address": d.get("address_name", ""), "x": float(d["x"]), "y": float(d["y"])}
            except (KeyError, IndexError, TypeError, ValueError):
                raise Failed("카카오 응답 모양") from None  # 응답 모양이 다르면 500 대신 대체 화면 (리뷰 I1)
        raise NotFound

    @staticmethod
    def _step(s: dict) -> dict:
        """경로 한 구간. 정류장 이름은 없을 수 있다."""
        if s["trafficType"] == 3:
            return {"mode": "walk", "minutes": s.get("sectionTime", 0)}
        lane = (s.get("lane") or [{}])[0]
        return {
            "mode": "subway" if s["trafficType"] == 1 else "bus",
            "minutes": s.get("sectionTime", 0),
            "line": lane.get("name") or lane.get("busNo") or "",
            "start": s.get("startName"),
            "end": s.get("endName"),
            "stops": s.get("stationCount"),
            "exit": s.get("endExitNo"),
        }

    def route(self, sx: float, sy: float, ex: float, ey: float) -> dict:
        j = self._get(ODSAY, params={"apiKey": self.odsay_key, "SX": sx, "SY": sy, "EX": ex, "EY": ey, "OPT": 0, "SearchPathType": 0})
        if err := j.get("error"):
            e = err[0] if isinstance(err, list) else err
            if str(e.get("code")) in NO_ROUTE_CODES:
                raise NoRoute(e.get("msg") or e.get("message") or "경로를 찾지 못했어요")
            raise Failed(f"ODsay {e.get('code')}")
        try:
            p = min(j["result"]["path"], key=lambda q: q["info"]["totalTime"])  # 응답은 시간 순서가 아니다
            steps = [self._step(s) for s in p["subPath"] if s["trafficType"] in (1, 2, 3)]
            rides = [s for s in steps if s["mode"] != "walk"]
            return {
                "minutes": p["info"]["totalTime"],
                "transfers": max(len(rides) - 1, 0),
                "walk_minutes": sum(s["minutes"] for s in steps if s["mode"] == "walk"),
                "lines": [s["line"] for s in rides if s["line"]],
                "steps": [s for s in steps if s["mode"] != "walk" or s["minutes"]],  # 같은 역에서 갈아타는 0분 걷기는 뺀다
            }
        except (KeyError, IndexError, TypeError, AttributeError, ValueError):
            raise Failed("ODsay 응답 모양") from None  # 리뷰 I1
