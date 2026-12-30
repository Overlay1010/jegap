"""녹화한 분석 API 응답을 돌려주는 가짜 전송. 받은 요청을 seen에 남긴다."""

import json
from pathlib import Path
from urllib.parse import parse_qs

import httpx2 as httpx

F = Path(__file__).parent / "fixtures" / "analysis"
NAMES = {"11710-8865": "helio", "11710-13243": "ref"}


def _file(method: str, path: str, query: dict, body: dict | None) -> Path | None:
    parts = path.strip("/").split("/")  # api complexes <cid> [fair-price|trades]
    if parts[:2] == ["api", "judgments"]:
        return F / f"helio-judge-{int(body['area'])}-{body['floor']}.json"
    if parts[:2] == ["api", "regions"]:
        return F / "flow-songpa.json"
    cid = parts[2]
    name = NAMES.get(cid, cid)
    if len(parts) == 3:
        return F / f"{name}-profile.json"
    area = int(float(query["area"][0]))
    return F / f"{name}-{'fair' if parts[3] == 'fair-price' else 'trades'}-{area}.json"


class Fake:
    def __init__(self, fail: str | None = None, complex_: dict | None = None, week: dict | None = None):
        self.seen: list[tuple[str, str, dict, dict | None]] = []
        self.fail = fail  # None · "500" · "connect"
        self.complex_, self.week = complex_ or {}, week  # 녹화한 단지 · 흐름에서 바꿔 볼 칸. week={} = 지수가 없는 군

    def handler(self, request: httpx.Request) -> httpx.Response:
        query = parse_qs(request.url.query.decode() if isinstance(request.url.query, bytes) else request.url.query)
        body = json.loads(request.content) if request.content else None
        self.seen.append((request.method, request.url.path, query, body))
        if self.fail == "connect":
            raise httpx.ConnectError("연결 실패", request=request)
        if self.fail == "500":
            return httpx.Response(500, json={"detail": "오류"})
        f = _file(request.method, request.url.path, query, body)
        if f is None or not f.exists():
            return httpx.Response(404, json={"detail": "없음"})
        d = json.loads(f.read_text(encoding="utf-8"))
        if "similar" in d:
            d["complex"] |= self.complex_
        if "weeks" in d and self.week is not None:
            d["weeks"] = [d["weeks"][0] | self.week] if self.week else []
        return httpx.Response(200, json=d)

    def transport(self) -> httpx.MockTransport:
        return httpx.MockTransport(self.handler)
