#!/usr/bin/env bash
# PC에서: 새 서버에 파일을 보내고 설치한다. 여러 번 돌려도 된다
# 사용: server-up.sh <ubuntu@주소> <백업할 곳 s3://버킷> <env 파일>    SSH 옵션은 SSH_OPTS (예: "-i ~/.ssh/jegap")
set -euo pipefail
export MSYS_NO_PATHCONV=1
H=${1:?ubuntu@주소}; TO=${2:?s3://버킷}; F=$(realpath "${3:?env 파일}")
cd "$(dirname "$0")/.."
. scripts/env.sh
read -ra S <<< "${SSH_OPTS:-} -o StrictHostKeyChecking=accept-new"
hook=$(env_val "$F" DISCORD_WEBHOOK_URL); [ -n "$hook" ] || { echo "DISCORD_WEBHOOK_URL이 없습니다 — 백업 실패를 알릴 수 없습니다" >&2; exit 1; }
tar -cf - scripts k3s systemd | ssh "${S[@]}" "$H" 'sudo mkdir -p /opt/jegap && sudo tar -C /opt/jegap --no-same-owner -xf -'
printf 'DISCORD_WEBHOOK_URL=%s\n' "$hook" | ssh "${S[@]}" "$H" 'sudo install -D -m 600 /dev/stdin /etc/jegap/alert.env'
printf 'BACKUP_TO=%s\n' "$TO" | ssh "${S[@]}" "$H" 'sudo install -D -m 600 /dev/stdin /etc/jegap/backup.env'
ssh "${S[@]}" "$H" 'sudo bash /opt/jegap/scripts/server-setup.sh'
