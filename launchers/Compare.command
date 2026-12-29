#!/bin/zsh
cd "$(dirname "$0")" || exit 1
./python/bin/python3.12 -I -B -X utf8 ./onlinepbx.py compare "$@"
status_code=$?
echo
read -r 'done?Нажмите Enter, чтобы закрыть окно.'
exit "$status_code"
