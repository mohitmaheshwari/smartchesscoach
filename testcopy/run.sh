#!/bin/bash
# Start (or restart) the test copy. Mongo must be up on 27117.
. C:/Users/MIISCO/scc-test-tools/env.sh
L=C:/Users/MIISCO/scc-test-tools/log
[ -f $L/app.pid ] && taskkill //F //T //PID "$(cat $L/app.pid)" >/dev/null 2>&1
cd "$(dirname "$0")/../backend" || exit 1
nohup "$PY" -m uvicorn app:app --app-dir ../testcopy --host 127.0.0.1 --port 8210 > $L/app.log 2>&1 &
for i in $(seq 1 40); do sleep 2; curl -sf -o /dev/null -m 5 http://127.0.0.1:8210/ && echo up && exit 0; done; echo "not up"; exit 1
