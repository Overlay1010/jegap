#!/usr/bin/env bash
# db-dump.sh · backup.sh 파일을 빈 DB에 넣는다 (지금 kubectl이 보는 클러스터). 이미 데이터가 있으면 멈춘다. 중간에 실패해도 그대로 다시 실행하면 된다
# 사용: db-load.sh <파일>
# 데이터가 망가진 서버를 되살릴 때: 먼저 backup.sh로 지금 것을 남기고, 확인받은 뒤 psql에서
#   DROP SCHEMA serving, ai CASCADE;   ← 되돌릴 수 없다
# 를 실행하고 이 스크립트를 돌린다
set -euo pipefail
export MSYS_NO_PATHCONV=1
F=${1:?파일}
[ "$(head -c 5 "$F")" = PGDMP ] || { echo "백업 파일이 아닙니다: $F" >&2; exit 1; }
psql_() { kubectl -n jegap exec -i postgres-0 -- psql -U jegap -d jegap -v ON_ERROR_STOP=1 -qAt; }
empty=$(echo "select to_regclass('serving.serving_current') is null" | psql_ | tr -d '\r')   # 접속이 안 되면 여기서 멈춘다
[ "$empty" = t ] || { echo "이미 데이터가 있습니다 — 덮어쓰지 않습니다" >&2; exit 1; }
# 내보낸 파일에는 계정이 없다(권한만 있다) → 먼저 만든다. 비밀번호는 표준 입력으로만 넘기고, 문장이 실패해도 DB 로그에 남지 않게 한다
secret() { kubectl -n jegap get secret jegap-secrets -o "jsonpath={.data.$1}" | base64 -d; }
role() { echo "SELECT 'CREATE ROLE $1 LOGIN' WHERE NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = '$1') \\gexec"; echo "ALTER ROLE $1 PASSWORD '$(secret "$2")';"; }
{ echo "SET log_min_error_statement = panic;"; role jegap_api JEGAP_API_DB_PASSWORD; role jegap_ai JEGAP_AI_DB_PASSWORD; } | psql_
kubectl -n jegap exec -i postgres-0 -- pg_restore -U jegap -d jegap --exit-on-error --single-transaction < "$F"
{ echo "SET client_min_messages = warning;"; cat "$(dirname "$0")/../../backend/pipeline/jegap_pipeline/schema.sql"; } | psql_   # 옛 백업이면 그 뒤에 생긴 칸이 없다
echo "ANALYZE" | psql_
echo "넣음: $(echo 'select version, base_date from serving.serving_current' | psql_)"
