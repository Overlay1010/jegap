#!/usr/bin/env bash
# PC에서: 서버의 쿠버네티스에 SSH 터널로 붙어 명령 하나를 실행하고 끊는다 (6443은 밖에 열지 않는다. 접속 파일은 끝나면 지운다)
# 사용: remote.sh <ubuntu@주소> <명령…>    예: remote.sh ubuntu@1.2.3.4 kubectl -n jegap get pods
set -euo pipefail
H=${1:?ubuntu@주소}; shift
read -ra S <<< "${SSH_OPTS:-} -o StrictHostKeyChecking=accept-new"
K=$(mktemp); T=
trap '[ -z "$T" ] || kill "$T" 2>/dev/null; rm -f "$K"' EXIT
ssh "${S[@]}" "$H" 'sudo cat /etc/rancher/k3s/k3s.yaml' </dev/null | sed 's/127.0.0.1:6443/127.0.0.1:16444/' > "$K"
ssh "${S[@]}" -N -o ExitOnForwardFailure=yes -L 127.0.0.1:16444:127.0.0.1:6443 "$H" </dev/null & T=$!   # 표준 입력은 명령의 것이다
KUBECONFIG=$(cygpath -w "$K" 2>/dev/null || echo "$K"); export KUBECONFIG
for _ in $(seq 1 30); do kubectl get --raw /readyz >/dev/null 2>&1 && break; sleep 1; done
"$@"
