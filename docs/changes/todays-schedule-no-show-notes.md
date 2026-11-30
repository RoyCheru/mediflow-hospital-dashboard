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
