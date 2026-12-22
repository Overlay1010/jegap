#!/usr/bin/env bash
# 백업 → 클러스터를 통째로 지움 → 새로 만듦 → 복구. PC 예행 클러스터에서만 쓴다. 사용: backup.sh <이미지 태그>
set -uo pipefail
export MSYS_NO_PATHCONV=1
. "$(dirname "$0")/../scripts/local-only.sh"
TAG=${1:?태그}; D=$(cd "$(dirname "$0")/.." && pwd); B=$(mktemp -d); trap 'rm -rf "$B"' EXIT; fail=0
ok() { echo "  통과  $1"; }; bad() { echo "  실패  $1"; fail=1; }
eq() { [ "$2" = "$3" ] && ok "$1" || bad "$1 — '$2' ≠ '$3'"; }
sql() { kubectl -n jegap exec postgres-0 -- psql -U jegap -d jegap -Atc "$1" | tr -d '\r'; }
U=http://127.0.0.1:8088
judge() { curl -s -o /dev/null -w '%{http_code}' -X POST $U/api/judgments -H 'content-type: application/json' -d "{\"complex_id\":\"11710-8865\",\"area\":85,\"floor\":18,\"asking_price\":$1,\"session_id\":\"backup-test-000000\"}"; }
eq "가격 비교 기록 1건 남기기" "$(judge 300000)" 200
sql "insert into ai.usage_daily (day,key,count) values (current_date,'ip:test',1) on conflict do nothing" >/dev/null
BACKUP_TO=$B bash "$D/scripts/backup.sh" || bad "백업 실행"
f=$(ls "$B"/daily/*.dump 2>/dev/null); [ -n "$f" ] && ok "파일이 생김" || { bad "파일이 없음"; exit 1; }
inside() { kubectl -n jegap exec -i postgres-0 -- sh -c 'cat > /tmp/b; pg_restore -l /tmp/b; rm /tmp/b' < "$1" | grep -c "TABLE DATA serving $2 "; }
eq "매일 백업에 가격 비교 기록이 있음" "$(inside "$f" judgment_events)" 1
m=$(ls "$B"/monthly/*.dump 2>/dev/null)   # 1일이 아니어도 이달 것이 있어야 한다 (1일에 서버가 꺼져 있을 수 있다)
eq "매달 백업: 단지는 있고 가격 비교 기록은 없음(12개월 보관 약속)" "$(inside "$m" complex) $(inside "$m" judgment_events)" "1 0"
eq "IP 값 표는 백업에서 뺌" "$(kubectl -n jegap exec -i postgres-0 -- sh -c 'cat > /tmp/b; pg_restore -l /tmp/b; rm /tmp/b' < "$f" | grep -c 'TABLE DATA ai usage_daily ')" 0
n=$(sql "select count(*) from serving.judgment_events"); s=$(date +%s)
docker rm -f -v jegap-k3s >/dev/null; bash "$D/scripts/local-up.sh" "$TAG" >/dev/null 2>&1; bash "$D/scripts/db-load.sh" "$f" || bad "복구 실행"
kubectl -n jegap rollout status deploy/analysis --timeout=120s >/dev/null || bad "분석 서비스가 안 뜸"
echo "  빈 서버에서 다시 열리기까지 $(( $(date +%s)-s ))초 (클러스터 만들기 포함)"
eq "가격 비교 기록이 그대로" "$(sql 'select count(*) from serving.judgment_events')" "$n"
eq "IP 값은 백업에 없음" "$(sql "select count(*) from ai.usage_daily where key like 'ip:%'")" 0
eq "복구한 뒤 새 기록도 쌓임(번호 이어짐)" "$(judge 310000) $(sql 'select count(*) from serving.judgment_events')" "200 $((n+1))"
bash "$D/tests/cluster.sh" $U || fail=1
[ $fail = 0 ] && echo "모두 통과" || { echo "실패 있음"; exit 1; }
