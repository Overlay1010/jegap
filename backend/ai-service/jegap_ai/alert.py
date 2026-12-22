"""앱 오류를 디스코드로 (한국어 · 영어). analysis-service/app과 ai-service/jegap_ai에 같은 파일을 둔다 — 두 이미지에 함께 들어가는 패키지가 없다.

- 서버(쿠버네티스 안)에서만 보낸다. 개발 PC의 .env에도 웹훅 주소가 있어서
- 보내는 것: 요청 틀(/api/complexes/{cid}), 오류 종류, 코드 위치. 주소 · 질문 · IP가 섞일 수 있는 오류 글과 실제 요청 주소는 보내지 않는다
"""

from __future__ import annotations

import json
import os
import threading
import time
import traceback
import urllib.request

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

QUIET_S = 3600  # 같은 오류는 이 시간에 한 번
# 오류 종류 → 짐작되는 원인과 할 일 (한국어, 영어). 종류만 보고 정한 것이라 '짐작'이라고 적어 보낸다
_DB_DOWN = ("DB에 연결하지 못함 — DB가 꺼졌거나 바쁨. DB 파드 상태를 보세요", "Cannot reach the database (down or busy) — check the database pod")
_DB_SHAPE = ("DB 구조와 앱 버전이 안 맞음 — 배포 때 칸 추가(migrate)가 됐는지 보세요", "The app and the DB structure do not match — check the migrate job")
_AI_KEY = ("AI 키가 틀렸거나 권한이 없음 — ANTHROPIC_API_KEY를 보세요", "The AI key is wrong or not allowed — check ANTHROPIC_API_KEY")
_AI_NET = ("AI 회사 서버가 늦거나 연결이 안 됨 — 잠시 뒤 저절로 풀리는지 보세요", "The AI provider is slow or unreachable — see if it recovers by itself")
_AI_BAD = ("AI가 요청을 거절함 — 크레딧이 떨어졌거나 요청 형식이 틀림", "The AI provider rejected the request — out of credit, or a malformed request")
_AI_MANY = ("AI 사용 한도를 넘음 — 잠시 기다리거나 한도를 보세요", "AI rate limit reached — wait, or check the limit")
_ANALYSIS = ("분석 앱(analysis)이 답하지 않음 — 분석 앱 알림이 먼저 왔는지 보세요", "The analysis service did not answer — look for its own alert first")
_BUG = (
    "코드가 예상하지 못한 값을 만남 — 코드 고장일 가능성이 큼. 위 코드 위치부터 보세요",
    "Unexpected value — most likely a bug; start at the code location above",
)
CAUSES = {
    **dict.fromkeys(("PoolTimeout", "OperationalError"), _DB_DOWN),
    **dict.fromkeys(("FeatureNotSupported", "UndefinedColumn", "UndefinedTable"), _DB_SHAPE),
    **dict.fromkeys(("AuthenticationError", "PermissionDeniedError"), _AI_KEY),
    **dict.fromkeys(("APIConnectionError", "InternalServerError"), _AI_NET),
    "BadRequestError": _AI_BAD,
    "RateLimitError": _AI_MANY,
    "Unavailable": _ANALYSIS,
    **dict.fromkeys(("LookupError", "TypeError", "ValueError", "AttributeError", "ArithmeticError"), _BUG),
}
UNKNOWN = ("모름 — 정해 둔 목록에 없는 오류입니다", "Unknown — not in the known list")

_seen: dict[tuple[str, str, str], tuple[float, int]] = {}  # 마지막으로 보낸 때, 그 뒤 참은 횟수
_lock = threading.Lock()
_threads: list[threading.Thread] = []


def _post(url: str, text: str) -> None:
    body = json.dumps({"content": text, "allowed_mentions": {"parse": []}}).encode()
    # 디스코드는 파이썬 기본 User-Agent를 막는다
    req = urllib.request.Request(url, body, {"Content-Type": "application/json", "User-Agent": "jegap-alert"})
    urllib.request.urlopen(req, timeout=10).close()


def _send(url: str, text: str) -> None:
    try:
        _post(url, text)
    except Exception as e:  # noqa: BLE001 — 알림이 실패해도 서비스는 계속한다. 오류 글에는 웹훅 주소가 들어갈 수 있어 종류만
        print(f"알림 실패: {type(e).__name__}", flush=True)


def tell(service: str, route: str, exc: BaseException, shown: tuple[str, str], logged: bool = False) -> None:
    """shown = 방문자가 본 것 (한국어, 영어). logged = 서버 기록에 traceback이 남나 (AI 답 실패는 질문이 섞일 수 있어 안 남긴다)."""
    url = os.environ.get("DISCORD_WEBHOOK_URL")
    if not url or "KUBERNETES_SERVICE_HOST" not in os.environ:
        return
    frames = traceback.extract_tb(exc.__traceback__)
    own = [f for f in frames if "site-packages" not in f.filename] or frames
    where = f"{os.path.basename(own[-1].filename)}:{own[-1].lineno} {own[-1].name}" if own else "?"
    name = f"{type(exc).__module__}.{type(exc).__name__}".removeprefix("builtins.")
    key, now = (route, name, where), time.monotonic()
    with _lock:
        last, held = _seen.get(key, (None, 0))
        if last is not None and now - last < QUIET_S:
            _seen[key] = (last, held + 1)
            return
        _seen[key] = (now, 0)
    more = f"\n지난 알림 뒤 {held}번 더 있었음 / {held} more since the last alert" if held else ""
    cause = next((CAUSES[c.__name__] for c in type(exc).__mro__ if c.__name__ in CAUSES), UNKNOWN)
    log = f"\n자세한 기록 / Full log: `kubectl -n jegap logs deploy/{service} --since=1h`" if logged else ""
    text = (
        f"⚠️ **제값 오류 / JeGap error** ({service})\n"
        f"요청 / Request: `{route}`\n"
        f"오류 / Error: `{name}` — `{where}`\n"
        f"짐작되는 원인: {cause[0]}\nLikely cause: {cause[1]}\n"
        f"방문자가 본 것: {shown[0]}\nWhat the visitor saw: {shown[1]}{log}{more}"
    )
    t = threading.Thread(target=_send, args=(url, text), daemon=True)  # 응답을 늦추지 않는다
    _threads[:] = [x for x in _threads if x.is_alive()] + [t]
    t.start()


def wait() -> None:
    """시험용: 보내던 것이 끝날 때까지."""
    for t in list(_threads):
        t.join(10)


def install(app: FastAPI, service: str) -> None:
    """아무도 처리하지 않은 오류 → 500 응답 + 알림. 서버 기록(traceback)은 그대로 남는다."""

    @app.exception_handler(Exception)
    def failed(request: Request, exc: Exception) -> JSONResponse:
        path = getattr(request.scope.get("route"), "path", "?")
        tell(service, f"{request.method} {path}", exc, ("오류 화면 (500)", "an error page (500)"), logged=True)
        return JSONResponse({"detail": "잠시 문제가 생겼습니다. 다시 시도해 주세요."}, 500)
