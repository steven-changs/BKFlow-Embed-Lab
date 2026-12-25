#!/usr/bin/env bash
# 流水线通用检查：可被 GitLab CI / 蓝盾 / GitHub Actions 等任意 CI 调用
set -euo pipefail
cd "$(dirname "$0")/.."

if [ "${CI_SKIP_PIP:-0}" != "1" ]; then
  python -m pip install -r requirements.txt
fi
python manage.py check
python manage.py test tests -v 1
python scripts/check_secrets.py
echo "CI check passed"
