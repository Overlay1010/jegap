#!/usr/bin/env bash
# IP별 요청 한도: 넘기면 429, 다른 사람과 화면 파일은 그대로, 빠른 정상 사용은 안 걸림. PC 예행 클러스터에서만 쓴다 (0원)
set -uo pipefail
export MSYS_NO_PATHCONV=1
. "$(dirname "$0")/../scripts/local-only.sh"
fail=0; ok() { echo "  통과  $1"; }; bad() { echo "  실패  $1"; fail=1; }
eq() { [ "$2" = "$3" ] && ok "$1" || bad "$1 — '$2' ≠ '$3'"; }
trap 'docker rm -f t-r1 t-r2 t-r3 >/dev/null 2>&1' EXIT
for c in t-r1 t-r2 t-r3; do docker run -d --name $c --network jegap-k3s --entrypoint sleep curlimages/curl:latest 600 >/dev/null; done
# 응답 코드마다 몇 번인지: codes <컨테이너> <요청 수> <경로>
codes() { docker exec "$1" curl -s -o /dev/null -w '%{http_code}\n' "http://jegap-k3s$3?n=[1-$2]" | sort | uniq -c | awk '{printf "%s:%s ",$2,$1}'; }
c=$(codes t-r1 400 /api/meta); case "$c" in *429:*) ok "한 사람이 400번 몰아치면 막힘 ($c)";; *) bad "안 막힘 ($c)";; esac
eq "막힌 사람도 화면 파일은 받음" "$(codes t-r1 100 /)" "200:100 "
eq "다른 사람은 그대로" "$(codes t-r2 5 /api/meta)" "200:5 "
# 아주 빠른 정상 사용: 5초마다 단지 하나 (검색 2 + 단지 4 + 비교 · 답 2 = 8번)를 1분
b=0; for _ in $(seq 1 12); do case "$(codes t-r3 8 /api/meta)" in "200:8 ") ;; *) b=$((b+1));; esac; sleep 4; done
eq "5초마다 단지를 바꿔 보는 사람은 안 걸림" "$b" 0
[ $fail = 0 ] && echo "모두 통과" || { echo "실패 있음"; exit 1; }
