#!/usr/bin/env bash
# 디스코드로 한 줄 보내기. 사용: DISCORD_WEBHOOK_URL=… alert.sh "<글>" (서버의 백업 실패 · GitHub의 가동 확인이 함께 씀)
# 주소를 아는 사람은 누구나 그 채널에 글을 쓸 수 있다 → 명령 인자 · 로그에 남지 않게 표준 입력으로 넘긴다
set -euo pipefail
: "${DISCORD_WEBHOOK_URL:?DISCORD_WEBHOOK_URL}"
# 글도 표준 입력으로 — 윈도우 curl은 명령 인자의 한글을 CP949로 바꿔 보낸다
msg=${1:?글}; msg=${msg//\\/\\\\}; msg=${msg//\"/\\\"}
printf 'url = "%s"\nform-string = "content=%s"\n' "$DISCORD_WEBHOOK_URL" "$msg" | curl -fsS -m 15 --retry 3 -o /dev/null -K -
