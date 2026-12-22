#!/usr/bin/env bash
# 서버에서(root): k3s · cert-manager · Argo CD · aws · 백업 예약 설치. server-up.sh가 부른다. 버전을 고정한다. 여러 번 돌려도 된다
set -euo pipefail
K3S=v1.37.3+k3s1; CERT_MANAGER=v1.21.3; ARGOCD=v3.6.7
cd "$(dirname "$0")/.."
step() { echo "== $1"; }

step "k3s $K3S"
# node-external-ip를 넣지 않는다 — 넣으면 사용자 IP가 안 보인다 (k3s/traefik-config.yaml)
curl -fsSL "https://raw.githubusercontent.com/k3s-io/k3s/${K3S/+/%2B}/install.sh" | INSTALL_K3S_VERSION=$K3S K3S_KUBECONFIG_MODE=600 sh - >/dev/null
export KUBECONFIG=/etc/rancher/k3s/k3s.yaml
wait_for() { for _ in $(seq 1 100); do "$@" >/dev/null 2>&1 && return; sleep 3; done; echo "기다리다 멈춤: $*" >&2; exit 1; }
wait_for kubectl wait --for=condition=Ready node --all --timeout=3s
kubectl apply -f k3s/traefik-config.yaml
wait_for kubectl get crd middlewares.traefik.io            # 요청 한도 설정을 설치하려면 있어야 한다
wait_for kubectl -n kube-system rollout status deploy/traefik --timeout=3s

step "cert-manager $CERT_MANAGER"
kubectl apply -f "https://github.com/cert-manager/cert-manager/releases/download/$CERT_MANAGER/cert-manager.yaml" >/dev/null
kubectl -n cert-manager wait --for=condition=Available deploy --all --timeout=300s
wait_for kubectl apply -f k3s/cert-issuers.yaml            # 검사용 웹훅이 뜰 때까지 몇 초 거절된다

step "Argo CD $ARGOCD"
kubectl create namespace argocd --dry-run=client -o yaml | kubectl apply -f - >/dev/null
kubectl apply -n argocd --server-side --force-conflicts -f "https://raw.githubusercontent.com/argoproj/argo-cd/$ARGOCD/manifests/install.yaml" >/dev/null   # 앱 정의가 커서 --server-side (공식 안내)
kubectl -n argocd scale deploy argocd-dex-server argocd-applicationset-controller argocd-notifications-controller --replicas=0 >/dev/null   # 안 쓰는 것: 외부 로그인 · 앱 여러 개 · 알림
kubectl -n argocd wait --for=condition=Available deploy --all --timeout=300s >/dev/null
kubectl -n argocd rollout status statefulset/argocd-application-controller --timeout=300s

step "aws"
command -v aws >/dev/null || { t=$(mktemp -d); command -v unzip >/dev/null || { L='-o DPkg::Lock::Timeout=300'; apt-get $L update -q; apt-get $L install -yq unzip; } >/dev/null   # 첫 부팅의 자동 업데이트가 끝나길 기다린다
  curl -fsSL "https://awscli.amazonaws.com/awscli-exe-linux-$(uname -m).zip" -o "$t/a.zip"; unzip -q "$t/a.zip" -d "$t"; "$t/aws/install" >/dev/null; rm -rf "$t"; }
aws --version

step "백업 예약"
install -m 644 systemd/* /etc/systemd/system/
systemctl daemon-reload; systemctl enable --now jegap-backup.timer
systemctl show -p NextElapseUSecRealtime --value jegap-backup.timer
