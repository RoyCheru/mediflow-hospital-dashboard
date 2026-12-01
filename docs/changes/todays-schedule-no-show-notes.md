# Today's schedule and automatic no-show (APT-11 to APT-13, AUD-4)

Branch: `fix/todays-schedule-and-no-show`, from `feat/notifications-and-channel-settings`.
That branch is not merged into `main`, but this work depends on what it adds: the
notification service (`app/notifications`, used for the no-show alert), the
`system_settings` store and migration `0008_notification_center`, plus the BIL-18
billing work underneath it.

## Status mapping

| Spec name         | Code (`AppointmentStatus`) |
| ----------------- | -------------------------- |
| `scheduled`       | `SCHEDULED`                |
| `checked-in`      | `CHECKED_IN`               |
| `in-consultation` | `IN_CONSULTATION`          |
| `completed`       | `COMPLETED`                |
| `no-show`         | `NO_SHOW`                  |
| `cancelled`       | `CANCELLED`                |

The spec's `IN_PROGRESS` is `IN_CONSULTATION` here. The API accepts and returns
the code names.

## Confirmation

### 1. Problem 1 reproduced

Fixture (`tests/test_todays_schedule.py::_amina`): a `FOLLOW_UP` appointment in
status `SCHEDULED` at 10:00 today (hospital time), never checked in. A
completed appointment from yesterday is added to show the date mix. Responses
below were captured against the test app (SQLite) on 2026-11-30.

| Request | What it returned | File |
| --- | --- | --- |
| `GET /api/v1/admin/dashboard/summary` | `today_schedule` = `[fixture, SCHEDULED]`. No per-status counts. | `backend/app/admin/service.py:229` (`_today_schedule`) |
| Widget link | "View" goes to `/admin/appointments?tab=queue` (the Live Queue). | `frontend/src/routes/admin/index.tsx:619-621` |
| `GET /api/v1/admin/queue` | `{"date": "2026-11-30", "total_waiting": 0, "doctors": []}`: empty, correctly, because the queue is only `CHECKED_IN` and `IN_CONSULTATION`. No hint about today's other appointments. | `backend/app/admin/staff_service.py:285`, `backend/app/scheduling/service.py:925` |
| `GET /api/v1/admin/appointments` | Both rows (today's fixture and yesterday's), `meta.total = 2`. All dates. | `backend/app/admin/staff_service.py:149` |
| `GET /api/v1/admin/appointments?range=today` | Both rows again: `range` is ignored. The only way to narrow is to type today into the From and To date fields. | `frontend/src/components/admin/AllAppointments.tsx` (From/To inputs, no quick ranges) |

So the widget shows the appointment, its link leads to a view that by
definition cannot contain it, and the list that does contain it opens on every
date with no quick way to today. **Root cause confirmed**: the widget links to
the wrong view, and All Appointments has no date range shortcut (and no
default).

Failing tests (strict `xfail` until the fix lands):
`test_all_appointments_today_range`, `test_ranges_tomorrow_this_week_and_past`,
`test_today_boundaries_around_local_midnight`, `test_widget_counts_by_status`,
`test_live_queue_reports_todays_appointments_when_empty`,
`test_reception_and_doctor_can_list_today`. Two tests pass already and stay as
guards: the widget lists it while the queue does not
(`test_repro_widget_lists_it_but_the_live_queue_does_not`), and every queue
entry is in today's list (`test_queue_is_a_subset_of_today`).

### 2. How each role finds today's appointments today

| Role | Where | What it shows | Gap |
| --- | --- | --- | --- |
| Admin | Dashboard "Today's schedule" widget | First 6 of today's appointments, any status (cancelled included). | Link goes to the Live Queue; no status counts; cancelled rows mixed in. |
| Admin | Appointments → All Appointments | Every date, newest slot first, 15 per page; From/To date inputs. | No Today shortcut; opens on all dates. Today's unarrived patients are buried. |
| Admin | Appointments → Live Queue | Today's `CHECKED_IN`/`IN_CONSULTATION`, grouped by doctor. | Correct by design (APT-9), but an empty queue gives no hint that people are still expected. |
| Reception | Queue & Check-in (`/receptionist/queue`) | "Booked today: check in" (`CheckInList`): today's `SCHEDULED` only, plus the live queue board. | Shows only not-yet-arrived; completed and no-show rows of today are not visible there. |
| Reception | Appointments (`/receptionist/appointments`) | All dates (optional single Date input), Check in action on `SCHEDULED` rows. | Opens on all dates; no Today shortcut. |
| Reception | Dashboard (`/receptionist`) | Today's appointments list (client-computed date). | Read-only summary; no actions. |
| Doctor | Today's Queue (`/doctor/queue`) | "Checked in" panel plus "Booked today, not checked in" (`SCHEDULED` only). | Already separates the queue from unarrived patients. Today's completed and no-show rows are not shown. |
| Doctor | Appointments (`/doctor/appointments`) | Own appointments, all dates, optional Date input. | No Today shortcut. |
| Doctor | Dashboard (`/doctor`) | "Today's schedule" list is sample data (`todaySchedule` in `src/lib/doctor-data.ts`). | Not real data. Out of scope; noted below. |
| Cashier | n/a | Cashiers work from invoices, not appointments. | Not applicable. |

The reception and doctor screens pass a client-computed `date`
(`hospitalTodayIso()` in the browser). It uses the hospital time zone, but
"today" is decided on the client, not the server.

### 3. What exists for no-shows

- **Status and transitions** (`backend/app/scheduling/service.py:40-58`):
  `SCHEDULED → NO_SHOW` and `CHECKED_IN → NO_SHOW` are allowed; `NO_SHOW` is
  terminal. Walk-ins cannot be marked no-show (`transition`, line 809).
- **Manual action**: `POST /appointments/<id>/no-show` (reception, admin, and
  the owning doctor), and the admin "Update" dialog's status field
  (`PATCH /appointments/<id>`). Both go through `transition`, which writes an
  `appointment.status_change` audit entry and voids an open draft invoice
  (`void_open_draft`).
- **No job, no setting.** Nothing marks past-due appointments as no-show; there
  is no grace period setting. Past `SCHEDULED` rows stay `SCHEDULED` forever.
- **Reminders** (`app/tasks/notifications.py::appointment_reminders`): only
  select `SCHEDULED`, non-walk-in appointments, so a `NO_SHOW` is never
  reminded. A reminder deferred by quiet hours is dispatched later without
  rechecking the appointment status (`dispatch_delivery`); in practice
  reminders fire 24 h and 2 h before the slot, so this matters only for a
  quiet-hours deferral past the slot.
- **Queue-wait alerts** (`queue_wait_scan`): only `CHECKED_IN` rows; alerts
  for `NO_SHOW` (and other finished statuses) are resolved on each scan.
- **Live queue**: `CHECKED_IN` and `IN_CONSULTATION` only, so `NO_SHOW` is
  excluded.
- **Dashboard counts**: `stats.appointments_today` counts every status,
  including `NO_SHOW` and `CANCELLED`. The widget list also includes both.
- **No-show risk score** (`app/ai_assistance/service.py::no_show_score`):
  `NO_SHOW` rows over all non-walk-in appointments of the patient, so any
  appointment in `NO_SHOW` (manual or automatic) counts.
- **Analytics** (`app/analytics/service.py::no_show_report`): counts by
  current status.
- **Status history**: none. Only the audit entry `appointment.status_change`
  (with the new status, no previous status).
- **Audit log** (`app/common/audit.py::record_audit`, `app/audit/models.py`):
  rows are inserted through the ORM; ORM `before_update` and `before_delete`
  listeners raise, but that protects only ORM flushes. A raw
  `UPDATE audit_logs ...` succeeds (captured: rowcount 1;
  `test_audit_rows_cannot_be_updated_or_deleted_by_sql` fails with "DID NOT
  RAISE"). On the dev database the application connects as `mediflow`, which
  **owns** `audit_logs` and has INSERT, SELECT, UPDATE, DELETE and TRUNCATE on
  it. No code in `app/` updates or deletes audit rows (searched for
  `AuditLog`/`audit_logs` with update, delete and truncate).

### 4. Past-dated appointments still `SCHEDULED` (first-run effect)

Dev database (`public` schema, revision `0007_one_active_invoice`), queried at
22:14 EAT on 2026-11-30:

| Appointment | Slot (EAT) | Source | Status |
| --- | --- | --- | --- |
| `6f41ddca-dc08-4998-821a-b8b63ba290ef` | 2026-11-30 10:00 | `FOLLOW_UP` | `SCHEDULED` |

That one row is the real-world case from this report (today's 10:00 follow-up,
never checked in). On the first job run with the default 30-minute grace it
becomes `NO_SHOW`, with a system history row and an
`appointment.no_show_auto` audit entry. No other past row is `SCHEDULED`.
Status totals at that time: `COMPLETED` 10, `CANCELLED` 5, `CHECKED_IN` 3,
`SCHEDULED` 2, `IN_CONSULTATION` 1, `NO_SHOW` 1.

The dev database is at `0007`; migration `0008` (notifications) from the base
branch has not been applied there yet, so `flask db upgrade` will apply both
`0008` and this branch's migration.

## Root cause

Problem 1 is a navigation and filtering gap, not a data bug. The appointment was
correct in every query:

- the dashboard widget's "View" link pointed at the Live Queue
  (`/admin/appointments?tab=queue`), which by definition (APT-9) holds only
  checked-in and in-consultation patients;
- All Appointments had no quick date range and opened on every date, so
  today's not-yet-arrived patients were buried among past and future rows.

Problem 2 did not exist: nothing moved past-due appointments to no-show, so
they stayed `SCHEDULED` indefinitely.

## What changed

### Today's schedule (APT-11)

- **One day rule** (`backend/app/scheduling/today.py`): an appointment belongs
  to the hospital day of its slot; a walk-in, which has no slot, belongs to
  the day it arrived. The Live Queue (`queue()`), today's schedule, the
  dashboard widget and the ranges all use the same clause, so every queue
  entry is in Today.
- **Ranges on the server**: `GET /admin/appointments` and `GET /appointments`
  take `range=today|tomorrow|this_week|past|all`, combined with the other
  filters. "This week" is Monday to Sunday of the current hospital week.
  "Past" ends yesterday. An unknown range returns 400. Range metadata
  (`range`, `date_from`, `date_to`) is added to the response only when a
  range is asked for, so existing callers see no change.
- **Today hides cancelled rows** unless a status filter is chosen (the spec's
  definition of today's schedule). Other ranges show every status.
- **Counts**: the dashboard summary and `GET /admin/queue` return
  `today_counts` (scheduled, checked-in, in consultation, completed, no-show,
  total; cancelled left out). The widget's list leaves out cancelled rows too.
- **Frontend**: range chips (`AppointmentRangeChips`) on the admin All
  Appointments tab, the reception Appointments page and the doctor
  Appointments page. The range is in the URL (`?tab=all&range=today`),
  validated on load, and **Today is the default** when the page is opened
  without one. The list header shows the range and the count
  ("All Appointments · Today · 4 appointments"). A custom From/To date
  switches the range to All dates. The dashboard widget's "See all" link and
  each row open `?tab=all&range=today` and show the per-status counts. The
  empty Live Queue says "No patients checked in. N appointments scheduled
  today." with a link to the Today view.
- **Other roles**: reception's Appointments page now opens on Today, with
  Check in on scheduled rows and Override no-show on today's no-shows. The
  Queue & Check-in page keeps its "Booked today" list beside the live
  queue. Doctors' Appointments page opens on Today (own appointments only, all
  statuses). Their Today's Queue page keeps the checked-in queue and the
  "Booked today, not checked in" list as separate panels. Cashiers do not
  work from appointments, so nothing changes for them.

### Automatic no-show (APT-12)

- **Data** (migration `0009_appointment_no_show`, reversible, idempotent):
  - a new `appointment_status_history` table (appointment, from status, to
    status, actor user, actor type `system`/`user`, reason, created at);
  - two new columns on `appointments`, `no_show_overridden_at` and
    `no_show_overridden_by_id`;
  - the `appointment.no_show` notification rule and template.
- **Settings** live in the existing `system_settings` table: `no_show_auto_enabled`
  (default true) and `no_show_grace_minutes` (default 30, allowed 5–240).
  Missing rows fall back to the defaults. `GET`/`PATCH
  /admin/appointment-settings` is admin-only. A change is audit-logged as
  `appointment_settings.update` with the old and new values, and applies on
  the job's next run, because the job reads the settings each time.
- **Job** (`app/scheduling/no_show.py::mark_due_no_shows(now=None)`):
  - It is one conditional
    `UPDATE appointments SET status = 'NO_SHOW' WHERE status = 'SCHEDULED' AND source <> 'WALK_IN' AND scheduled_start IS NOT NULL AND scheduled_start <= now - grace AND no_show_overridden_at IS NULL RETURNING id, scheduled_start`.
  - It is stateless and idempotent: each run catches up on anything a missed
    run left behind.
  - For each row it marks, it writes:
    - a system history row;
    - an `appointment.no_show_auto` audit entry with the slot (UTC and local)
      and the grace period used;
    - a void of any open draft invoice (drafts start at check-in, so this
      is rare);
    - resolution of any queue-wait alerts;
    - an outbox event.
  - After the commit, it sends an in-app notification (severity INFO) to
    receptionists and admins.
- **Scheduler**: Celery beat entry `appointment-no-show` runs
  `app.tasks.appointments.mark_no_shows` every 60 s. Locally:
  `celery -A app.tasks.celery_app.celery worker -B`, or run it once with
  `flask mark-no-shows`. `--now 2026-11-30T08:00:00+00:00` sets the clock;
  give it an offset, because a time without one is read as UTC.
- **Concurrency**:
  - `transition()` (check-in, start, complete, cancel, manual no-show) now
    takes a row lock and re-reads the status before changing it.
  - If the job's update lands first, a check-in that loaded the row earlier
    sees `NO_SHOW` and gets a 409: "This appointment was marked as a
    no-show. Use Override no-show…".
  - If the check-in lands first, the job's `WHERE status = 'SCHEDULED'` no
    longer matches and the row is skipped.
  - Postgres tests cover both orders with real concurrent transactions.
- **Side effects**:
  - No-shows are not in the Live Queue or the waiting counts, because the
    queue is `CHECKED_IN`/`IN_CONSULTATION` only.
  - Reminders select only `SCHEDULED` rows. A reminder delivery already
    queued (for example, deferred by quiet hours) is now cancelled at
    dispatch time if the appointment is no longer scheduled.
  - Queue-wait alerts only consider `CHECKED_IN` rows, and the job resolves
    any open ones.
  - The no-show risk score counts appointments currently in `NO_SHOW`, so
    automatic no-shows count. An overridden one no longer does, because the
    patient came.
- **Status history from now on**: every `transition()` and `reschedule()`
  also writes a history row (actor type `user`), so the timeline covers manual
  changes too. Appointments changed before this release have no history rows.

### Override (APT-13)

- `POST /api/v1/appointments/<id>/no-show-override`, body
  `{target_status, reason}`. `target_status` accepts `CHECKED_IN`/`checked-in`
  or `SCHEDULED`/`scheduled`.
- Roles: reception and admin. Everyone else gets 403 from the decorator.
- Validation and checks, in order:
  1. An invalid target, or a reason shorter than 10 characters after
     trimming (including a missing, empty or whitespace-only one), gives 422.
  2. Under a row lock, an appointment not in `NO_SHOW` gives 409.
  3. The role rules apply:
     - **Reception**: target `CHECKED_IN` only, and only for an appointment
       on today's hospital date. Anything else gives 403.
     - **Admin**: `SCHEDULED` for any date. `CHECKED_IN` only for today's
       appointments; otherwise 409.
- This tightens the spec's "admin to checked-in for any date". The live queue
  is per hospital day, so a past day's appointment checked in today would
  appear in no queue while the queue-wait alerts fired for it. For a past day,
  an admin restores the appointment to `SCHEDULED` and then reschedules or
  cancels it.
- In one transaction the override:
  - sets the status and `no_show_overridden_at`/`_by_id`;
  - for `CHECKED_IN`, sets `checked_in_at` and `arrived_at` to now and
    creates the encounter draft, as a normal check-in does;
  - writes a history row (actor, from, to, reason);
  - writes an `appointment.no_show_override` audit entry (actor, role,
    appointment, from, to, reason).

  Any failure rolls all of it back. The SHA eligibility check and the
  "checked in" notification to the doctor run after the commit, as on the
  normal check-in path.
- The job never re-marks an overridden appointment (`no_show_overridden_at IS NULL`).
- `GET /appointments/<id>/status-history`: admin, reception, and the
  appointment's own doctor. Cashier and patient get 403.

### Append-only audit (AUD-4)

- **Method: database triggers**, not REVOKE. The application connects as the
  role that owns the tables (`mediflow`), and an owner can re-grant itself
  privileges, so revoking would not hold.
  - **Postgres**: a `BEFORE UPDATE OR DELETE` row trigger and a
    `BEFORE TRUNCATE` statement trigger on `audit_logs` and
    `appointment_status_history`. Both call `mediflow_refuse_change()`, which
    raises `insufficient_privilege` "… is append-only".
  - **SQLite** (tests): `BEFORE UPDATE` and `BEFORE DELETE` triggers that
    `RAISE(ABORT)`.
  - The triggers are created with the tables (`create_all`, so tests and
    fresh databases have them) and by migration `0009` for existing
    databases.
- **Known limit**: the owner role can still `ALTER TABLE … DISABLE TRIGGER`
  or drop the table. Closing that needs a separate non-owner runtime role
  with only INSERT and SELECT on these tables. That is a deployment change,
  so it is recorded here and not done.
- No application code updates or deletes audit rows. The existing ORM
  listeners stay as a first line of defence. `notification archive_old`
  deletes notifications, not audit rows.

### Frontend (APT-12/13)

- `No Show` uses the existing badge colour (danger). The status filter
  already offered No Show.
- No-show rows appear in Today and All Appointments and never in the Live
  Queue.
- **Override no-show** row action, mirroring the server rules
  (`src/lib/noShowOverride.ts`):
  - on admin All Appointments, for today's no-shows (check in or restore)
    and past ones (restore only);
  - on reception Appointments, for today's no-shows only.
- The override dialog:
  - offers only the targets the role may choose;
  - requires a reason of at least 10 characters (also checked on the
    server);
  - shows the server's error;
  - after success, invalidates the admin, front desk, reception, clinical and
    doctor query roots, so the widget, Today, the Live Queue and the
    reception lists refresh without a reload.
- The admin appointment details dialog shows the status timeline: system or
  person (with role), from → to, reason and time.
- **Settings → Appointment rules** tab (admin settings page, next to Profile
  & security, Staff access and Notifications):
  - a toggle and a grace-period field, with helper text and 5–240
    validation;
  - non-admins never reach this page (admin route), and the API returns 403
    to them.

## Decisions

| Decision | Choice | Why |
| --- | --- | --- |
| Default range | Today, when the page has no `range` | Staff open the page for today's work; All dates is one click away, and the backend default stays all dates (APT-8). |
| Today and cancelled | Hidden unless a status filter is set | The spec's definition of today's schedule. |
| Week | Monday to Sunday, hospital time | ISO week, as in the rest of the app. |
| Grace | Default 30 min, allowed 5–240, `slot + grace <= now` flips | As specified; the boundary is inclusive ("at slot + grace it flips"). |
| Override targets | Reception: checked-in, same day. Admin: scheduled any day, checked-in same day | Tightened from "admin checked-in any date" (above). |
| Audit enforcement | Triggers (Postgres and SQLite) | Works for the owning role; REVOKE would not. |
| Settings store | Existing `system_settings` | No new table needed; defaults in code. |
| Walk-ins | Never auto no-show | They have no slot and arrive checked in (`ck_appointments_walk_in_arrived`). |
| Notification recipients | Receptionists and admins, INFO, in-app only | As specified; the doctor is not alerted. |

## First-run effect

- **Dev database**: one appointment (`6f41ddca…`, today's 10:00 follow-up)
  becomes `NO_SHOW` on the first run after `flask db upgrade`. Its history
  and audit entry are written at that time. Nothing else in the dev data is
  past due.
- **E2E schema**: three old seeded `SCHEDULED` rows were past due at upgrade
  time. They become no-shows the first time the job runs there.

## Files changed

- **Backend**:
  - `app/scheduling/today.py`, `no_show.py`, `settings.py` (new).
  - `app/scheduling/models.py`, `service.py`, `routes.py`.
  - `app/admin/service.py`, `staff_service.py`, `staff_routes.py`.
  - `app/common/append_only.py` (new), `app/audit/models.py`.
  - `app/notifications/catalog.py`, `service.py` (reminder guard).
  - `app/tasks/appointments.py` (new), `app/tasks/celery_app.py`.
  - `app/cli.py` (`mark-no-shows`).
  - `migrations/versions/0009_appointment_no_show.py`.
  - Tests:
    - `test_todays_schedule.py`, `test_no_show.py` and
      `test_appointment_no_show_migration.py`;
    - `e2e_fixtures.py`, which Playwright uses to create a slot that is
      already in the past.
- **Frontend**:
  - `src/lib/appointmentRanges.ts`, `src/lib/noShowOverride.ts`,
    `src/lib/api/appointmentRules.ts`.
  - `src/components/AppointmentRangeChips.tsx`,
    `OverrideNoShowDialog.tsx`, `AppointmentStatusTimeline.tsx`,
    `admin/AppointmentRulesSection.tsx`.
  - `src/components/admin/AllAppointments.tsx`, `LiveQueuePanel.tsx`.
  - Routes `admin/index.tsx`, `admin/appointments.tsx`,
    `admin/settings.tsx`, `receptionist/appointments.tsx`,
    `doctor/appointments.tsx`.
  - `src/types/api.ts`.
  - Unit tests, and `e2e/todays-schedule.spec.ts`.

## Assumptions and known gaps

- The status timeline starts with this release. Older appointments show "No
  status changes recorded yet".
- The manual `POST /appointments/<id>/no-show` (reception, admin, doctor)
  and the admin Update dialog's status field still exist. Both go through
  `transition()` and now write history. They are left as they were (out of
  scope); a manual no-show is not an "override".
- The owner-role limit on triggers, described above.
- The dashboard stat card `appointments_today` still counts every status,
  cancelled included. Only the widget and the counts follow the Today
  definition.
- The widget shows the first six of today's rows by time. The counts and
  "See all" cover the rest.

## Other bugs noticed (not fixed)

- ~~The doctor dashboard showed sample data.~~ **Fixed in a follow-up commit.**
  The four panels that were tagged "Sample data" now read real records:
  - **My week**: consultations per day from `/visits/mine`, and the week's
    totals from `/reports/my-stats`.
  - **Quick patient search**: the doctor's own patients from `/patients`; each
    result opens the record on My Patients (`?patient=<id>`).
  - **Schedule & availability**: today's shift and slot length from
    `/doctors/me/availability`, today's open slots from `/availability`, my
    appointments today from `/appointments?range=today`, and upcoming time
    off.
  - **New results**: the doctor's `attachment.uploaded` notifications.

  The sample stores `src/lib/data.ts` and `src/lib/doctor-data.ts`, and
  `PatientRecordDialog` (which rendered only sample patients), are deleted.
  The remaining "Page scaffold ready" placeholder pages (cashier dashboard,
  doctor AI, settings pages) show no records. The in-memory demo
  conversations in `TopBarActions` stay, as AGENTS.md requires.
- `GET /availability` falls back to `date.today()` (server date, not the
  hospital day) when no date is given (`scheduling/routes.py`).
- Several screens compute "today" in the browser (`hospitalTodayIso()`) and
  send it as `date`: the reception dashboard, `CheckInList` and the doctor
  queue's booked list. The time zone is right, but the date can differ from
  the server's if the client clock is wrong. The new Today views use the
  server range.
- The test helper `_create_appointment` stores aware local datetimes
  as-is. On SQLite that saves local wall time as if it were UTC. The new
  tests convert to UTC first, as the application does.

## Verification

| Check | Result |
| --- | --- |
| Step 1 reproduction tests (`test_todays_schedule.py`, `test_no_show.py`) | All failed as strict xfail on the first commit; all pass now (SQLite). |
| `test_no_show.py` + `test_todays_schedule.py` on Postgres | Pass, including TRUNCATE refusal and both orders of a real concurrent check-in vs. job. |
| Migration `0009` | Round trip on SQLite (`test_appointment_no_show_migration.py`); upgrade, downgrade and re-upgrade on the seeded Postgres E2E schema; the trigger refuses `UPDATE audit_logs` there. |
| Existing suites near the change (admin views, queue, dashboard days, date filters, scheduling, walk-ins, front desk) | Pass. One existing test needed no change once range metadata was made opt-in. |
| Full backend suite | **Not completed**: it takes over an hour on this machine and was cut off twice when the session ended. The partial run (first ~16%) had no failures. |
| Frontend type-check, lint (9 old warnings), vitest (48) and build | Pass. |
| E2E `todays-schedule.spec.ts` (Postgres backend) | Passes: dashboard → Today, Live Queue excludes the patient, All dates, grace validation and save, job via `flask mark-no-shows --now`, reception override with required reason, queue, timeline, audit log, reception has no rules settings (403). |
| Full Playwright suite | **Not completed cleanly**: the one full run overlapped the backend suite on the same machine and failed from the first specs onward (sign-in and dashboard loads timing out), then died with the session. Two specs encoded the old behaviour and were updated: the widget → Live Queue link test and the "check in a booked patient" test, which assumed the list opened on all dates. |

To run the new E2E against Postgres: start the backend on the E2E database,
then `E2E_DATABASE_URL=<same URL> PW_NO_WEBSERVER=1 npx playwright test todays-schedule`.
With the default config (SQLite started by Playwright) no variable is needed.

To run locally: `flask db upgrade` (applies `0008` and `0009` on the dev
database), then either `flask mark-no-shows` once or a Celery worker with beat.
