# MediFlow critical-alert E2E environment

Branch: `test/critical-e2e` (scratch branch, based on the covering-doctor branch).
All records below are **synthetic test-only** accounts/IDs; no real PII or real
provider credentials are used.

## Isolation and services

- Primary throwaway PostgreSQL: `mediflow_critical_e2e` on
  `127.0.0.1:55432`, in Docker container `mediflow-critical-e2e-pg`
  (`postgres:16-alpine`, trust auth for local-only user `mediflow`).
- Pre-existing-data migration fixture PostgreSQL: `mediflow_critical_e2e_pre`
  on the same container; do **not** use it for functional steps.
- Do not touch the existing dev PostgreSQL (`:5432`/`mediflow`) or the existing
  dev Flask/Frontend on ports `5000`/`8080`.
- Backend (current branch): `http://127.0.0.1:5050/api/v1` (health:
  `GET /api/v1/health`). Log:
  `/tmp/opencode/mediflow-critical-e2e/backend.log`.
- Worker: Celery worker, env DB `mediflow_critical_e2e`, Redis DB
  `redis://localhost:6379/2` (results `/3`). Log:
  `/tmp/opencode/mediflow-critical-e2e/worker.log`.
- Scheduler: Celery beat, same env, schedule file
  `/tmp/opencode/mediflow-critical-e2e/celerybeat-schedule`. Log:
  `/tmp/opencode/mediflow-critical-e2e/beat.log`.
- Frontend: `http://127.0.0.1:8085` with
  `VITE_API_URL=http://127.0.0.1:5050/api/v1`. Log:
  `/tmp/opencode/mediflow-critical-e2e/frontend.log`.
- Local storage: `/tmp/opencode/mediflow-critical-e2e/storage`.
- Runtime env loader (contains no secrets itself; loads `backend/.env` at
  runtime): `/tmp/opencode/mediflow-critical-e2e/env-load.sh`. It also sets
  `MESSAGING_MODE=console`, `EMAIL_PROVIDER=console` and the isolated Redis
  URLs. Always export `DATABASE_URL` and `STORAGE_LOCAL_DIR` after sourcing it.

```bash
cd /home/rcheruiyot/projects/r-projects/mediflow-hospital-dashboard/backend
source /tmp/opencode/mediflow-critical-e2e/env-load.sh
export DATABASE_URL='postgresql+psycopg://mediflow@localhost:55432/mediflow_critical_e2e'
export STORAGE_LOCAL_DIR='/tmp/opencode/mediflow-critical-e2e/storage'
```

Typical commands:

```bash
FLASK_APP=wsgi.py .venv/bin/flask db current
FLASK_APP=wsgi.py .venv/bin/flask dispatch-notifications
docker exec mediflow-critical-e2e-pg psql -U mediflow -d mediflow_critical_e2e -c "select ..."
```

## Sandbox adapter (must be active at the start of every step)

- `MESSAGING_MODE=console` and `EMAIL_PROVIDER=console`.
- DB channel configs are all enabled with `provider=console`:
  `WHATSAPP`, `SMS`, `EMAIL`.
- Quiet hours are disabled with `quiet_hours_start=00:00` /
  `quiet_hours_end=00:00`; `retry_max_attempts=1`,
  `retry_backoff_seconds=0` for deterministic failure tests.
- Confirm at the start of each step:
  - admin login `GET /api/v1/admin/notification-channels` shows each channel
    `provider=console, enabled=true, configured=true`; and
  - Python app context prints `MESSAGING_MODE=console`, `EMAIL_PROVIDER=console`.
- Sandbox capture: app logs each console send masked (no full phone/email):
  `/tmp/opencode/mediflow-critical-e2e/backend.log` grep `Simulated`.
  Delivery rows are visible via `GET /api/v1/admin/notification-deliveries` and
  have provider references `wa-sim-*`, `sms-sim-*`, `email-sim-*`.
- Never switch a channel to Twilio/SMTP/Resend or set a non-console messaging
  mode during these steps. Send no real messages.

Step 0 sandbox test-message deliveries (already sent via console):
- WHATSAPP `wa-sim-3c7ef0f6fd3f` → SENT
- SMS `sms-sim-b3c058be7666` → later marked FAILED via provider-failure webhook
- EMAIL `email-sim-2dac00d185f7` → SENT

### How to force a provider failure (without real messages)

1. Trigger an event that queues an external delivery (for example a critical
   release with an external channel in the level). The console adapter queues it
   and beat dispatches it within a minute; to avoid waiting, dispatch immediately
   via admin `GET /admin/notification-deliveries?status=QUEUED`, then
   `POST /admin/notification-deliveries/{id}/retry` (synchronous) or call
   `dispatch_due_deliveries()` in a Python app context.
2. Read the delivery `provider_reference` (for example `wa-sim-...`).
3. POST the provider-status webhook to mark it FAILED:

```bash
curl -sS -X POST http://127.0.0.1:5050/api/v1/webhooks/notifications/status \
  -H 'Content-Type: application/json' \
  -d '{"provider_reference":"<wa-sim-reference>","status":"FAILED","error":"Simulated provider failure"}'
```

Local `.env` leaves `NOTIFICATION_WEBHOOK_SECRET` blank, so this local webhook is
accepted without a signature. If a secret is ever set, compute
`HMAC-SHA256(secret, raw_body)` hex as `X-Notification-Signature`. This updates
the delivery through the app service (no direct delivery-row updates) and keeps
the sandbox active. Verified in Step 0 with `sms-sim-b3c058be7666`.
4. Run the escalation job at a shifted clock with `run_critical_escalations(now=...)`
   (below); failed external deliveries advance the chain immediately.

No-address failure: **Dr E has no phone** (`users.phone IS NULL`). Any level that
requests WhatsApp/SMS for Dr E returns "No phone number is available..." and
escalates immediately under the configured chain.

## Clock control (no real-time waiting)

1. **No-show job** (existing CLI controllable clock):

```bash
cd /home/rcheruiyot/projects/r-projects/mediflow-hospital-dashboard/backend
source /tmp/opencode/mediflow-critical-e2e/env-load.sh
export DATABASE_URL='postgresql+psycopg://mediflow@localhost:55432/mediflow_critical_e2e'
export STORAGE_LOCAL_DIR='/tmp/opencode/mediflow-critical-e2e/storage' FLASK_APP=wsgi.py
.venv/bin/flask mark-no-shows --now '2026-12-18T16:31:00+00:00'
```

Step 0 clock check: appointment
`23776380-3bf6-4a27-80c7-f54c09f91677` (C1, scheduled `2026-12-18T16:00Z`):
`--now 16:00Z` marked 0; `--now 16:31Z` marked 1 (`SCHEDULED → NO_SHOW`,
system status history + `appointment.no_show_auto` audit); rerun at `16:40Z`
marked 0 (idempotent).

2. **Critical escalation and delegation-expiry job** (the function accepts a
   `now` clock parameter; use it for all timeout/repeat/expiry steps):

```bash
cd /home/rcheruiyot/projects/r-projects/mediflow-hospital-dashboard/backend
source /tmp/opencode/mediflow-critical-e2e/env-load.sh
export DATABASE_URL='postgresql+psycopg://mediflow@localhost:55432/mediflow_critical_e2e'
export STORAGE_LOCAL_DIR='/tmp/opencode/mediflow-critical-e2e/storage'
.venv/bin/python - <<'PY'
from datetime import datetime
from app import create_app
from app.lab.results import run_critical_escalations
app = create_app()
with app.app_context():
    print(run_critical_escalations(now=datetime.fromisoformat("2026-12-18T17:00:00+00:00")))
PY
```

Step 0 hook check at `2026-12-18T17:00:00+00:00` returned
`{"escalated": 0, "minutes": 30}`. To advance an alert, read its
`released_at`/`last_notified_at` in DB and pass that time plus the desired
timeout (for example +31 minutes). The `now` value controls alert
`last_notified_at`, `escalated_at`, timeout/repeat eligibility and delegation
window/expiry; audit rows still use real system timestamps. For no-show tests,
`--now` controls eligibility; audit timestamps likewise use real UTC.

3. **Notification delivery dispatch**: beat calls `dispatch_due` every 60s real
   time. To avoid waiting, dispatch immediately with the admin
   `/admin/notification-deliveries/{id}/retry` endpoint or invoke
   `app.notifications.service.dispatch_due_deliveries()` inside an app context.

## Synthetic accounts and credentials

All passwords below are synthetic local-only test passwords, not real secrets.
Staff password (unless noted): `E2eStaff12345!`. Admin password:
`E2eAdmin12345!`. Patient C1 password: `E2ePatient12345!`.

| Role / label | Login email | User ID | Doctor ID | Phone |
| --- | --- | --- | --- | --- |
| Admin | `e2e.admin@example.test` | `bba309a1-5e13-4e4a-9310-3eee3d696af9` | — | E.164 set (…00) |
| Dr A ordering | `dra@e2e.test` | `d4a4cb48-aabf-4206-8081-bbb1a35e06c6` | `f658a7dc-d78d-4c7c-b9fe-a1a036c7b487` | E.164 set (…01) |
| Dr B delegate | `drb@e2e.test` | `f7421485-0d54-48bc-908f-bae049fe1cb3` | `804e32f7-72b6-4abf-a602-7a7f8800108d` | E.164 set (…02) |
| Dr C unrelated | `drc@e2e.test` | `0cf487e5-d211-4863-b4a8-477ef481097f` | `7bf2f6e2-b2cf-4013-82b8-800c8a999b26` | E.164 set (…03) |
| Dr D department head | `drd@e2e.test` | `8b51580f-71aa-4bbd-8e0a-8a5edef49209` | `e5840fa0-5185-4999-90b1-ffd8f681dfc1` | E.164 set (…04) |
| Dr E no phone | `dre@e2e.test` | `d05af98e-c37a-4784-93c1-3033fc275960` | `7db2049a-c6d6-49ba-8ef0-a3484db4c75e` | **NULL** |
| Lab tech | `lab.tech@e2e.test` | `f29ab540-60c5-4c8d-9948-5c40cbf9510f` | — | E.164 set (…11) |
| Senior lab tech/verifier | `senior.lab@e2e.test` | `64726aec-2261-4552-b764-920cb5b91213` | — | E.164 set (…12) |
| Lab manager | `lab.manager@e2e.test` | `ad86c4a9-b498-49ec-ae08-0a39fa2d7630` | — | E.164 set (…13) |
| Receptionist | `reception@e2e.test` | `d56960db-64dd-450e-8e2c-ebad20078401` | — | E.164 set (…14) |
| Cashier | `cashier@e2e.test` | `4a6a33be-e06a-48a2-869e-66b6a922c4ed` | — | E.164 set (…15) |
| Pharmacist | `pharmacist@e2e.test` | `1c95de00-8ae3-426b-8476-1f774ce1fd04` | — | E.164 set (…16) |
| Patient account (C1) | `patient.c1@e2e.test` | `b0ae479b-b4a1-492d-9d4b-4fc155fadec0` | — | E.164 set (…01) |

- Staff and patient phones are synthetic E.164 values stored in `users.phone` /
  `patient_profiles.phone`; query the DB for exact test values. Dr E is the
  intentional no-phone account (`users.phone IS NULL`).
- **Staff WhatsApp consent gap:** the app has no staff consent column/endpoint
  (consent records exist only for `patient_profiles`); staff accounts were
  created with E.164 phones, and external staff notifications follow the
  rule/`staff_external` channel config. See defect DEF-002 in `step-00.md`.

## Department, services, patients

- Scheduling department: `E2E Clinical Department` code `E2E-CLINIC`, ID
  `2377c249-4d1f-48e0-98d1-50429eea0ec8`; department head Dr D.
- Services: `CONS-E2E` (100000 minor), `E2E-LAB-ORD` (50000), `E2E-LAB-SENS`
  (60000). Test billing links point at the two lab services.
- Patients (all have WHATSAPP and EMAIL consent `granted=true`):
  - C1 normal: `6007a467-7aec-42fc-b3d7-57c888e2af42` (`MF-2026-000001`, has
    patient user account `patient.c1@e2e.test`)
  - C2 critical: `3a3c7821-c235-4468-828b-c18606cbbe1e` (`MF-2026-000002`)
  - C3 sensitive critical: `4cdfba2b-7983-4cf8-b31b-52c04047528d` (`MF-2026-000003`)
  - C4 amendment: `ee8edc65-84f9-4ff3-9b36-6116f9f0f13f` (`MF-2026-000004`)

## Catalog test — critical limits

- Ordinary test: **`E2E TEST – NOT CLINICAL`**, code `E2EORD`, ID
  `5fd98567-98f6-41b3-a170-c78495204d99`, version 1 approved, not sensitive,
  department Biochemistry (lab ref `BIOCHEM`), specimen Serum.
  - Parameter `k` (`Potassium`), unit `mmol/L`, decimals 1, numeric.
  - Plausibility limits: low `1`, high `12`.
  - Reference range (sex `any`, all ages): low `3.5`, high `5.1`.
  - **Critical limits: critical_low `2.5`, critical_high `6.5` (inclusive).**
  - Billing service: `E2E-LAB-ORD`.
- Sensitive test: **`E2E SENSITIVE TEST – NOT CLINICAL`**, code `E2ESENS`, ID
  `6edf1767-e7e6-419b-8bfb-458993a27a51`, version 1 approved, `is_sensitive=true`,
  same parameter/range/critical limits, billing service `E2E-LAB-SENS`.

## Default escalation settings in primary DB

`GET /lab/escalation-settings` (admin/lab-manager): default chain:
level 1 `ordering_doctor`, timeout `30` minutes, channels
`["in_app","whatsapp","sms"]`; level 2 `role:admin`, timeout `null`, channels
`["in_app"]`; `require_action_note=false`; `repeat_interval_minutes=null`;
`unreviewed_overdue_minutes=null`; `is_default=true`; no warning.
Change settings only if a step requires it, via
`PATCH /lab/escalation-settings` (admin or lab manager).

## Step 0 migration fixture (`mediflow_critical_e2e_pre`)

This DB was built at revision `0021_lab_catalog_bulk` using the pre-0022 app
commit `091c3c9`, seeded with an open critical alert via the app's own API
flows, then upgraded with the current app's `0022_covering_doctor_escalation`:

- Open alert ID: `a78edfca-39e4-4426-9e62-93ac796aa060`
- Item ID: `c7c57c98-eaa8-4b00-beb8-31761e8df7e6`
- Order ID: `7d6a0f0a-1da7-4add-9fbc-42abea46ede3`
- Ordering doctor user ID: `f7143231-a84e-4e12-b31c-0e5345bf546f`
- After upgrade: alert preserved, `acknowledged_at IS NULL`,
  `current_level=1`, `delivery_state=delivered`; new tables
  `doctor_delegations` and `lab_critical_alert_escalations` exist;
  `departments.head_user_id` exists.
- Known migration gap: new notification rules/templates are 0 rows on this
  upgraded DB (see DEF-001); do not use this fixture for functional steps.

## Evidence for Step 0

All evidence is under `docs/changes/e2e-critical/evidence/step-00/` and is
referenced in `docs/changes/e2e-critical/step-00.md`.
