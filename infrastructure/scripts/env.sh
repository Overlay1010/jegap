# shellcheck shell=bash
# env 파일에서 값 하나 읽기: env_val <파일> <이름>. 파이썬 dotenv처럼 '=' 양옆 빈칸 · 따옴표를 받아 준다 (값을 찍지 않게 변수로만 받을 것)
env_val() { sed -n -E "s/^[[:space:]]*$2[[:space:]]*=[[:space:]]*//p" "$1" | tail -1 | tr -d '\r' | sed -E "s/[[:space:]]+\$//; s/^\"(.*)\"\$/\1/; s/^'(.*)'\$/\1/"; }
