#!/bin/sh
# serve: the API on $PORT. migrate: bring the agent schema to the latest migration.
set -eu
case "${1:-serve}" in
  serve)
    exec uvicorn app.main:create_app --factory --host 0.0.0.0 --port "${PORT:-8080}" --proxy-headers --forwarded-allow-ips "*"
    ;;
  migrate)
    exec alembic upgrade head
    ;;
  *)
    exec "$@"
    ;;
esac
