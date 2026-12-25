#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."

# 访问日志不包含查询串，避免模拟或调试路径中的票据进入日志。
exec gunicorn wsgi:application \
  --bind "0.0.0.0:${PORT:-5000}" \
  --workers "${GUNICORN_WORKER_NUM:-2}" \
  --threads "${GUNICORN_THREAD_NUM:-4}" \
  --timeout "${GUNICORN_TIMEOUT:-60}" \
  --access-logfile - \
  --error-logfile - \
  --access-logformat '%(h)s %(t)s "%(m)s %(U)s" %(s)s %(b)s %(L)s'
