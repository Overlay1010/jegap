#!/usr/bin/env bash
# 집값 갱신을 지금 한 번 (평소에는 매주 금요일 · 매달 1일에 저절로 돈다)
# 사용: remote.sh <ubuntu@주소> bash infrastructure/scripts/refresh.sh [--force]   # --force = 공개 전 검사에 걸린 값을 사람이 확인한 뒤에만
set -euo pipefail
export MSYS_NO_PATHCONV=1
job=refresh-$(date +%m%d-%H%M%S)
args=$([ "${1:-}" = --force ] && echo ', "--force"' || true)
kubectl -n jegap create job --from=cronjob/refresh "$job" --dry-run=client -o yaml |
  kubectl patch --local -f - --type=json -o yaml -p "[{\"op\":\"add\",\"path\":\"/spec/template/spec/containers/0/args\",\"value\":[\"python\",\"-m\",\"jegap_pipeline.refresh\"$args]}]" |
  kubectl apply -f -
echo "진행 보기: kubectl -n jegap logs -f job/$job   (끝나면 디스코드로 온다)"
