#!/usr/bin/env bash
# Run the Celery worker with the beat scheduler, so scheduled jobs run on their
# own: the automatic no-show job (every minute), lab critical-result escalation,
# queue-wait alerts, reminders, notification dispatch, outbox processing and
# claim aging.
#
#   backend/scripts/run-worker.sh            # worker + beat in one process (dev, single host)
#   backend/scripts/run-worker.sh worker     # worker only   (production: one or more)
#   backend/scripts/run-worker.sh beat       # beat only     (production: exactly one)
#
# Needs Redis at CELERY_BROKER_URL. Loads backend/.env like `flask` does;
# variables already set in the environment (production) take precedence.
set -euo pipefail
cd "$(dirname "$0")/.."

if [[ -f .env ]]; then
  while IFS= read -r line || [[ -n "$line" ]]; do
    [[ -z "$line" || "$line" == \#* || "$line" != *=* ]] && continue
    key="${line%%=*}"
    [[ -z "${!key:-}" ]] && export "$key=${line#*=}"
  done < .env
fi

CELERY=(.venv/bin/celery -A app.tasks.celery_app.celery)
[[ -x .venv/bin/celery ]] || CELERY=(celery -A app.tasks.celery_app.celery)
SCHEDULE="${CELERY_BEAT_SCHEDULE_FILE:-instance/celerybeat-schedule}"
mkdir -p "$(dirname "$SCHEDULE")"

case "${1:-all}" in
  worker) exec "${CELERY[@]}" worker -l info ;;
  beat) exec "${CELERY[@]}" beat -l info --schedule "$SCHEDULE" ;;
  all) exec "${CELERY[@]}" worker -B -l info --schedule "$SCHEDULE" ;;
  *) echo "usage: $0 [all|worker|beat]" >&2; exit 2 ;;
esac
