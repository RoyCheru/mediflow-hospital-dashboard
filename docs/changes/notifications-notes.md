# Real notifications, routing and channel settings (NTF-6..NTF-9)

Branch: `feat/notifications-and-channel-settings`, based on
`fix/billing-state-consistency`. It adds the notification requirements NTF-6 to
NTF-9 to `backend/docs/PRD.md` and replaces the demo notification data with
event-driven notifications for every role.

## Discovery

Before this change the notification centre was a mixed, partly mocked feature:

- The bell in `frontend/src/components/TopBarActions.tsx` read a static list and
  kept "read" state in React (`Set<string>`), so it reset on reload. The four
  role inbox routes rendered the same static list from `frontend/src/lib/data.ts`.
  The admin Notifications page read old `Notification` rows and had no user-facing
  channel, rule or delivery-settings controls.
- `backend/app/demo_seed.py` inserted six fake `Notification` rows with fixed
  channels, statuses and template keys (`booking_confirmation`,
  `invoice_receipt`, `appointment_reminder_24h`). Those rows looked like delivery
  history but no message had ever been sent.
- `Notification` already existed, with templates, attempts and a dispatch service.
  It was patient/outbox-oriented: a notification was a delivery attempt, not an
  in-app inbox item, and there was no event routing, read state, admin retry log,
  quiet hours, consent fallback or channel configuration.
- Check-in, visit completion, payments, void requests, claims, cash variance and
  security events had no in-app notification. Several old `alert_admins` calls
  inserted admin rows directly from billing code.

The existing schema and Celery setup were reused rather than replaced. Legacy
`Notification` rows and templates stay readable; the outbox bridge is a no-op so
an old worker cannot duplicate messages created by the new pipeline during a
rolling deploy.

## Data model

Migration `0008_notification_center` (revision after `0007_one_active_invoice`,
reversible and idempotent) extends `notifications` with:

- `event_type`, `title`, `body`, `entity_type`, `entity_id`, `severity`
- `read_at` (inbox read state) and `resolved_at` (an alert is no longer relevant)
- `dedupe_key` (unique, per recipient)

and adds:

| Table | Purpose |
|---|---|
| `notification_deliveries` | External WhatsApp/SMS/email attempts, independent of the in-app inbox. Holds the recipient address, status, attempts, provider reference, scheduled/retry times, fallback channel list and a per-message dedupe key. |
| `notification_rules` | Per-event recipient roles, channels, template, enabled flag, severity, thresholds, reminder offsets, aging bands and quiet-hours exemption. |
| `channel_configs` | Provider (`smtp`, `twilio`, `console`), non-secret settings, encrypted write-only `secrets`, enabled state and last success/error. |
| `system_settings` | Quiet hours, retry/backoff, retention, sender defaults, queue thresholds, reminder offsets and claim aging days. |

`notifications` is the in-app inbox (staff and patient user recipients).
`notification_deliveries` is the external message log. An external delivery may
reference the in-app notification created for the same event, but it is valid
without one (for example an admin test message).

Defaults are seeded by the migration and by `ensure_notification_defaults()`
(also called from `ensure_default_templates()` in tests and `flask seed`):
templates, rules, three disabled channels and system settings.

## Event catalogue and routing

`backend/app/notifications/catalog.py` is the single default catalogue. An event
is described by a `NotificationRule` row, so admins can change recipients,
channels, enabled state and thresholds without a deploy.

| Event | Default recipients | Channels | Notes |
|---|---|---|---|
| `queue.checked_in` | assigned doctor | in-app | Walk-in, urgent and checked-in appointments |
| `queue.urgent` | assigned doctor | in-app | Urgent appointment marked or checked in |
| `queue.wait_warning` | doctor, reception, admin | in-app | 10-minute default threshold |
| `queue.wait_escalation` | reception, admin | in-app | 20-minute default threshold |
| `visit.completed` | cashier, reception | in-app | Invoice ready for payment |
| `payment.received` | paying actor and invoice issuer | in-app | Staff receipt |
| `payment.receipt` | patient | in-app + external | Consent and quiet hours apply |
| `mpesa.attention` | cashier, admin | in-app | Failed or unconfirmed callback |
| `void.requested` | admin | in-app | |
| `void.decided` | requester | in-app | |
| `invoice.reissued` | cashier, reception | in-app | |
| `claim.status_changed` | admin | in-app | |
| `claim.aging` | admin | in-app | 14/30/60 day bands |
| `cash.variance` | admin | in-app | Daily reconciliation |
| `appointment.booked` | doctor | in-app | Plus `patient.booking_confirmation` |
| `appointment.rescheduled` / `appointment.cancelled` | doctor | in-app | Plus `patient.appointment_change` |
| `patient.appointment_reminder_24h` / `_2h` | patient | in-app + external | Scheduled reminder job |
| `patient.prescription_ready` | patient | in-app + external | |
| `patient.invoice_issued` | patient | in-app + external | |
| `attachment.uploaded` | doctor | in-app | |
| `security.event` | admin | in-app | Account lockout |
| `integration.failure` | admin | in-app | Provider delivery failure |

`notify(event_type, entity, context)` resolves the rule, renders the template,
deduplicates per recipient and queues external delivery for a patient only. The
caller does not hardcode a recipient list; `recipient_user_ids` is available for
event-specific recipients such as the assigned doctor or the void requester.

Emitters in `backend/app/notifications/emitters.py` are called after the business
transaction commits at these points:

- check-in, walk-in and urgent appointments (`scheduling/routes.py`)
- appointment cancel/reschedule and booking confirmation
- visit completion, prescriptions and attachments (`clinical_records/service.py`)
- cash/card/M-Pesa payments, receipts, voids and reissues (`billing/service.py`)
- M-Pesa attention and reconciliation cases
- claim status changes and claim aging
- cash reconciliation variance
- failed login lockout
- external delivery failures

In-app notifications are created for the recipient user, including a patient
portal user when the rule or event says `patient_notify`. The API only ever
returns the authenticated user's own notifications.

## In-app inbox and bell

New API:

| Method | Path | Access |
|---|---|---|
| GET | `/notifications` | authenticated user; `unread`, `type`, `since`, `date_from`, `date_to` filters |
| GET | `/notifications/unread-count` | authenticated user |
| POST | `/notifications/:id/read` | owner only (404 otherwise) |
| POST | `/notifications/read-all` | authenticated user |

`frontend/src/lib/api/notifications.ts` is the only notification API module.
`TopBarActions` polls the API every 25 seconds while the window has focus and
shows the real unread count (a dot, not a hardcoded number). Marking one or all
read invalidates the same query keys, so the bell and inbox agree. Clicking an
item marks it read and links to the related record for the user's role.
`NotificationsInbox` is shared by the doctor, receptionist, cashier, patient and
admin routes, with filters, pagination and resolved-state display.

The remaining demo arrays were removed from `frontend/src/lib/data.ts` and the
seed no longer inserts static `Notification` rows. `demo_seed.py` calls `notify()`
for its checked-in demo appointments, so even seed rows come from real events.

## Admin settings

The existing admin Notifications page keeps the external delivery log and
templates. Admin Settings gains a **Notifications** tab with four sections:

1. **Channels** — email (SMTP), SMS (Twilio) and WhatsApp (Twilio), plus a
   `console` provider for development/tests. Each card shows enabled/configured
   state, last success/error, a connection test and a rate-limited test message.
2. **Rules** — recipients, channels, enabled state and the queue/aging/reminder
   thresholds for every event.
3. **Delivery settings** — quiet hours, retry attempts/backoff, retention,
   sender defaults, queue thresholds, reminders and claim-aging bands.
4. **Delivery log** — external deliveries with channel/status filters, errors and
   retry.

Endpoints (all `@auth_required(Role.ADMIN)`, verified by tests and E2E):

| Method | Path |
|---|---|
| GET | `/admin/notification-deliveries` |
| POST | `/admin/notification-deliveries/:id/retry` |
| GET/PATCH | `/admin/notification-channels`, `/admin/notification-channels/:channel` |
| POST | `/admin/notification-channels/:channel/test` |
| POST | `/admin/notification-channels/:channel/test-message` |
| GET/PATCH | `/admin/notification-rules`, `/admin/notification-rules/:event_type` |
| GET/PATCH | `/admin/notification-settings` |
| GET/PATCH | `/admin/notification-templates`, `/admin/notification-templates/:id` |

Changing or adding a channel secret requires the admin's current password. The
personal profile settings let an admin identify themselves; the channel request
contains `password` and is checked against the stored hash. Wrong/missing
passwords return 403. Secret changes and all channel/rule/settings changes are
audit-logged with actor, before/after (secret values excluded) and field names.

## Channels, consent and quiet hours

`backend/app/integrations/messaging.py` provides SMTP email, Twilio SMS, Twilio
WhatsApp and a console adapter. Provider configuration comes from the encrypted
`channel_configs` row first, then environment defaults (`SMTP_*`, `TWILIO_*`, see
`backend/.env.example`). The console adapter masks recipient addresses in logs.

Patient external messages:

1. Only enabled channels with an address and an explicit granted consent record
   are considered.
2. The first channel in priority order (WhatsApp → SMS → email) is queued.
3. Remaining consented channels become fallback channels. A failed delivery is
   retried with exponential backoff; when attempts are exhausted the next
   consented channel is queued with that channel's address, never the previous
   channel's address.
4. A patient message created during quiet hours (default 21:00–07:00 hospital
   time) is scheduled for quiet-hours end. Staff alerts are exempt where the rule
   says so and are always created in-app immediately.
5. STOP/UNSUBSCRIBE webhooks append a denied consent record for the patient's
   channel; the next event will not queue an external message.

Staff in-app alerts ignore quiet hours and do not depend on a channel being
enabled. Delivery status webhooks are HMAC-SHA256 signed with
`NOTIFICATION_WEBHOOK_SECRET` and update `SENT`/`DELIVERED`/`FAILED`.

## Scheduled jobs

Celery beat (`backend/app/tasks/celery_app.py`) now schedules:

| Task | Schedule | Purpose |
|---|---|---|
| `notifications.dispatch_due` | 60s | Send queued external deliveries, retries and fallbacks |
| `notifications.queue_wait_scan` | 60s | Fire warning/escalation once per appointment; resolve when the patient enters consultation or leaves the queue |
| `notifications.appointment_reminders` | 300s | 24h/2h patient reminders |
| `notifications.archive_old` | daily | Delete read notifications older than the retention setting |
| `notifications.cash_reconciliation_check` | daily | Alert on today's cash discrepancy |
| `claims.check_aging` | daily | Aging claim alerts |

`NOTIFICATION_QUEUE_POLL_SECONDS` is documented for deployments that prefer the
poll interval in config. No new scheduler was introduced.

## Decisions

- **Extend, do not replace.** The existing `Notification` and template tables
  stay; new columns and three new tables cover the inbox, routing and settings.
- **Two records for two jobs.** `Notification` is the in-app inbox. External
  attempts are `NotificationDelivery` rows so a patient can receive an email,
  SMS or WhatsApp even when no portal account exists, and the delivery log has its
  own retry lifecycle.
- **Rules are data, not code.** Event recipients and thresholds are seeded
  defaults in `catalog.py` and editable rows at runtime. Settings edits that map
  to a rule threshold synchronize that rule so the two admin screens cannot
  disagree.
- **Twilio for both SMS and WhatsApp.** It was already the WhatsApp provider;
  SMTP is used for email. A console adapter keeps development and tests
  network-free.
- **Re-authentication only for secrets.** Admin role authorization already guards
  every settings endpoint. Requiring the admin's password again is reserved for
  secret changes, where the cost of a stolen session is highest. Non-secret
  settings remain one-click admin changes with audit.
- **Consent is explicit.** No consent row means no external patient message.
  Consent is checked again when a fallback channel is chosen.
- **Deduplication is per recipient.** The unique key combines the event/business
  key and the recipient user (or the delivery channel for external messages), so
  one event reaches several staff members without duplication on replay.

## Assumptions and known gaps

- The app uses the existing Celery beat; a deployment that does not run a worker
  will still create in-app notifications, but external delivery waits until the
  queue is dispatched (admin test messages send inline).
- Provider credentials may still come from environment variables for backward
  compatibility. A value saved in Settings takes precedence for SMTP/Twilio.
- WhatsApp uses the template key/name as the Twilio message body in this phase;
  approved Twilio content templates and media are out of scope.
- Quiet hours apply to external patient messages only. In-app staff alerts are
  always immediate.
- The delivery log records provider acceptance/status callbacks, not a full
  carrier-level analytics pipeline.
- Chat/messaging, analytics, SHA integration, unrelated doctor/reception/patient
  work, restyling and AI are out of scope as requested.
- The root `src/` Lovable demo was not modified; the active app is `frontend/`.

## Verification

Automated coverage added in `backend/tests/test_notifications_center.py`:

- real check-in recipients (assigned doctor only) and visit-completion recipients
  (cashier/reception, not doctor)
- queue warning and escalation thresholds, once-per-appointment behavior,
  roster recipients and clearing when the patient enters consultation
- appointment reminder delivery once, to the patient
- event dedupe replay protection
- external delivery success, retry/backoff, fallback with the correct address,
  consent refusal and STOP opt-out
- quiet-hours scheduling at quiet-hours end and staff-rule exemption
- HMAC status webhook (bad signature 401, valid 200) and opt-out webhook
- admin-only RBAC on every settings/channel/rule/delivery endpoint
- per-user notification isolation (list and mark-read)
- encrypted/write-only secrets: password re-auth, no secret in responses,
  non-secret edits preserving secrets, audit entries
- demo-seed regression: no static `Notification` rows
- frontend regression test (`frontend/src/lib/notifications.test.ts`) asserting
  the bell/inbox read the server API and `data.ts` has no notification fixtures

E2E `frontend/e2e/notifications.spec.ts` creates a walk-in through the API,
verifies the doctor's bell and inbox receive it, marks it read through the UI and
checks the read state persisted, confirms all staff inbox routes load, checks
403s for a doctor on admin notification endpoints, configures the console email
channel in Admin Settings, tests the connection, sends a test message and finds it
in the delivery log. The existing phase 2 patient-journey test also covers the
patient notifications route.

Verification commands used:

```bash
cd backend && .venv/bin/ruff check app tests
cd backend && .venv/bin/pytest -q
cd frontend && npm run lint
cd frontend && npx tsc --noEmit
cd frontend && npm run test
cd frontend && npm run build
cd frontend && npm run test:e2e
```
