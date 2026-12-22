#!/usr/bin/env bash
# 서버용 비밀값 파일 .env.prod 만들기 (Git에 안 들어감). DB 비밀번호 · 솔트는 새로 만들고 외부 키는 .env에서 옮긴다
# 이미 있으면 있는 값은 그대로 두고 빠진 외부 키만 더한다 — DB 비밀번호가 바뀌면 서버 DB에 못 들어간다
set -euo pipefail
cd "$(dirname "$0")/../.."
. infrastructure/scripts/env.sh
umask 077
[ -e .env.prod ] || for k in JEGAP_DB_PASSWORD JEGAP_API_DB_PASSWORD JEGAP_AI_DB_PASSWORD JEGAP_AI_IP_SALT; do echo "$k=$(head -c 24 /dev/urandom | od -An -tx1 | tr -d ' \n')"; done > .env.prod
for k in ANTHROPIC_API_KEY LANGFUSE_PUBLIC_KEY LANGFUSE_SECRET_KEY LANGFUSE_BASE_URL KAKAO_REST_API_KEY ODSAY_API_KEY \
  DATA_GO_KR_API_KEY MOLIT_RENT_API_KEY KSKILL_BOK_ECOS_API_KEY KSKILL_KOSIS_API_KEY RONE_API_KEY SEOUL_API_KEY DISCORD_WEBHOOK_URL; do
  grep -q "^$k=" .env.prod || { echo "$k=$(env_val .env "$k")" >> .env.prod; echo "더함: $k"; }
done
for k in $(sed -n 's/=$//p' .env.prod); do echo "비어 있음: $k"; done
