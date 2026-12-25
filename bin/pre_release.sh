#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."

if [ "${LAB_MODE:-pmc}" != "mock" ]; then
  python manage.py migrate --noinput
  python manage.py createcachetable account_cache || true
fi
python manage.py collectstatic --noinput
