#!/usr/bin/env bash
# 서버용 비밀값 파일 .env.prod 만들기 (Git에 안 들어감). DB 비밀번호 · 솔트는 새로 만들고 외부 키는 .env에서 옮긴다
# 이미 있으면 멈춘다 — DB 비밀번호가 바뀌면 서버 DB에 못 들어간다
set -euo pipefail
cd "$(dirname "$0")/../.."
. infrastructure/scripts/env.sh
[ ! -e .env.prod ] || { echo ".env.prod가 이미 있습니다" >&2; exit 1; }
umask 077
{ for k in JEGAP_DB_PASSWORD JEGAP_API_DB_PASSWORD JEGAP_AI_DB_PASSWORD JEGAP_AI_IP_SALT; do echo "$k=$(head -c 24 /dev/urandom | od -An -tx1 | tr -d ' \n')"; done
  for k in ANTHROPIC_API_KEY LANGFUSE_PUBLIC_KEY LANGFUSE_SECRET_KEY LANGFUSE_BASE_URL KAKAO_REST_API_KEY ODSAY_API_KEY DISCORD_WEBHOOK_URL; do echo "$k=$(env_val .env "$k")"; done; } > .env.prod
echo "만듦: .env.prod"; for k in $(sed -n 's/=$//p' .env.prod); do echo "비어 있음: $k"; done
