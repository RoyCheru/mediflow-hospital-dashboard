# Laboratory phase 3: result entry, safeguards, verification and release

Branch: `feature/lab-phase-3-results-verification`, from
`feature/lab-phase-2-orders-specimens`.

Why not `main`: phase 2 (orders, specimens, the worklist) is not merged yet,
and `main` has newer Lovable commits. This branch stacks on phase 2, which
stacks on phase 1 (`feat/lab-foundation-catalog`). Merge those first; this
PR's diff is then only phase 3.

Out of scope (later phases): PDF and printed reports (the buttons are present
and disabled, "Coming in the next phase"), amendments of released results,
patient portal results, QC and analyzer interfaces. Which results reach
patients, and how, will be decided in a later phase. In this phase no result
reaches a patient.

## Schema (migration `0013_lab_results`)

- `lab_results`: one row per parameter of an ordered test (unique
  `item_id, parameter_code`). Stored:
  - the result: the value (numeric or text), the unit, the value and unit as
    typed, the not-performed reason, the flag, the range applied and the
    calculation (formula version, inputs, lot);
  - the interpretation: the system text and the edited text, plus the
    technician's comment;
  - the plausibility override (reason, actor, time) and the delta check
    (failed, the previous value, acknowledgment actor and time);
  - sign-off: performer, verifier, `self_verified`, `released_at`, and the
    release `snapshot`.

  Database checks: a released row must have a snapshot. A SQLAlchemy listener
  refuses any update or delete of a released row.
- `lab_result_attachments`: scanned slips and images (PDF, PNG and JPEG, up
  to 10 MB), stored under `lab/{order}/{item}/{uuid}` with a SHA-256 checksum.
- `lab_critical_communications`: who was told, their role, when, the method
  (phone, in person or secure message), whether read-back was confirmed, and
  who recorded it.
- `lab_critical_alerts`: one per released critical item. It records the
  doctor, the release time, the acknowledgment (actor, time, note, and
  whether an admin acknowledged on the doctor's behalf) and the escalation
  (time and recipients).
- New `lab_order_items` columns:
  - item-level interpretation and comment;
  - `results_entered_at` and the submitter;
  - return count, reason, actor and time;
  - verifier, time and `self_verified`;
  - `released_at`.
- `lab_tests.differential` (codes, total, tolerance) and
  `lab_parameters.alternate_units` (unit, factor, offset). Both are part of
  the versioned catalog snapshot, so they change only through re-approval.

The migration is idempotent and reversible, like 0010 to 0012, and additive
only. It is verified by a SQLite round trip (`test_lab_results_migration.py`)
and on the dev PostgreSQL database with existing phase 2 orders.

## Item states

The flow is `in_processing → results_entered → verified`, plus a return,
`results_entered → in_processing`, which keeps the first processing timestamp.
`verified` is final in this phase: verify and release are one action. A
specimen rejected while its items are still being entered discards their
drafts (each discard is audited). Items already submitted block the rejection
with the usual 409.

## Result entry (LAB-10)

`/lab/results/$itemId`, linked as "Enter results" from Sample Processing.

- Keyboard-first grid: Enter saves the cell and moves to the next one. Every
  change autosaves as a draft.
- Coded and semi-quantitative parameters use one-click options from the value
  set. Titres are checked against `1:n`. Free text is limited to 500
  characters.
- Calculated parameters are read-only. They are computed on the server from
  the pinned catalog version and show the formula version (and the reagent
  lot for coagulation), or "Awaiting inputs".
- Flag and range: a provisional flag is shown while typing, from the range on
  screen (`lib/labFlags.ts`). The saved flag and range come from the server,
  using the patient's sex, age at collection and the approved ranges at
  collection.
- Alternate units: a value may be typed in an approved alternate unit. It is
  converted and stored in the parameter's unit, and both values are kept.
  Any other unit is a 422.
- The system interpretation is editable. The audit log keeps the system text.
- Technician comment and attachments.

## Safeguards (LAB-11)

- **Plausibility:** a value outside the parameter's plausible limits is
  refused (409 `LAB_IMPLAUSIBLE`) unless it is confirmed with a reason of at
  least 5 characters. The confirmation is stored, audited and shown to the
  verifier.
- **Delta:** compared with the patient's last released result for the same
  test and parameter within the window (absolute or percent). A failed delta
  must be acknowledged before submission (409 `LAB_DELTA_UNACKNOWLEDGED`).
- **Differential:** the listed parameters must add up to the total within the
  tolerance before submission (409 `LAB_DIFFERENTIAL_TOTAL`). The grid shows
  a running total.
- **Completeness:** every required parameter needs a value or a
  not-performed reason (409 `LAB_RESULTS_INCOMPLETE`, which lists the missing
  ones).
- **Lock on submit:** after submission, entry is read-only until the item is
  returned.

## Verification and release (LAB-12, LAB-1)

- The Verification Queue tab lists flagged items first (critical, delta,
  plausibility override, resubmitted after a return; abnormal is shown too).
- Verify and release works per item, per order (`POST
  /lab/orders/<id>/verify`) and in bulk. Bulk accepts 1 to 100 items, all or
  nothing, and only items with no flags at all (409 `LAB_BULK_HAS_FLAGS`).
- **Return with reason:** entry reopens, the return count goes up, and the
  performers are notified in-app.
- **Separation of duties:** when "Require a separate verifier" is on (the
  default), a performer or the submitter gets 403 `LAB_SELF_VERIFICATION`.
  When it is off, self-verification is allowed, but the result is marked
  "self-verified" in the queue, in the snapshot and in the clinician view, and
  it is audited as `lab.results_self_verified`.
- The lab manager and the admin may change this setting. The admin may change
  only this one (any other key is a 403).

## Critical values (LAB-13)

- A critical item cannot be released until a communication record exists
  (409 `LAB_CRITICAL_NOT_COMMUNICATED`).
- Release creates an alert. The ordering doctor sees a persistent banner on
  every doctor page, and the result in the visit, until they acknowledge it.
  The acknowledgment is recorded with their name and the time. An admin may
  acknowledge on the doctor's behalf only with a note.
- Escalation: a Celery beat job (`app.tasks.lab.critical_escalation`, every
  60 s) notifies admins about alerts unacknowledged for longer than
  `critical_escalation_minutes` (default 30, settable 1 to 1440 in Lab
  settings). Each alert is escalated once and the escalation is audited.
- The worklist's Critical Alerts KPI is live and opens the alerts view.
- The doctor gets in-app, WhatsApp and SMS messages, quiet-hours exempt. The
  external messages say only that a critical result is ready, with no test
  name and no values.

## Release snapshot (LAB-14)

At release, each result stores a snapshot of what the clinician will see:
- the parameter, the value as displayed, the unit, and the value as entered;
- the flag and range, and whether it is critical;
- the patient's sex and age at collection;
- the catalog version, the formula version and the interpretation (result and
  item level), plus comments;
- the safeguards that fired;
- the performer, the verifier, `self_verified` and the timestamps.

The clinician view reads only snapshots, so later catalog edits never change a
released report. Released rows are immutable at the ORM level.

## Visibility (server-enforced)

- Before release, a clinician sees only the item's state (pending, in lab,
  awaiting verification, released, cancelled), never values, flags, comments
  or attachments. This holds on every route: order serialization, the
  worksheet (lab roles only), attachments (404 for doctors until release, and
  only on their own orders) and the critical alerts list (released items only).
- An admin may read unreleased results; each read is audited as
  `lab.results_audit_view`.
- Sensitive tests: non-lab users see "Restricted test". External messages
  for any lab result carry no test name and no values, only that a report is
  ready.
- Patients get nothing in this phase: no portal results and no messages.

## Notifications

| Event | Who | Channels |
|---|---|---|
| `lab.results_released` | ordering doctor | in-app, WhatsApp, email |
| `lab.critical_result` | ordering doctor | in-app, WhatsApp, SMS (CRITICAL, quiet-hours exempt) |
| `lab.critical_escalated` | admins | in-app |
| `lab.results_returned` | performing technicians | in-app |

Staff external delivery is new. `notify()` queues WhatsApp, SMS and email to a
staff user's own phone or email when the event context sets `staff_external`.
These deliveries have no patient, a per-user dedupe key, and the usual
fallback channels.

Fix found along the way: `notify()` used to queue patient WhatsApp and email
for any event with a patient in its context, even when the rule did not list
the patient. The patient now gets external messages only as a recipient
(rule role PATIENT, or `patient_notify`). Every existing rule with external
channels lists PATIENT, so their behaviour is unchanged. Also, dispatching
now falls back to the default template text when no template row exists.

## Audit

Every step is audited:
- each draft save (before and after values);
- plausibility overrides and delta acknowledgments;
- submission, return, verification, self-verification and release;
- communication records, acknowledgments and escalations;
- attachment uploads, admin reads of unreleased results, and discarded drafts.

## Authorization (server-side, every endpoint)

| Action | Roles |
|---|---|
| Enter, submit, attach | LAB_TECHNICIAN, SENIOR_LAB_TECHNOLOGIST |
| Verify, release, return, bulk verify | SENIOR_LAB_TECHNOLOGIST |
| Record a critical communication | LAB_TECHNICIAN, SENIOR_LAB_TECHNOLOGIST |
| Read the worksheet (unreleased) | lab roles, LAB_MANAGER, ADMIN (audited) |
| Read released results, attachments, alerts | the above plus the ordering DOCTOR (own orders only) |
| Acknowledge a critical alert | the ordering DOCTOR; ADMIN on their behalf with a note |
| Edit lab settings | LAB_MANAGER; ADMIN only `require_separate_verifier` |

## Tests

- `backend/tests/test_lab_results.py` (30 tests, also run on PostgreSQL):
  - flags at every boundary, including the critical thresholds;
  - age- and sex-specific ranges;
  - calculated fields and formula versions;
  - unit conversion and refused units;
  - coded values;
  - plausibility refusal and override;
  - delta failure and acknowledgment;
  - the differential total and completeness;
  - the lock on submit;
  - return and resubmission;
  - separation of duties, with the setting on and off;
  - bulk verify (unflagged only, all or nothing) and per-order verify;
  - critical values: the communication block, acknowledgment, the admin on
    behalf, and escalation once after the timeout;
  - snapshot immutability across a catalog change;
  - no clinician access before release, on every route;
  - sensitive tests;
  - no patient messages;
  - attachments: type, size and content checks;
  - the audit trail;
  - the authorization matrix;
  - a rejection discarding drafts.
- `backend/tests/test_lab_results_migration.py`: 0013 round trip.
- `backend/tests/test_lab_catalog.py`: the phase 1 settings assertions now
  expect the new escalation setting and the admin's narrow PATCH right.
- `frontend/src/lib/labFlags.test.ts`: the provisional flag boundaries.
- `frontend/e2e/lab-results.spec.ts`:
  - entry, then submit;
  - the senior technologist records the critical communication and releases;
  - the doctor sees the banner and the result, and acknowledges.

## Deviations and decisions

- Branch base: as above.
- Escalation goes to admins. The PRD says "supervisor or admin", and there is
  no supervisor relationship in the user model.
- Verify and release are one action. A verified result is released
  immediately, so `verified` is the final item state in this phase.
- "Amended input" in the verifier's flags is read as "resubmitted after a
  return". Amending released results is a later phase.
- Staff external messages (to the doctor's own phone or email) need no
  patient consent, because they carry no patient data beyond "a result is
  ready".
- PRD: `backend/docs/MediFlow-PRD.md` is still the user's uncommitted rename
  of `PRD.md` and is left uncommitted. Its LAB-1 and LAB-10 to LAB-14 rows
  match this behaviour, with the refinements above.
- Dev: the Celery worker runs with `-c 2` on small machines. The default
  concurrency used about 1.2 GB and starved the test runs.
