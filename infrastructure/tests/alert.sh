#!/usr/bin/env bash
# 알림 글이 그대로 도착하는지 (한글 · 따옴표 · 역슬래시). 가짜 디스코드를 이 PC에 띄운다 (0원, 실제로 보내지 않음)
set -uo pipefail
T=$(mktemp -d); PORT=18099; MSG='제값 "시험" \ 100% — 끝'
python - "$PORT" > "$T/got" 2>/dev/null <<'P' &
import sys
from http.server import BaseHTTPRequestHandler, HTTPServer
class H(BaseHTTPRequestHandler):
    def do_POST(s):
        sys.stdout.buffer.write(s.rfile.read(int(s.headers["Content-Length"]))); sys.stdout.flush(); s.send_response(204); s.end_headers()
HTTPServer(("127.0.0.1", int(sys.argv[1])), H).handle_request()
P
sleep 2; DISCORD_WEBHOOK_URL="http://127.0.0.1:$PORT/x" bash "$(dirname "$0")/../scripts/alert.sh" "$MSG"; wait
grep -qF -- "$MSG" "$T/got" && echo "모두 통과" || { echo "실패: 글이 바뀌어 도착함"; exit 1; }
