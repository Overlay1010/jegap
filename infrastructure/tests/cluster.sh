#!/usr/bin/env bash
# 켜진 서비스 시험 (유료 호출 0). 사용: cluster.sh <주소> — 예: http://127.0.0.1:8088
# RESTART=1이면 (잠깐 끊긴다) 파드를 모두 지우고 다시 떠도 같은지까지 본다 (지금 kubectl이 보는 클러스터의 jegap)
set -uo pipefail
U=${1:?주소}; fail=0
ok() { echo "  통과  $1"; }; bad() { echo "  실패  $1"; fail=1; }
eq() { [ "$2" = "$3" ] && ok "$1" || bad "$1 — '${2:0:160}' ≠ '$3'"; }
has() { case "$2" in *"$3"*) ok "$1";; *) bad "$1 — 받은 값: ${2:0:200}";; esac; }
code() { curl -s -m 10 -o /dev/null -w '%{http_code}' "$U$1"; }
why() { curl -s -m 10 -X POST "$U/api/ai/answer" -H 'content-type: application/json' -d '{"complex_id":"11710-8865","area":85,"floor":18,"question":"why_price"}'; }
eq "첫 화면" "$(code /)" 200
meta=$(curl -s -m 10 "$U/api/meta"); has "분석 API 기준일" "$meta" '"base_date":"2026-12-04"'
has "지도 자료" "$(curl -s -m 20 "$U/api/map?kind=apartment" | head -c 400)" '"base_date":"2026-12-04"'
has "왜 이 가격(서버 문장)" "$(why)" '"text":"계산에 쓴 마지막 거래는'
has "신혼부부(서버 문장)" "$(curl -s -m 10 -X POST "$U/api/ai/answer" -H 'content-type: application/json' -d '{"complex_id":"11710-8865","area":85,"floor":18,"question":"newlywed"}')" '"text":"신혼부부라면 이런 점이 맞습니다'
eq "API 문서가 밖에 안 보임" "$(code /docs) $(code /openapi.json)" "404 404"
if [ "${RESTART:-0}" = 1 ]; then
  kubectl -n jegap delete pod --all --wait=true >/dev/null
  for _ in $(seq 1 60); do [ "$(curl -s -m 5 "$U/api/meta")" = "$meta" ] && break; sleep 2; done
  eq "파드를 모두 지운 뒤에도 같은 데이터" "$(curl -s -m 5 "$U/api/meta")" "$meta"
  kubectl -n jegap rollout status deploy/ai --timeout=60s >/dev/null; has "다시 뜬 뒤 왜 이 가격" "$(why)" "계산에 쓴 마지막 거래는"
fi
[ $fail = 0 ] && echo "모두 통과" || { echo "실패 있음"; exit 1; }
