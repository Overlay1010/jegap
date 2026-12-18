#!/usr/bin/env bash
# env 파일 → 쿠버네티스 비밀값 jegap-secrets. 값은 화면 · 명령 인자에 나오지 않는다 (표준 입력으로만 넘김).
# 사용: secrets.sh <env 파일> [네임스페이스]. 빠진 이름이 있으면 멈춘다 (PC 예행에서 외부 키를 일부러 뺄 때만 ALLOW_MISSING=1)
set -euo pipefail
F=${1:?env 파일}; NS=${2:-jegap}
. "$(dirname "$0")/env.sh"
NEED="JEGAP_DB_PASSWORD JEGAP_API_DB_PASSWORD JEGAP_AI_DB_PASSWORD JEGAP_AI_IP_SALT"
EXT="ANTHROPIC_API_KEY LANGFUSE_PUBLIC_KEY LANGFUSE_SECRET_KEY LANGFUSE_BASE_URL KAKAO_REST_API_KEY ODSAY_API_KEY
  DATA_GO_KR_API_KEY MOLIT_RENT_API_KEY KSKILL_BOK_ECOS_API_KEY KSKILL_KOSIS_API_KEY RONE_API_KEY SEOUL_API_KEY DISCORD_WEBHOOK_URL"   # 둘째 줄은 집값 자동 갱신
miss=""; body=""
add() { body+="  $1: $(printf %s "$2" | base64 | tr -d '\r\n')"$'\n'; }
for k in $NEED $EXT; do
  v=$(env_val "$F" "$k")
  if [ -n "$v" ]; then add "$k" "$v"; else
    case " $NEED " in *" $k "*) echo "필수 값이 없습니다: $k" >&2; exit 1;; esac
    miss+=" $k"
  fi
done
[ -z "$miss" ] || [ "${ALLOW_MISSING:-0}" = 1 ] || { echo "빠진 이름:$miss" >&2; exit 1; }
for p in JEGAP_API_DB_PASSWORD JEGAP_AI_DB_PASSWORD; do   # 접속 문자열에 그대로 들어간다
  [[ "$(env_val "$F" $p)" =~ ^[A-Za-z0-9_-]+$ ]] || { echo "$p는 영문 · 숫자 · - · _만 쓸 수 있습니다" >&2; exit 1; }
done
add JEGAP_API_DB "host=postgres dbname=jegap user=jegap_api password=$(env_val "$F" JEGAP_API_DB_PASSWORD)"
add JEGAP_AI_DB "host=postgres dbname=jegap user=jegap_ai password=$(env_val "$F" JEGAP_AI_DB_PASSWORD)"
kubectl get namespace "$NS" >/dev/null 2>&1 || kubectl create namespace "$NS"
printf 'apiVersion: v1\nkind: Secret\nmetadata: { name: jegap-secrets, namespace: %s }\ndata:\n%s' "$NS" "$body" | kubectl apply -f -
[ -z "$miss" ] || echo "넣지 않은 이름:$miss"
