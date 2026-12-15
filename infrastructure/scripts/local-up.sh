#!/usr/bin/env bash
# PC 예행 클러스터: 서버와 같은 버전의 k3s를 컨테이너 하나로 띄운다. 사용: local-up.sh <이미지 태그> → http://127.0.0.1:8088
# k3d를 쓰지 않는 까닭 (2026-12-15): k3d가 CoreDNS 설정을 손대 재시작하면 DNS가 안 뜬다. 순수 k3s는 정상
# 외부 키는 넣지 않는다 → 유료 호출 0. DB 비밀번호는 매번 새로 만든다
# 지우기: docker rm -f -v jegap-k3s
set -euo pipefail
export MSYS_NO_PATHCONV=1
TAG=${1:?태그}
D=$(cd "$(dirname "$0")/.." && { pwd -W 2>/dev/null || pwd; })   # Git Bash면 C:/… 모양 (helm.exe가 읽게)
: "${KUBECONFIG:?KUBECONFIG를 따로 정해 주세요 (기존 설정을 덮지 않게)}"
[ ! -s "$KUBECONFIG" ] || grep -q "127.0.0.1:16443" "$KUBECONFIG" || { echo "다른 클러스터의 접속 파일입니다 — 덮어쓰지 않습니다: $KUBECONFIG" >&2; exit 1; }
docker network inspect jegap-k3s >/dev/null 2>&1 || docker network create jegap-k3s >/dev/null
docker run -d --name jegap-k3s --network jegap-k3s --privileged --tmpfs /run --tmpfs /var/run \
  -p 127.0.0.1:8088:80 -p 127.0.0.1:16443:6443 rancher/k3s:v1.37.3-k3s1 server --tls-san 127.0.0.1 >/dev/null
for _ in $(seq 1 60); do [[ "$(docker exec jegap-k3s kubectl get nodes 2>/dev/null)" == *' Ready'* ]] && break; sleep 2; done
docker exec jegap-k3s cat /etc/rancher/k3s/k3s.yaml | sed 's/127.0.0.1:6443/127.0.0.1:16443/' > "$KUBECONFIG"
docker save --platform linux/amd64 jegap-analysis:"$TAG" jegap-ai:"$TAG" jegap-web:"$TAG" | docker exec -i jegap-k3s ctr -n k8s.io images import - >/dev/null
kubectl apply -f "$D/k3s/traefik-config.yaml"
kubectl create namespace jegap
E=$(mktemp); trap 'rm -f "$E"' EXIT
for k in JEGAP_DB_PASSWORD JEGAP_API_DB_PASSWORD JEGAP_AI_DB_PASSWORD JEGAP_AI_IP_SALT; do echo "$k=$(head -c 24 /dev/urandom | od -An -tx1 | tr -d ' \n')"; done > "$E"
ALLOW_MISSING=1 bash "$D/scripts/secrets.sh" "$E"
# 새 k3s는 Traefik을 나중에 깐다. 그 전에는 요청 한도(Middleware)를 모르는 종류라며 설치가 실패한다
for _ in $(seq 1 60); do kubectl get crd middlewares.traefik.io >/dev/null 2>&1 && break; sleep 3; done
helm upgrade --install jegap "$D/helm/jegap" -n jegap -f "$D/helm/jegap/values-local.yaml" --set image.tag="$TAG" >/dev/null
kubectl -n jegap rollout status statefulset/postgres --timeout=180s
for _ in $(seq 1 60); do kubectl -n kube-system rollout status deploy/traefik --timeout=5s >/dev/null 2>&1 && break; sleep 3; done
