#!/usr/bin/env bash
# copyparty（Dropbox 风格前端）启动脚本
# 停止: Ctrl-C ；或 kill $(cat /tmp/copyparty.pid) （配合 --pidfile 时）
set -e
cd "$(dirname "$0")"

PY=/home/lcx/miniforge3/envs/py38/bin/python

echo "[dropbox-ui] starting copyparty on http://0.0.0.0:3923/"
exec "$PY" -m copyparty -c party.conf
