# shellcheck shell=bash
# 데이터를 지우거나 만드는 PC 전용 시험이 실제 서버에서 돌지 않게 막는다 (local-up.sh가 쓰는 포트로 확인)
[ "$(kubectl config view --minify -o 'jsonpath={.clusters[0].cluster.server}' 2>/dev/null)" = https://127.0.0.1:16443 ] \
  || { echo "PC 예행 클러스터가 아닙니다 — KUBECONFIG를 확인하세요" >&2; exit 1; }
