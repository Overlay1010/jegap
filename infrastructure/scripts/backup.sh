#!/usr/bin/env bash
# 전체 DB 백업 (사용자 기록 포함). 서버에서 매일 04:00 KST (systemd). 사용: BACKUP_TO=<s3://버킷 또는 폴더> backup.sh
# daily/는 하루 하나. monthly/는 달마다 하나를 매일 덮어쓴다(1일에 서버가 꺼져 있어도 그 달 것이 있게) —
# 가격 비교 기록은 뺀다 (12개월 보관이라 했는데 백업 12개월이 더해지지 않게). 오래된 것은 버킷 수명 규칙이 지운다 (daily 7일 · monthly 365일)
set -euo pipefail
: "${BACKUP_TO:?BACKUP_TO}"
day=$(TZ=Asia/Seoul date +%F); F=$(mktemp); trap 'rm -f "$F"' EXIT
put() { case "$BACKUP_TO" in s3://*) aws s3 cp --only-show-errors "$F" "$BACKUP_TO/$1";; *) mkdir -p "$BACKUP_TO/$(dirname "$1")"; cp "$F" "$BACKUP_TO/$1";; esac; }
pg() { kubectl -n jegap exec postgres-0 -- "$@"; }
# IP로 만든 하루 한도 값은 여기서 지운다 → 하루 넘게 남지 않는다 (개인정보 안내). 백업에서는 그 표를 통째로 뺀다 —
# 지우고 내보내는 사이에 온 요청도 안 들어가게. 되살리면 그날의 AI 한도를 처음부터 다시 센다
pg psql -U jegap -d jegap -qc "DELETE FROM ai.usage_daily WHERE key LIKE 'ip:%'"
save() {   # save <올릴 경로> [pg_dump 옵션]
  pg pg_dump -U jegap -d jegap -Fc --exclude-table-data=ai.usage_daily "${@:2}" > "$F"
  [ "$(stat -c %s "$F")" -gt 1000000 ] || { echo "백업이 너무 작습니다 — 올리지 않습니다" >&2; exit 1; }
  put "$1"
}
save "daily/jegap-$day.dump"
save "monthly/jegap-${day:0:7}.dump" --exclude-table-data=serving.judgment_events
echo "백업함: daily/jegap-$day.dump $(stat -c %s "$F") 바이트"
