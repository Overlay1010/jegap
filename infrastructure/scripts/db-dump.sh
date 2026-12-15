#!/usr/bin/env bash
# 로컬 서빙 DB를 파일로. 로컬에서 시험하며 쌓인 사용자 기록 · AI 기록의 내용은 뺀다 (표 구조는 넣는다). 사용: db-dump.sh <파일>
set -euo pipefail
F=${1:?파일}
docker exec infrastructure-postgres-1 pg_dump -U jegap -d jegap -Fc \
  --exclude-table-data='ai.*' --exclude-table-data='serving.judgment_events' --exclude-table-data='serving.events_daily' > "$F"
echo "내보냄: $(stat -c %s "$F") 바이트"
