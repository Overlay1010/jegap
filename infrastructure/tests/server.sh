#!/usr/bin/env bash
# 서버 올리기 연습 (0원, AWS 없음): 부팅되는 우분투 컨테이너에 SSH로 붙어 실제 순서 그대로 해 본다
#   server-up → secrets → deploy(GHCR 이미지) → db-load → https → 백업 · 실패 알림 → 키 바꾸기 → 재시작
# 사용: server.sh <git SHA>. 인증서는 자체 서명(Let's Encrypt는 진짜 주소가 있어야 된다), S3 대신 서버 안 폴더
set -uo pipefail
export MSYS_NO_PATHCONV=1
SHA=${1:?git SHA}; cd "$(dirname "$0")/../.." || exit; I=infrastructure/scripts; T=$(mktemp -d); H=ubuntu@127.0.0.1; fail=0
ok() { echo "  통과  $1"; }; bad() { echo "  실패  $1"; fail=1; }
eq() { [ "$2" = "$3" ] && ok "$1" || bad "$1 — '${2:0:200}' ≠ '$3'"; }
has() { case "$2" in *"$3"*) ok "$1";; *) bad "$1 — 받은 값: ${2:0:300}";; esac; }
clean() { docker rm -f -v t-server t-hook >/dev/null 2>&1; docker network rm t-srv >/dev/null 2>&1; rm -rf "$T"; }
[ "${KEEP:-0}" = 1 ] || trap clean EXIT
docker rm -f -v t-server t-hook >/dev/null 2>&1; docker network create t-srv >/dev/null 2>&1
docker build -q -t jegap-fake-server infrastructure/tests/fake-server >/dev/null || exit 1
docker run -d --name t-server --hostname jegap --network t-srv --privileged --cgroupns=private --tmpfs /run --tmpfs /run/lock \
  -p 127.0.0.1:2222:22 -p 127.0.0.1:8089:80 -p 127.0.0.1:8444:443 jegap-fake-server >/dev/null
docker run -d --name t-hook --network t-srv python:3.13.7-slim python -uc '
from http.server import *
class H(BaseHTTPRequestHandler):
    def do_POST(s): print(s.rfile.read(int(s.headers["Content-Length"])).decode()); s.send_response(204); s.end_headers()
HTTPServer(("", 9000), H).serve_forever()' >/dev/null
ssh-keygen -q -t ed25519 -N '' -f "$T/key"; sleep 3
docker exec -i t-server sh -c 'install -d -m 700 -o ubuntu -g ubuntu /home/ubuntu/.ssh; cat > /home/ubuntu/.ssh/authorized_keys; chown ubuntu /home/ubuntu/.ssh/authorized_keys' < "$T/key.pub"
export SSH_OPTS="-i $T/key -p 2222 -o UserKnownHostsFile=/dev/null -o LogLevel=ERROR"
on() { docker exec t-server bash -c "export KUBECONFIG=/etc/rancher/k3s/k3s.yaml; $1" 2>&1; }
rem() { bash $I/remote.sh $H "$@"; }
env_file() { for k in JEGAP_DB_PASSWORD JEGAP_API_DB_PASSWORD JEGAP_AI_DB_PASSWORD JEGAP_AI_IP_SALT; do echo "$k=rehearsal-$k"; done; echo "DISCORD_WEBHOOK_URL=http://t-hook:9000/x"; [ -z "${1:-}" ] || echo "ANTHROPIC_API_KEY=$1"; }
env_file > "$T/env"

s=$(date +%s); bash $I/server-up.sh $H /var/backup-test "$T/env" > "$T/up.log" 2>&1 && ok "서버 설치 ($(( $(date +%s)-s ))초)" || { bad "서버 설치"; tail -20 "$T/up.log"; exit 1; }
printf 'apiVersion: cert-manager.io/v1\nkind: ClusterIssuer\nmetadata: { name: rehearsal }\nspec: { selfSigned: {} }\n' | rem kubectl apply -f - >/dev/null
export ISSUER=rehearsal
ALLOW_MISSING=1 rem bash $I/secrets.sh "$T/env" >/dev/null && ok "비밀값" || bad "비밀값"
has "첫 배포: DB가 비었다고 알려 줌" "$(rem bash $I/deploy.sh "$SHA" jegap.test 2>&1)" "DB가 비어 있습니다"
bash $I/db-dump.sh "$T/db" >/dev/null; rem bash $I/db-load.sh "$T/db" >/dev/null && ok "데이터 넣기" || bad "데이터 넣기"
rem bash $I/deploy.sh "$SHA" jegap.test >/dev/null 2>&1 && ok "다시 배포" || bad "다시 배포"

printf 'insecure\nconnect-to = "jegap.test:443:127.0.0.1:8444"\nconnect-to = "jegap.test:80:127.0.0.1:8089"\n' > "$T/.curlrc"; CURL_HOME=$(cygpath -w "$T" 2>/dev/null || echo "$T"); export CURL_HOME
has "http는 https로 보냄" "$(curl -sI http://jegap.test/ | tr -d '\r' | grep -iE '^(HTTP|location)' | tr '\n' ' ')" "https://jegap.test"
has "http API도 https로 보냄" "$(curl -sI http://jegap.test/api/meta | tr -d '\r' | grep -i '^location')" "https://jegap.test"
has "주소 이름으로 받은 인증서" "$(rem kubectl -n jegap get certificate -o 'jsonpath={.items[*].spec.dnsNames[0]} {.items[*].status.conditions[0].status}')" "jegap.test True"
bash infrastructure/tests/cluster.sh https://jegap.test || fail=1

on 'systemctl start jegap-backup' >/dev/null
has "백업 서비스" "$(on 'ls /var/backup-test/*')" "jegap-$(TZ=Asia/Seoul date +%F).dump"
has "매일 04:00 예약" "$(on 'systemctl list-timers jegap-backup.timer --no-pager; date +%Z; timedatectl show -p Timezone')" "jegap-backup.timer"
on 'echo BACKUP_TO=s3://none > /etc/jegap/backup.env; mkdir -p /etc/systemd/system/jegap-backup.service.d; printf "[Service]\nRestartSec=1\n" > /etc/systemd/system/jegap-backup.service.d/t.conf; systemctl daemon-reload; systemctl start jegap-backup' >/dev/null
for _ in $(seq 1 40); do [[ "$(docker logs t-hook 2>&1)" == *백업* ]] && break; sleep 3; done
has "백업이 계속 실패하면 디스코드로" "$(docker logs t-hook 2>&1)" "백업"
eq "알림은 한 번만" "$(docker logs t-hook 2>&1 | grep -c 백업)" 1
eq "웹훅 주소가 서버 기록에 없음" "$(on 'journalctl --no-pager | grep -c t-hook:9000')" 0

env_file sk-ant-wrong > "$T/env2"; ALLOW_MISSING=1 rem bash $I/secrets.sh "$T/env2" >/dev/null; rem bash $I/deploy.sh "$SHA" jegap.test >/dev/null 2>&1
has "키를 바꾸면 파드에 반영됨" "$(rem kubectl -n jegap exec deploy/ai -- printenv ANTHROPIC_API_KEY)" "sk-ant-wrong"
has "틀린 AI 키여도 신혼부부 답(서버 문장)" "$(curl -s -m 60 -X POST https://jegap.test/api/ai/answer -H 'content-type: application/json' -d '{"complex_id":"11710-8865","area":85,"question":"newlywed"}')" '"text":"신혼부부라면'

docker restart t-server >/dev/null; s=$(date +%s); for _ in $(seq 1 90); do [ "$(curl -s -m 3 -o /dev/null -w '%{http_code}' https://jegap.test/api/meta)" = 200 ] && break; sleep 2; done
echo "  서버 재시작 뒤 $(( $(date +%s)-s ))초"; sleep 5; bash infrastructure/tests/cluster.sh https://jegap.test >/dev/null && ok "재시작 뒤 그대로" || bad "재시작 뒤 그대로"
[ $fail = 0 ] && echo "모두 통과" || { echo "실패 있음"; exit 1; }
