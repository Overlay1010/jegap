#!/usr/bin/env bash
# 서버 올리기 연습 (0원, AWS 없음): 부팅되는 우분투 컨테이너에 SSH로 붙어 실제 순서 그대로 해 본다
#   server-up → secrets → deploy(Argo CD 등록) → db-load → https → main push 자동 배포 → 집값 갱신 작업 → 백업 · 실패 알림 → 키 바꾸기 → 재시작
# 사용: server.sh <로컬 이미지 태그> (지금 코드로 만든 jegap-analysis · ai · web · pipeline). GitHub · GHCR 대신 가짜 저장소 t-git · t-reg. 인증서는 자체 서명(Let's Encrypt는 진짜 주소가 있어야 된다), S3 대신 서버 안 폴더
set -uo pipefail
export MSYS_NO_PATHCONV=1
TAG=${1:?로컬 이미지 태그}; cd "$(dirname "$0")/../.." || exit; I=infrastructure/scripts; T=$(mktemp -d); H=ubuntu@127.0.0.1; fail=0
ok() { echo "  통과  $1"; }; bad() { echo "  실패  $1"; fail=1; }
eq() { [ "$2" = "$3" ] && ok "$1" || bad "$1 — '${2:0:200}' ≠ '$3'"; }
has() { case "$2" in *"$3"*) ok "$1";; *) bad "$1 — 받은 값: ${2:0:300}";; esac; }
clean() { docker rm -f -v t-server t-hook t-git t-reg >/dev/null 2>&1; docker network rm t-srv >/dev/null 2>&1; rm -rf "$T"; }
[ "${KEEP:-0}" = 1 ] || trap clean EXIT
docker rm -f -v t-server t-hook t-git t-reg >/dev/null 2>&1; docker network create t-srv >/dev/null 2>&1
docker build -q -t jegap-fake-server infrastructure/tests/fake-server >/dev/null || exit 1
docker run -d --name t-server --hostname jegap --network t-srv --privileged --cgroupns=private --tmpfs /run --tmpfs /run/lock \
  -p 127.0.0.1:2222:22 -p 127.0.0.1:8089:80 -p 127.0.0.1:8444:443 jegap-fake-server >/dev/null
docker run -d --name t-hook --network t-srv python:3.13.7-slim python -uc '
import json
from http.server import *
class H(BaseHTTPRequestHandler):
    def do_POST(s):
        b = s.rfile.read(int(s.headers["Content-Length"])).decode()
        print(json.loads(b)["content"] if "json" in s.headers["Content-Type"] else b); s.send_response(204); s.end_headers()
HTTPServer(("", 9000), H).serve_forever()' >/dev/null
docker run -d --name t-reg --network t-srv -p 127.0.0.1:5001:5000 registry:2 >/dev/null
docker run -d --name t-git --network t-srv -p 127.0.0.1:9418:9418 alpine:3.22 sh -c 'apk add -q git-daemon && git init -q --bare -b main /r/jegap.git && exec git daemon --base-path=/r --export-all --enable=receive-pack --reuseaddr' >/dev/null
docker exec -i t-server sh -c 'install -D /dev/stdin /etc/rancher/k3s/registries.yaml' <<< 'mirrors: { ghcr.io: { endpoint: ["http://t-reg:5000"] } }'
export REPO=git://$(docker inspect -f '{{range .NetworkSettings.Networks}}{{.IPAddress}}{{end}}' t-git)/jegap.git   # 파드는 컨테이너 이름을 못 찾는다
G=$(cygpath -m "$T" 2>/dev/null || echo "$T")/repo; git init -q -b main "$G"; git -C "$G" remote add origin git://127.0.0.1/jegap.git; mkdir -p "$G/infrastructure/helm"; cp -r infrastructure/helm/jegap "$G/infrastructure/helm/"
for _ in $(seq 1 30); do git ls-remote git://127.0.0.1/jegap.git >/dev/null 2>&1 && break; sleep 2; done
# sideband: 윈도우 git은 git:// 로 push할 때 멈춘다
g() { git -C "$G" -c user.name=t -c user.email=t@t -c core.autocrlf=false -c commit.gpgsign=false -c sendpack.sideband=false "$@" 2>/dev/null; }
g commit -q --allow-empty -m 준비 && g push -q origin main || { bad "가짜 GitHub"; exit 1; }
push() { g add -A; g commit -q --allow-empty -m "$1"; g push -q origin main; g rev-parse HEAD; }       # main에 push → 커밋 번호
images() { for s in analysis ai web pipeline; do docker tag "jegap-$s:$TAG" "127.0.0.1:5001/overlay1010/jegap-$s:$1"; docker push -q "127.0.0.1:5001/overlay1010/jegap-$s:$1"; docker rmi "127.0.0.1:5001/overlay1010/jegap-$s:$1"; done >/dev/null; }   # = images.yml
ssh-keygen -q -t ed25519 -N '' -f "$T/key"; sleep 3
docker exec -i t-server sh -c 'install -d -m 700 -o ubuntu -g ubuntu /home/ubuntu/.ssh; cat > /home/ubuntu/.ssh/authorized_keys; chown ubuntu /home/ubuntu/.ssh/authorized_keys' < "$T/key.pub"
export SSH_OPTS="-i $T/key -p 2222 -o UserKnownHostsFile=/dev/null -o LogLevel=ERROR"
on() { docker exec t-server bash -c "export KUBECONFIG=/etc/rancher/k3s/k3s.yaml; $1" 2>&1; }
rem() { bash $I/remote.sh $H "$@"; }
HOOK=http://$(docker inspect -f '{{range .NetworkSettings.Networks}}{{.IPAddress}}{{end}}' t-hook):9000/x   # 파드(갱신 작업)도 보내므로 이름이 아니라 IP
env_file() { for k in JEGAP_DB_PASSWORD JEGAP_API_DB_PASSWORD JEGAP_AI_DB_PASSWORD JEGAP_AI_IP_SALT; do echo "$k=rehearsal-$k"; done; echo "DISCORD_WEBHOOK_URL=$HOOK"; [ -z "${1:-}" ] || echo "ANTHROPIC_API_KEY=$1"; }
env_file > "$T/env"

s=$(date +%s); bash $I/server-up.sh $H /var/backup-test "$T/env" > "$T/up.log" 2>&1 && ok "서버 설치 ($(( $(date +%s)-s ))초)" || { bad "서버 설치"; tail -20 "$T/up.log"; exit 1; }
printf 'apiVersion: cert-manager.io/v1\nkind: ClusterIssuer\nmetadata: { name: rehearsal }\nspec: { selfSigned: {} }\n' | rem kubectl apply -f - >/dev/null
export ISSUER=rehearsal
ALLOW_MISSING=1 rem bash $I/secrets.sh "$T/env" >/dev/null && ok "비밀값" || bad "비밀값"
images "$(push 첫판)"
has "첫 배포: DB가 비었다고 알려 줌" "$(rem bash $I/deploy.sh jegap.test 2>&1)" "DB가 비어 있습니다"
bash $I/db-dump.sh "$T/db" >/dev/null; rem bash $I/db-load.sh "$T/db" >/dev/null && ok "데이터 넣기" || bad "데이터 넣기"
rem bash $I/deploy.sh jegap.test >/dev/null 2>&1 && ok "다시 배포" || bad "다시 배포"

printf 'insecure\nconnect-to = "jegap.test:443:127.0.0.1:8444"\nconnect-to = "jegap.test:80:127.0.0.1:8089"\n' > "$T/.curlrc"; CURL_HOME=$(cygpath -w "$T" 2>/dev/null || echo "$T"); export CURL_HOME
has "http는 https로 보냄" "$(curl -sI http://jegap.test/ | tr -d '\r' | grep -iE '^(HTTP|location)' | tr '\n' ' ')" "https://jegap.test"
has "http API도 https로 보냄" "$(curl -sI http://jegap.test/api/meta | tr -d '\r' | grep -i '^location')" "https://jegap.test"
has "주소 이름으로 받은 인증서" "$(rem kubectl -n jegap get certificate -o 'jsonpath={.items[*].spec.dnsNames[0]} {.items[*].status.conditions[0].status}')" "jegap.test True"
bash infrastructure/tests/cluster.sh https://jegap.test || fail=1

# main push 자동 배포. running = 화면을 내는 파드의 이미지 태그
kc() { on "kubectl $1" | tr -d '\r'; }
running() { kc "-n jegap get pods -l app=analysis --field-selector=status.phase=Running -o jsonpath='{.items[*].spec.containers[0].image}'" | sed 's/.*://'; }
until_run() { for _ in $(seq 1 "$2"); do [ "$(running)" = "$1" ] && return; sleep 3; done; return 1; }
wait_migrate() { for _ in $(seq 1 100); do [[ "$(kc "-n jegap get job migrate -o jsonpath='{.spec.template.spec.containers[0].image}'")" == *"$1" ]] && return; sleep 3; done; return 1; }
cols() { kc "-n jegap exec postgres-0 -- psql -U jegap -d jegap -Atc \"select count(*) from information_schema.columns where column_name = 'school_zone_date'\""; }
school=$(kc "-n jegap exec postgres-0 -- psql -U jegap -d jegap -Atc 'select name from serving.school limit 1'" | tr -d '\n' | od -An -v -tx1 | tr -d '\n' | tr ' ' '%')   # 주소에 넣게 %XX로
detail() { curl -s -m 5 -o /dev/null -w '%{http_code}' "https://jegap.test/api/schools/$school/complexes"; }
eq "학교 화면 (시험 준비)" "$(detail)" 200
v1=$(running)
kc '-n jegap exec postgres-0 -- psql -U jegap -d jegap -c "alter table serving.complex drop column school_zone_date"' >/dev/null
[ "$(detail)" = 200 ] && bad "칸이 없으면 학교 화면이 깨진다(시험 준비)" || ok "칸이 없으면 학교 화면이 깨진다(시험 준비)"
v2=$(push 새판); s=$(date +%s)
wait_migrate "$v2" && ok "손대지 않아도 새 커밋을 알아챔 ($(( $(date +%s)-s ))초)" || bad "새 커밋을 알아챔"
eq "이미지가 없으면 옛 버전이 계속 냄" "$(running) $(curl -s -o /dev/null -w '%{http_code}' https://jegap.test/api/meta)" "$v1 200"
( while [ ! -e "$T/stop" ]; do curl -s -m 5 -o /dev/null -w '%{http_code}\n' https://jegap.test/api/meta; sleep 0.3; done > "$T/codes" ) & poll=$!
images "$v2"; s=$(date +%s); until_run "$v2" 130 && ok "이미지가 생기면 배포됨 ($(( $(date +%s)-s ))초)" || bad "이미지가 생기면 배포됨"
sleep 10; touch "$T/stop"; wait $poll; eq "바뀌는 동안 끊긴 요청 ($(wc -l < "$T/codes")번 중)" "$(grep -vc '^200$' "$T/codes")" 0
eq "빠진 칸이 생기고 학교 화면이 열림" "$(cols) $(detail)" "1 200"
f=$G/infrastructure/helm/jegap/templates/migrate.yaml
sed -i 's/activeDeadlineSeconds: 600/activeDeadlineSeconds: 20/' "$f"; v3=$(push "시험 실패로 이미지가 안 생긴 커밋"); wait_migrate "$v3"; sleep 40
eq "이미지가 끝내 안 생기면 옛 버전 그대로" "$(running)" "$v2"
sed -i 's/activeDeadlineSeconds: 20/activeDeadlineSeconds: 600/' "$f"; v4=$(push "고친 커밋"); images "$v4"
until_run "$v4" 130 && ok "실패한 커밋 다음에 고친 커밋이 배포됨" || bad "실패한 커밋 다음에 고친 커밋이 배포됨"
kc '-n jegap delete deploy web' >/dev/null; sleep 10; for _ in $(seq 1 40); do [ "$(curl -s -o /dev/null -w '%{http_code}' https://jegap.test/)" = 200 ] && break; sleep 3; done
eq "누가 지워도 되돌아옴" "$(curl -s -o /dev/null -w '%{http_code}' https://jegap.test/)" 200
has "Argo CD 화면은 밖에 안 열림" "$(kc '-n argocd get svc argocd-server -o jsonpath={.spec.type}; kubectl get ingress -A --no-headers' | tr '\n' ' ')" "ClusterIP"
bash infrastructure/tests/cluster.sh https://jegap.test >/dev/null && ok "배포 뒤 서비스 시험" || bad "배포 뒤 서비스 시험"

# 집값 갱신 작업: 여기에는 자료 키가 없어 실패한다 → 지금 판이 그대로고 디스코드로 알리는지 (끝까지 도는 것은 키가 있는 곳에서 손으로 확인)
has "매주 금요일 · 매달 1일 예약" "$(kc "-n jegap get cronjob refresh -o jsonpath='{.spec.schedule} {.spec.timeZone} {.spec.suspend}'")" "0 12 1 * 5 Asia/Seoul"
day=$(curl -s https://jegap.test/api/meta); rem bash $I/refresh.sh --force >/dev/null && ok "손으로 갱신 시작" || bad "손으로 갱신 시작"
for _ in $(seq 1 120); do [[ "$(docker logs t-hook 2>&1)" == *"갱신 실패"* ]] && break; sleep 3; done
has "갱신이 실패하면 디스코드로 (키 이름만)" "$(docker logs t-hook 2>&1)" "DATA_GO_KR_API_KEY 없음"
eq "실패해도 지금 판 그대로" "$(curl -s https://jegap.test/api/meta)" "$day"; kc '-n jegap delete jobs -l app=refresh' >/dev/null

# 월 보관: 키가 없으니 실패를 알리는지, 받은 파일을 백업이 한 번만 올리는지
has "20 ~ 28일 월 보관 예약" "$(kc "-n jegap get cronjob snapshot -o jsonpath='{.spec.schedule} {.spec.timeZone} {.spec.suspend}'")" "0 0 20-28 * * Asia/Seoul"
kc '-n jegap create job snapshot-t --from=cronjob/snapshot' >/dev/null; for _ in $(seq 1 60); do [[ "$(docker logs t-hook 2>&1)" == *"월 보관"*실패* ]] && break; sleep 3; done
has "월 보관이 실패하면 디스코드로 (키 이름만)" "$(docker logs t-hook 2>&1 | grep '월 보관.*실패')" "DATA_GO_KR_API_KEY 없음"
on 'd=$(kubectl get pv $(kubectl -n jegap get pvc refresh-work -o jsonpath={.spec.volumeName}) -o jsonpath="{.spec.hostPath.path}{.spec.local.path}")/snapshots/2000-01; mkdir -p $d; echo {} > $d/kapt.json; echo x > $d/kapt.tar.gz; echo x > $d/쓰는중.part' >/dev/null

on 'systemctl start jegap-backup' >/dev/null
has "백업 서비스" "$(on 'ls /var/backup-test/*')" "jegap-$(TZ=KST-9 date +%F).dump"
eq "월 보관 파일이 백업에 올라감" "$(on 'ls /var/backup-test/snapshots/2000-01' | tr '\n' ' ')" "kapt.json kapt.tar.gz "
on 'rm -r /var/backup-test/snapshots/2000-01; systemctl start jegap-backup' >/dev/null; eq "올린 것은 다시 안 올림" "$(on 'ls -d /var/backup-test/snapshots/2000-01 2>/dev/null | wc -l')" 0
has "매일 04:00 예약" "$(on 'systemctl list-timers jegap-backup.timer --no-pager; date +%Z; timedatectl show -p Timezone')" "jegap-backup.timer"
on 'echo BACKUP_TO=s3://none > /etc/jegap/backup.env; mkdir -p /etc/systemd/system/jegap-backup.service.d; printf "[Service]\nRestartSec=1\n" > /etc/systemd/system/jegap-backup.service.d/t.conf; systemctl daemon-reload; systemctl start jegap-backup' >/dev/null
for _ in $(seq 1 40); do [[ "$(docker logs t-hook 2>&1)" == *백업* ]] && break; sleep 3; done
has "백업이 계속 실패하면 디스코드로" "$(docker logs t-hook 2>&1)" "백업"
sleep 15; eq "알림은 한 번만" "$(docker logs t-hook 2>&1 | grep -c 백업)" 1
eq "웹훅 주소가 서버 기록에 없음" "$(on "journalctl --no-pager | grep -cF $HOOK")" 0

env_file sk-ant-wrong > "$T/env2"; ALLOW_MISSING=1 rem bash $I/secrets.sh "$T/env2" >/dev/null; rem bash $I/deploy.sh jegap.test >/dev/null 2>&1
has "키를 바꾸면 파드에 반영됨" "$(rem kubectl -n jegap exec deploy/ai -- printenv ANTHROPIC_API_KEY)" "sk-ant-wrong"
has "틀린 AI 키여도 신혼부부 답(서버 문장)" "$(curl -s -m 60 -X POST https://jegap.test/api/ai/answer -H 'content-type: application/json' -d '{"complex_id":"11710-8865","area":85,"question":"newlywed"}')" '"text":"신혼부부라면'
n=$(docker logs t-hook 2>&1 | grep -c 'JeGap error'); curl -s -m 90 -o /dev/null -X POST https://jegap.test/api/ai/ask -H 'content-type: application/json' --data-binary @- <<< '{"complex_id":"11710-8865","area":85,"session_id":"rehearsal","question":"비밀질문 이 동네 집값 흐름은?"}'   # 윈도우 curl은 명령 인자의 한글을 깨뜨린다
sleep 3; hook=$(docker logs t-hook 2>&1)
eq "앱 오류가 디스코드로 (한국어 · 영어)" "$(grep -c 'JeGap error' <<< "$hook") $(grep -c '오류 / Error' <<< "$hook")" "$((n+1)) $((n+1))"
eq "알림에 질문이 없음" "$(grep -c 비밀질문 <<< "$hook")" 0

docker restart t-server >/dev/null; s=$(date +%s); for _ in $(seq 1 90); do [ "$(curl -s -m 3 -o /dev/null -w '%{http_code}' https://jegap.test/api/meta)" = 200 ] && break; sleep 2; done
echo "  서버 재시작 뒤 $(( $(date +%s)-s ))초"; sleep 5; bash infrastructure/tests/cluster.sh https://jegap.test >/dev/null && ok "재시작 뒤 그대로" || bad "재시작 뒤 그대로"
[ $fail = 0 ] && echo "모두 통과" || { echo "실패 있음"; exit 1; }
