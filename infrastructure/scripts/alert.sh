#!/usr/bin/env bash
# 디스코드로 한 줄 보내기. 사용: DISCORD_WEBHOOK_URL=… alert.sh "<글>" (서버의 백업 실패 · GitHub의 가동 확인이 함께 씀)
# 주소를 아는 사람은 누구나 그 채널에 글을 쓸 수 있다 → 명령 인자 · 로그에 남지 않게 표준 입력으로 넘긴다
set -euo pipefail
: "${DISCORD_WEBHOOK_URL:?DISCORD_WEBHOOK_URL}"
printf 'url = "%s"\n' "$DISCORD_WEBHOOK_URL" | curl -fsS -m 15 --retry 3 -o /dev/null -K - --form-string "content=$1"
