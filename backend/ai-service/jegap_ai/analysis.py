"""분석 API 클라이언트 (ai-design 5장: 숫자는 분석 API에서만, HTTP로). 기록이 남는 두 엔드포인트는 record=false로 부른다."""

from __future__ import annotations

import os

import httpx2 as httpx  # anthropic SDK가 쓰는 HTTP 클라이언트를 그대로 (의존성을 늘리지 않음)


class Unavailable(Exception):
    """분석 API 오류 · 연결 실패 · 없는 단지 — 답 대신 대체 화면 (fallback "error")."""


class Analysis:
    def __init__(self, base_url: str | None = None, transport: httpx.BaseTransport | None = None, timeout: float = 10.0):
        self.http = httpx.Client(base_url=base_url or os.environ.get("JEGAP_ANALYSIS_URL", "http://127.0.0.1:8000"), transport=transport, timeout=timeout)

    def _req(self, method: str, path: str, **kw) -> dict:
        try:
            r = self.http.request(method, path, **kw)
        except httpx.HTTPError as e:
            raise Unavailable(f"분석 API 연결 실패: {type(e).__name__}") from e
        if r.status_code != 200:
            raise Unavailable(f"분석 API {r.status_code}: {path}")
        return r.json()

    def profile(self, cid: str) -> dict:
        return self._req("GET", f"/api/complexes/{cid}", params={"record": "false"})

    def fair_price(self, cid: str, area: float) -> dict:
        return self._req("GET", f"/api/complexes/{cid}/fair-price", params={"area": area})

    def trades(self, cid: str, area: float, limit: int = 5) -> dict:
        return self._req("GET", f"/api/complexes/{cid}/trades", params={"area": area, "limit": limit})

    def flow(self, gu: str, weeks: int = 1) -> dict:
        return self._req("GET", f"/api/regions/{gu}/flow", params={"weeks": weeks})

    def judge(self, cid: str, area: float, floor: int, asking: int) -> dict:
        body = {"complex_id": cid, "area": area, "floor": floor, "asking_price": asking, "record": False}
        return self._req("POST", "/api/judgments", json=body)
