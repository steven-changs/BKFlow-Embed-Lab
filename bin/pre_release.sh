#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."

run_required() {
  "$@" || {
    status=$?
    echo "required pre-release step failed: $*" >&2
    exit "$status"
  }
}

run_cache_table() {
  # Django 在表已存在时以失败退出；首次发布仍需建表，重复发布跳过该步骤。
  output=$(python manage.py createcachetable account_cache 2>&1) && {
    [ -z "$output" ] || printf '%s\n' "$output" >&2
    return 0
  }
  status=$?
  if [ -n "$output" ]; then
    printf '%s\n' "$output" >&2
  fi
  case "$output" in
    *"Cache table 'account_cache' already exists."*)
      echo "account_cache already exists, skip createcachetable" >&2
      return 0
      ;;
  esac
  echo "required pre-release step failed: python manage.py createcachetable account_cache" >&2
  return "$status"
}

run_required python manage.py check

if [ "${LAB_MODE:-pmc}" != "mock" ]; then
  run_required python manage.py migrate --noinput
  run_cache_table
fi

run_required python manage.py collectstatic --noinput
