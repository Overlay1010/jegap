#!/usr/bin/env bash
# 데이터 옮기기 시험: 로컬 compose DB → 지금 kubectl이 보는 클러스터. 사용: db_load.sh (클러스터 DB가 비어 있어야 함)
set -uo pipefail
export MSYS_NO_PATHCONV=1
. "$(dirname "$0")/../scripts/local-only.sh"
D=$(cd "$(dirname "$0")/.." && pwd); fail=0; F=$(mktemp); trap 'rm -f "$F"' EXIT
ok() { echo "  통과  $1"; }; bad() { echo "  실패  $1"; fail=1; }
eq() { [ "$2" = "$3" ] && ok "$1" || bad "$1 — '${2:0:200}' ≠ '$3'"; }
COUNTS="select string_agg(t||'='||(xpath('/row/c/text()', query_to_xml('select count(*) c from '||t, true, true, '')))[1]::text, ' ' order by t) from (select schemaname||'.'||tablename t from pg_tables where schemaname='serving' and tablename not in ('judgment_events','events_daily')) x"
src() { docker exec infrastructure-postgres-1 psql -U jegap -d jegap -Atc "$1"; }
dst() { kubectl -n jegap exec postgres-0 -- psql -U jegap -d jegap -Atc "$1" 2>&1; }
# 서비스가 실제로 쓰는 접속 정보로, 되돌리는 트랜잭션 안에서
as() { kubectl -n jegap exec "deploy/$1" -- python -c "
import os, psycopg
try:
    with psycopg.connect(os.environ['$2']) as c:
        c.execute('''$3'''); c.rollback(); print('됨')
except psycopg.errors.InsufficientPrivilege: print('거부')
except Exception as e: print(type(e).__name__)" 2>/dev/null | tr -d '\r'; }
load() { bash "$D/scripts/db-load.sh" "$1" >/dev/null 2>&1; }
bash "$D/scripts/db-dump.sh" "$F" || bad "내보내기 실행"
load /none.dump && bad "없는 파일인데 성공" || ok "없는 파일이면 멈춤"
head -c 2000000 "$F" > "$F.cut"; load "$F.cut" && bad "잘린 파일인데 성공" || ok "잘린 파일이면 멈춤"; rm -f "$F.cut"
load "$F" && ok "실패한 뒤 바른 파일로 다시 넣기" || bad "실패한 뒤 바른 파일로 다시 넣기"
dst 'drop schema serving, ai cascade' >/dev/null; load "$F" && ok "망가진 데이터를 지우고 다시 넣기" || bad "망가진 데이터를 지우고 다시 넣기"
pw=$(kubectl -n jegap get secret jegap-secrets -o 'jsonpath={.data.JEGAP_API_DB_PASSWORD}' | base64 -d)
eq "DB 로그에 비밀번호 없음" "$(kubectl -n jegap logs postgres-0 | grep -cF "$pw")" 0
eq "표마다 행 수가 같음" "$(dst "$COUNTS")" "$(src "$COUNTS")"
eq "시험 기록은 옮기지 않음" "$(dst 'select (select count(*) from serving.judgment_events)+(select count(*) from serving.events_daily)+(select count(*) from ai.call)+(select count(*) from ai.answer)+(select count(*) from ai.usage_daily)')" 0
E1="insert into serving.judgment_events (hour,session_id,complex_id,area_m2,floor,asking_price,fair_price,range_low,range_high,judgment,reference_reason,version,base_date) values (now(),'t','t',1,1,1,1,1,1,'t','','t',now())"
eq "분석 계정: 읽기" "$(as analysis JEGAP_API_DB 'select 1 from serving.complex limit 1')" 됨
eq "분석 계정: 가격 비교 기록 쓰기" "$(as analysis JEGAP_API_DB "$E1")" 됨
eq "분석 계정: 단지 표 쓰기" "$(as analysis JEGAP_API_DB 'delete from serving.complex')" 거부
eq "AI 계정: 호출 기록 쓰기" "$(as ai JEGAP_AI_DB "insert into ai.usage_daily (day,key) values (now(),'t')")" 됨
eq "AI 계정: 답 쓰기(번호 만들기)" "$(as ai JEGAP_AI_DB "select nextval('ai.answer_answer_id_seq')")" 됨
eq "AI 계정: 서빙 표 읽기" "$(as ai JEGAP_AI_DB 'select 1 from serving.complex limit 1')" 거부
bash "$D/scripts/db-load.sh" "$F" >/dev/null 2>&1 && bad "데이터가 있으면 멈춤" || ok "데이터가 있으면 멈춤"
[ $fail = 0 ] && echo "모두 통과" || { echo "실패 있음"; exit 1; }
