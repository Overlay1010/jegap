#!/usr/bin/env bash
# 이미지 시험. 사용: images.sh <태그> [이미지 앞부분]
#   DB까지: 로컬 compose DB(서빙 표가 채워져 있어야 함)와 저장소 루트 .env가 필요. NO_DB=1이면 DB 없이 되는 것만 (CI)
# AI · 카카오 · ODsay 키는 넣지 않는다 → 유료 호출 0
set -uo pipefail
export MSYS_NO_PATHCONV=1
TAG=${1:?태그}; PRE=${2:-jegap-}; NET=${JEGAP_TEST_NET:-infrastructure_default}
ROOT=$(cd "$(dirname "$0")/../.." && pwd)
fail=0
ok()  { echo "  통과  $1"; }
bad() { echo "  실패  $1"; fail=1; }
has() { case "$2" in *"$3"*) ok "$1";; *) bad "$1 — 받은 값: ${2:0:200}";; esac; }
eq()  { [ "$2" = "$3" ] && ok "$1" || bad "$1 — '$2' ≠ '$3'"; }

echo "이미지 속"
for s in analysis ai web; do
  img=$PRE$s:$TAG
  [ "$(docker run --rm --entrypoint id "$img" -u 2>/dev/null || echo 0)" != 0 ] && ok "$s: root 아님" || bad "$s: root이거나 이미지가 없음"
  eq "$s: .env · data · 테스트 없음" "$(docker run --rm --entrypoint sh "$img" -c 'find /srv -not -path "*/.venv/*" \( -name ".env*" -o -name data -o -name tests -o -name eval \) | wc -l' 2>/dev/null)" 0
done
[ "$(docker run --rm --entrypoint id "${PRE}pipeline:$TAG" -u 2>/dev/null || echo 0)" != 0 ] && ok "pipeline: root 아님" || bad "pipeline: root이거나 이미지가 없음"
eq "pipeline: .env 없음" "$(docker run --rm "${PRE}pipeline:$TAG" sh -c 'find /srv -not -path "*/.venv/*" -name ".env*" | wc -l' 2>/dev/null)" 0
has "pipeline: 계산 도구 · 한국 시간" "$(docker run --rm "${PRE}pipeline:$TAG" python -c 'import time, lightgbm; from jegap_pipeline import refresh; print(time.strftime("%z"))' 2>&1)" "+0900"
eq "analysis: lightgbm · pandas 없음" "$(docker run --rm --entrypoint python "${PRE}analysis:$TAG" -c 'import importlib.util as u; print([m for m in ("lightgbm","pandas","sklearn") if u.find_spec(m)])' 2>/dev/null)" "[]"
has "ai: 설정 파일을 읽음" "$(docker run --rm --entrypoint python "${PRE}ai:$TAG" -c 'from jegap_ai import config; print(config.load().model, config.prompt_version("newlywed"))' 2>&1)" "claude-haiku-5-5 "

echo "웹"
trap 'docker rm -f t-web >/dev/null 2>&1' EXIT
docker run -d --name t-web -p 127.0.0.1:18080:8080 "${PRE}web:$TAG" >/dev/null
W=http://127.0.0.1:18080
curl -s --retry 20 --retry-all-errors --retry-delay 1 -o /dev/null $W/
code() { curl -s -o /dev/null -w '%{http_code}' "$W$1"; }
head_() { curl -sI -H 'Accept-Encoding: gzip' "$W$1" | tr -d '\r' | tr 'A-Z' 'a-z'; }
eq "첫 화면 200" "$(code /)" 200
eq "구 경계 200" "$(code /boundary/seoul_gu.geojson)" 200
eq "동 경계 200" "$(code /boundary/seoul_dong.geojson)" 200
eq "없는 파일 404" "$(code /assets/none.js)" 404
js=$(curl -s $W/ | grep -oE '/assets/[^"]+\.js' | head -1)
has "첫 화면은 매번 새로 확인" "$(head_ /)" "cache-control: no-cache"
has "자바스크립트는 1년 보관" "$(head_ "$js")" "max-age=31536000"
has "자바스크립트 압축" "$(head_ "$js")" "content-encoding: gzip"
eq "지도 키가 비어 있지 않음" "$(docker run --rm --entrypoint sh "${PRE}web:$TAG" -c 'cat /etc/nginx/map-key-length' 2>/dev/null | grep -cE '^[1-9]')" 1
eq "웹 접속 기록 없음" "$(docker logs t-web 2>&1 | grep -c 'GET /')" 0

if [ "${NO_DB:-0}" != 1 ]; then
  echo "DB에 붙여서"
  envf=$(mktemp); trap 'docker rm -f t-web t-analysis t-ai >/dev/null 2>&1; rm -f "$envf"' EXIT
  . "$ROOT/infrastructure/scripts/env.sh"; val() { env_val "$ROOT/.env" "$1"; }
  { echo "JEGAP_API_DB=host=postgres dbname=jegap user=jegap_api password=$(val JEGAP_API_DB_PASSWORD)"
    echo "JEGAP_AI_DB=host=postgres dbname=jegap user=jegap_ai password=$(val JEGAP_AI_DB_PASSWORD)"
    echo "JEGAP_AI_IP_SALT=image-test"; echo "JEGAP_ANALYSIS_URL=http://t-analysis:8000"; } >"$envf"
  hostenv=$envf; command -v cygpath >/dev/null && hostenv=$(cygpath -w "$envf")
  docker run -d --name t-analysis --network "$NET" --env-file "$hostenv" -p 127.0.0.1:18000:8000 "${PRE}analysis:$TAG" >/dev/null
  docker run -d --name t-ai --network "$NET" --env-file "$hostenv" -p 127.0.0.1:18001:8001 "${PRE}ai:$TAG" >/dev/null
  curl -s --retry 20 --retry-all-errors --retry-delay 1 -o /dev/null http://127.0.0.1:18000/api/meta
  curl -s --retry 20 --retry-connrefused --retry-delay 1 -o /dev/null http://127.0.0.1:18001/docs
  has "analysis: /api/meta" "$(curl -s http://127.0.0.1:18000/api/meta)" '"base_date":"20'
  ask() { curl -s -X POST http://127.0.0.1:18001/api/ai/answer -H 'content-type: application/json' -d "{\"complex_id\":\"11710-8865\",\"area\":85,\"floor\":18,\"question\":\"$1\"}"; }
  has "ai: 왜 이 가격(서버 문장)" "$(ask why_price)" '"text":"계산에 쓴 마지막 거래는'
  has "ai: 신혼부부(서버 문장, AI 키 없이)" "$(ask newlywed)" '"text":"신혼부부라면 이런 점이 맞습니다'
  eq "접속 기록 없음" "$(docker logs t-analysis 2>&1 | grep -c '/api/'; docker logs t-ai 2>&1 | grep -c '/api/')" "$(printf '0\n0')"
fi
[ $fail = 0 ] && echo "모두 통과" || { echo "실패 있음"; exit 1; }
