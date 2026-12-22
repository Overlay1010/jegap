#!/usr/bin/env bash
# 사용자마다 IP를 따로 세는지 · 헤더로 속일 수 없는지 · 로그에 IP와 단지가 안 남는지 (PC 예행 클러스터).
# 통근 요청은 외부 API를 부르기 전에 횟수를 센다 — 카카오 · ODsay 키가 없는 클러스터에서만 쓴다 (0원)
set -uo pipefail
export MSYS_NO_PATHCONV=1
. "$(dirname "$0")/../scripts/local-only.sh"
fail=0; ok() { echo "  통과  $1"; }; bad() { echo "  실패  $1"; fail=1; }
eq() { [ "$2" = "$3" ] && ok "$1" || bad "$1 — '$2' ≠ '$3'"; }
sql() { kubectl -n jegap exec postgres-0 -- psql -U jegap -d jegap -Atc "$1" | tr -d '\r'; }
keys() { sql "select count(*)||'명 '||coalesce(sum(count),0)||'번' from ai.usage_daily where key like 'ip:%'"; }
CID=11710-8865
ask() { docker exec "$1" curl -s -m 20 -X POST http://jegap-k3s/api/ai/commute -H 'content-type: application/json' "${@:2}" -d "{\"complex_id\":\"$CID\",\"place\":\"x\"}" >/dev/null; }
trap 'docker rm -f t-c1 t-c2 >/dev/null 2>&1' EXIT
for c in t-c1 t-c2; do docker run -d --name $c --network jegap-k3s --entrypoint sleep curlimages/curl:latest 600 >/dev/null; done
sql "delete from ai.usage_daily where key like 'ip:%'" >/dev/null
since=$(date -u +%Y-%m-%dT%H:%M:%SZ)
ask t-c1; ask t-c1; eq "한 사람이 2번" "$(keys)" "1명 2번"
ask t-c2; eq "다른 사람은 따로" "$(keys)" "2명 3번"
for i in 1 2 3; do ask t-c1 -H "X-Forwarded-For: 1.2.3.$i" -H "X-Real-Ip: 1.2.3.$i" -H "Forwarded: for=1.2.3.$i"; done
eq "헤더를 꾸며도 같은 사람" "$(keys)" "2명 6번"
docker exec t-c1 curl -s -o /dev/null "http://jegap-k3s/api/complexes/$CID"; docker exec t-c1 curl -s -o /dev/null http://jegap-k3s/none-such-file
sleep 2; ips=$(docker inspect -f '{{range .NetworkSettings.Networks}}{{.IPAddress}}{{end}}' t-c1 t-c2 | paste -sd'|' | sed 's/\./\\./g')
logs=$(for x in jegap/deploy/ai jegap/deploy/analysis jegap/deploy/web jegap/statefulset/postgres kube-system/deploy/traefik; do kubectl -n "${x%%/*}" logs "${x#*/}" --all-containers --since-time="$since" 2>/dev/null; done)
eq "로그에 사용자 IP · 단지 번호 없음" "$(printf %s "$logs" | grep -cE "($ips)|$CID|1\.2\.3\.[123]")" 0
sql "delete from ai.usage_daily where key like 'ip:%'" >/dev/null
[ $fail = 0 ] && echo "모두 통과" || { echo "실패 있음"; exit 1; }
