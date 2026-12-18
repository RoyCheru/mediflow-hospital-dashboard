# Patient health trends (TRD-1..TRD-16)

Branch: `feature/patient-health-trends`, from `feature/lab-phase-4-reports-sharing-amendments`.

Base note: `origin/main` does not contain the phase 3/4 doctor dashboard, report
sharing or amendment work that this phase builds on, so this branch stacks on the
phase 4 branch. The preserved PRD rename (`backend/docs/MediFlow-PRD.md`) and
unrelated UAT evidence/report files were left untouched.

## Schema (migration `0019_patient_trends`, `0020_panel_superseded`)

Migration `0019_patient_trends` creates the trends tables; migration
`0020_panel_superseded` extends panel status with `superseded` and retires any
duplicate approved versions so only the current approved version per code is
live.

New tables created from the model definitions:

- `patient_conditions`: patient, name, optional code, active/resolved status,
  onset date, recorded/resolved by.
- `observations`: patient, measurement code (LOINC where the released snapshot
  carries one, otherwise the local parameter code), local display code/name,
  numeric or text value, unit, observed time, source (`lab_result`, `vitals`,
  `external`, `manual`), unique `source_id`, visit/lab item/lab result links,
  final/amended/entered-in-error status, flag, range snapshot/text, catalog
  version, method, sensitivity, ordering doctor, recorder, verifier, external
  source label, attachment link and unit-differs marker. Indexed by
  `(patient_id, measurement_code, observed_at)`.
- `monitoring_panels` and `monitoring_panel_items`: draft/approved panels per
  condition, versioned and linked to their predecessor; each item stores
  measurement code, display name/unit, better direction, optional target low/high,
  separate at-target/not-at-target intervals, meaningful-change threshold and
  unit, optional `applies_from_gestational_week`, and a source note.
- `patient_targets`: patient measurement target history with mandatory reason and
  author.
- `clinical_events`: visit, medication start/change/stop, diagnosis and other
  events with date, text, visit and author.
- `pregnancy_records`: LMP and/or EDD (the other is calculated), active/delivered/
  ended status, author and end information.

Approved panel items are immutable: ORM listeners refuse update/delete, and the
service creates a new draft version when an approved panel is edited.

The migration seeds three **draft-only** panels with source notes and empty
targets, intervals, thresholds and better directions:

- Diabetes (measurements listed; ADA Standards of Care in Diabetes 2026 source
  note; local protocol still to be added).
- Hypertension (measurements listed; source note explicitly says the clinical
  reviewer must complete the local guideline).
- Antenatal care (measurements listed; WHO 2016 source note; local schedule still
  to be added).

`test_trends_migration.py` verifies the 0018 → 0020 (head) → 0018 → 0020
round trip, that the three panels are drafts with source notes, 29 seeded items
and zero seeded targets.

## Observation capture

- On lab release (`app/lab/results.py::_release`) observations are created in the
  same transaction, before commit, from each row's **release snapshot** only.
  Values, units, flags, range snapshots, catalog version, method and sign-off are
  snapshot data; the live catalog is never read.
- The unique `source_id` (`lab_result:<row id>`) makes capture idempotent. A
  failed release rolls observations back with the result.
- On amendment release, existing final observations for that lab item become
  `amended` (kept in history but hidden by default) and the new version is
  captured as `final`.
- Vitals capture runs when a visit is created or updated: systolic and diastolic
  as separate observations of the same time, weight, height, temperature, pulse,
  respiratory rate, SpO2, and a computed BMI when weight and height exist.
- Unreleased, rejected and unverified results never create observations because
  only rows with `status = released` and a snapshot are captured.
- `flask backfill-observations [--dry-run]` scans released lab items and visits
  with vitals. It is idempotent via `source_id`; dry-run rolls back and prints
  the counts. A test confirms rollback and idempotency.
- Sensitive results carry `Observation.sensitive = True`. Trends shows them only
  to the ordering doctor (marked `sensitive` in cards, tooltips, table and point
  dots) and never to other clinicians or admins; lab roles do not have a trends
  view. The dashboard due list explicitly filters sensitive observations out for
  every role, including the ordering doctor.
- Vitals removed from a visit are marked `entered_in_error` (not left as stale
  final observations) and become final again if re-entered.
- `flask backfill-observations` captures every released result version (older
  versions as `amended`, latest as `final`) and logs a `SYSTEM` audit entry with
  a run reference.

## Panels, approval and targets

- Admin API: list/create/edit monitoring panels, view/update trend settings, and
  approve panels. The designated clinical reviewer doctor can list panels
  (`GET /admin/monitoring-panels`) and approve drafts; non-reviewer doctors and
  admins (when a reviewer is designated) receive 403.
- Approval requires the designated clinical reviewer (a doctor set in trend
  settings). If no reviewer is designated, an admin may approve only with a
  typed `clinician_confirmed` value. Approval records who and when and is
  audited.
- Approving a new version marks the prior approved version `superseded`, so
  trends and monitoring due return one current panel per code. Superseded
  versions are read-only.
- Editing an approved panel clones it into the next draft version; the approved
  version and its items are not modified. Editing draft or cloned items updates
  existing rows by measurement code (no delete/re-insert unique-key collision),
  adds new codes, removes omitted codes and rejects duplicate codes.
- Panel/item validation rejects non-numeric numbers, inverted targets, negative
  or zero intervals, non-positive thresholds, negative gestational weeks and
  duplicate panel codes with 4xx responses rather than 500s. Patient target
  validation rejects non-numeric values, inverted limits and missing limits.
- Patient-specific targets append a `PatientTarget` row with a mandatory reason.
  Trends prefer the patient target over the panel default and report the origin
  (`patient`, `panel`, or `none`).
- Admin Settings has a **Monitoring panels** tab for reviewer/AI-setting
  configuration and per-panel item editing/approval. Doctors have a **Monitoring
  review** page (`/doctor/monitoring-panels`) to list and approve drafts when
  they are the designated reviewer.

## Trends API

`GET /patients/<id>/trends?panels=&from=&to=&history=` returns:

- the patient's active/resolved conditions and pregnancy records;
- each approved panel's monitored measurements;
- per measurement, the final series points with value/text, unit, flag, range,
  source, visit, recorder/verifier, status/amended marker and comparability
  `change_marker` (unit, range, method or catalog version differs from the prior
  point);
- effective target, latest value/flag, change from previous with elapsed days,
  direction label/reason, at-target state, next due/overdue/never recorded and
  gestational age.
- context events in the period.
- `all_measurements` for observations not covered by an approved panel.

Direction is a pure server-side function:

- at least two final points are required;
- an approved `better_direction` and a non-empty meaningful-change threshold are
  required (otherwise no label, while numeric change and at-target state remain);
- lower/higher/band directions yield `improving` or `worsening` only beyond the
  threshold and `stable` within it;
- with three points, a prior change in the opposite direction beyond the
  threshold suppresses the label;
- band direction compares distance to the target band.

Comparability (TRD-10): change, direction, target comparison and chart series
use only the trailing same-unit run of final points. A unit change between the
latest and previous point yields `change: null`, `change_reason: "unit changed"`
(and direction reason), excludes the older unit from `comparable_series`, and
never mixes units on one chart axis or computes a misleading change. Points
carry `unit_differs`, `sensitive` and `change_marker` (unit/range/method/catalog
change) flags. The UI renders those markers in cards, point dots, a marker list
and the table.

Care gaps use the hospital-local calendar day of the last observation plus the
interval (so a result at 21:30 UTC on 31 Jan is 1 Feb in Nairobi), compared to
the hospital's today. At-target uses the at-target interval; otherwise the
not-at-target interval (falling back only when no target state can be
determined). Missing intervals mean no due date. With an interval but no final
observation the item is `never_recorded`; past due is `overdue`.

`GET /doctor/monitoring-due` lists the doctor's own patients with overdue
measurements, sorted by days overdue, excluding sensitive observations for all
roles. Draft panels matching an active condition are returned separately as
`pending_panels` (without items) so the UI can show a clear "panel awaiting
clinical approval" state; draft panels are never applied to measurements.

The trends table view contains a summary table plus a per-measurement table of
every individual observation (date/time, value, unit, flag, visit, recorder,
verifier, source, markers, sensitive). The chart tooltip shows date/gestational
week, value, flag, visit, verifier, markers and paired values.

## Medication, visits and external results

- Creating a visit writes a `visit` clinical event and captures vitals.
- Updating/creating a prescription writes a `medication_start` event.
- Condition creation/resolution writes `diagnosis` events.
- Manual clinical events are doctor-only and audited.
- Doctors can record structured external results with date, source label and
  optional attachment link. The observation is `external`, audited, and flagged
  `unit_differs` when its unit differs from an approved panel item without an
  approved conversion.

## Pregnancy and antenatal

- Doctors can add/edit pregnancy records from the patient page; an active record
  calculates gestational age from LMP (or from EDD minus 280 days).
- Pregnancy validation: only one active record per patient is allowed (409 on a
  second active, including reopening an ended record); future LMP, LMP more than
  42 weeks ago, and LMP/EDD pairs more than 14 days apart are refused with 422.
  The 14-day tolerance permits ultrasound-adjusted EDDs while rejecting clearly
  inconsistent pairs.
- Lab order context returns `pregnancy_suggested_status: "yes"` while a pregnancy
  is active; the order form does not pre-select a status. The doctor must
  explicitly confirm or change it before signing, and the signing endpoint
  enforces the same rule (`LAB_PREGNANCY_STATUS_REQUIRED` when an active record
  suggests a status or a selected test is pregnancy-sensitive). Ending/delivering
  the record removes the suggestion.
- Antenatal panel items carry optional `applies_from_gestational_week`; care-gap
  logic ignores items before that week. The chart uses gestational weeks on the
  horizontal axis only for the Antenatal panel's charts when an active pregnancy
  exists, not for general or other-panel charts.

## Doctor UI

- New **Health trends** tab on the doctor patient record modal (`doctor/patients`
  opens the record with `?patient=<id>`). It includes condition and pregnancy
  management, panel/range selectors, cards, charts, table view, targets, clinical
  events and external result entry.
- Cards show name, latest value/unit and flag, change and date gap, direction
  label, at-target/overdue badges and mini trend line.
- Expanding a card shows a line chart with reference/target bands and critical
  limit lines from the snapshot range, context event lines and change markers
  shown in the table/point markers. Blood pressure pairs systolic/diastolic lines.
- **Table view** is always available and is the keyboard-readable complete data
  view; flags/states use text badges, not colour alone.
- Empty states cover no approved panel, no matching data, never-recorded items and
  one-point series.
- The doctor dashboard has a **Monitoring due** widget linking to the patient
  record.
- Admin Settings gains **Monitoring panels**.

## Authorization and audit

- Trends/conditions/pregnancies/events read endpoints: doctors only, via the
  existing patient clinical relationship (`assert_can_view_clinical`). Admins,
  non-related doctors, reception, cashier, patient, lab technician, senior
  technologist and lab manager receive 403; unauthenticated 401. (TRD-14: only
  doctors who may open the patient's record can see them.)
- Writes (conditions, pregnancies, events, targets, external results) are doctor
  only and require the patient relationship; non-related doctors and admins
  receive 403.
- Panel administration (create/edit/settings) is admin; listing is admin or the
  designated clinical reviewer doctor; approval is the designated reviewer or an
  admin with typed confirmation when no reviewer exists.
- Audited: condition create/update, pregnancy create/update, clinical events
  create, external observations, target sets, panel create/update/clone/approve,
  trend settings updates, condition/pregnancy/event list reads, trends reads
  (`trends.read`), and backfill (`trends.backfill` with `actor_role=SYSTEM` and a
  run reference). Every list read records actor and patient.

## Deviations / known limitations

- **AI trend summary (TRD-16)** is optional and marked last: the setting/toggle is
  present and off by default, but no generated AI summary endpoint/UI was added in
  this pass. No patient name/contact or free text is sent anywhere.
- **Printable A4 trend summary (TRD-15, P2)** was not added.
- External result UI currently records structured values/date/source; attachment
  linking is supported by the API data model but not wired into the new external
  result modal (the existing visit external upload remains available).
- Admin panel screen supports viewing/editing/approving existing panels; creating
  a brand-new panel is available through the API but has no dedicated create
  form.
- Local parameter-code collision remains a known limitation: lab observations
  are matched to panel items by measurement code or local display code, so two
  different tests sharing one local code (for example a sensitive test and a
  chemistry test both using `k`) can merge into one series for the ordering
  doctor. Panels should use unique local or LOINC codes until panel items carry
  a test identity; sensitive observations remain filtered and marked.
- Reference bands and critical lines are drawn only when the comparable series
  has no reference-range change marker; otherwise the latest range is not
  extrapolated across the whole chart (range changes are listed as markers).
- Migration `0020_panel_superseded` intentionally updates duplicate approved
  panels to `superseded`; downgrade maps them back to `approved` because the old
  check constraint has no retired status. The 0019 downgrade drops trends tables
  (no data-preserving downgrade).
- `_observations_for` now filters by code/date in SQL, but trends still loads
  each matching patient observation per panel item; fine at 500 points, may be
  worth a single grouped query at much larger histories.
- The existing visit vitals are already structured JSON (`systolic`, `diastolic`,
  `weight_kg`, `height_cm`, etc.), so no duplicate free-text vitals migration was
  needed.

## Tests

- `backend/tests/test_trends.py` (28 tests), including the audit regressions:
  - release snapshot observation and idempotent re-capture; snapshot retained
    after a later catalog unit edit; amendment supersession and backfill restoring
    amended history;
  - vitals capture (BP pair, weight, height, BMI) and removed vitals marked
    `entered_in_error`;
  - trends with a pregnancy record returns 200 with gestational age and antenatal
    items, and applies `applies_from_gestational_week`;
  - approved panel + condition + external results + patient target → improving
    direction, patient target origin, at-target and overdue care gap; interval
    at-target vs not-at-target choice and never-recorded state; hospital-local
    calendar day overdue;
  - mixed-unit comparison: no change/direction/at-target, `comparable_series`
    excludes old units, change marker present;
  - sensitive observations marked for the ordering doctor, excluded from
    monitoring due, and 403 for admins/non-related doctors;
  - panel draft item edits, clone-on-edit, v2 approval superseding v1, reviewer
    list/approve access, draft `pending_panels` state and 4xx validation errors;
  - condition resolve by status only and reopening; pregnancy validation
    (future, >42 weeks, inconsistent dates), single active record and ending;
  - trends list reads audited and backfill SYSTEM audit with reference;
  - event visit-owner validation; 500-observation performance; direction labels
    for lower, higher, band, no threshold, one point and reversing series.
- `backend/tests/test_trends_migration.py`: 0019→0020 head round trip.
- Updated stale head assertion in `backend/tests/test_lab_reports_migration.py`.
- `frontend/src/lib/labPregnancy.test.ts`: explicit confirmation of a suggested
  active pregnancy.
- `frontend/src/lib/trends.test.ts`: marker labels, comparable chart series,
  gestational-week x-axis.
- `frontend/e2e/patient-trends.spec.ts`: condition/panel setup, external results,
  doctor patient record Health trends tab, improving/at-target card, chart,
  table view and Monitoring due dashboard list.

## Final delivery notes

1. Migrations: SQLite fresh round trip and dev PostgreSQL upgrade to
   `0020_panel_superseded (head)`. `flask backfill-observations --dry-run` on the
   dev database reported 7 lab observations and 52 vital observations with no
   changes (2026-12-15); after the fixes the backfill audit entry records a SYSTEM
   role and run reference.
2. Tests: targeted phase 5/3/4 suites and frontend build/typecheck/lint; full
   backend suite documented in the PR.
3. No mock data: panels are draft-only source-note configs with no targets,
   intervals or thresholds; observations come from real releases/vitals/manual
   entry/external entry.
4. Authorization: all new endpoints use server-side role checks; trends are
   doctors-with-relationship only (admin 403); non-related doctors 403 on reads
   and writes.
5. Unreleased/unverified/sensitive data: capture only released snapshots;
   sensitive observations filtered from other roles/due list/exports/AI input and
   marked for the ordering doctor.
6. Accessibility: table view includes individual observations, text labels,
   keyboard focusable controls; chart is supplemented by the table rather than
   being the only representation; tooltips are not the only source of flag, visit
   or verifier data.
7. PRD deviations: documented above (AI/print/attachment modal/new-panel form,
   local-code collision).
