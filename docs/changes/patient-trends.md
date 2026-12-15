# Patient health trends (TRD-1..TRD-16)

Branch: `feature/patient-health-trends`, from `feature/lab-phase-4-reports-sharing-amendments`.

Base note: `origin/main` does not contain the phase 3/4 doctor dashboard, report
sharing or amendment work that this phase builds on, so this branch stacks on the
phase 4 branch. The preserved PRD rename (`backend/docs/MediFlow-PRD.md`) and
unrelated UAT evidence/report files were left untouched.

## Schema (migration `0019_patient_trends`)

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

`test_trends_migration.py` verifies the 0018 → 0019 → 0018 → 0019 round trip,
that the three panels are drafts with source notes, 29 seeded items and zero
seeded targets.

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
- Sensitive results carry `Observation.sensitive = True`. Trends visibility
  accepts them only for the ordering doctor or lab roles; admin/other clinicians
  do not receive them. The dashboard due list excludes them.

## Panels, approval and targets

- Admin API: list/create/edit monitoring panels, view/update trend settings, and
  approve panels.
- Approval requires the designated clinical reviewer (a doctor set in trend
  settings). If no reviewer is designated, an admin may approve only with a
  typed `clinician_confirmed` value. Approval records who and when and is
  audited.
- Editing an approved panel clones it into the next draft version; the approved
  version and its items are not modified.
- Patient-specific targets append a `PatientTarget` row with a mandatory reason.
  Trends prefer the patient target over the panel default and report the origin
  (`patient`, `panel`, or `none`).
- Admin Settings has a **Monitoring panels** tab for reviewer/AI-setting
  configuration and per-panel item editing/approval.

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

Care gaps use last observation date plus interval. At-target uses the at-target
interval; otherwise the not-at-target interval (falling back only when no target
state can be determined). Missing intervals mean no due date. With an interval but
no final observation the item is `never_recorded`; past due is `overdue`.

`GET /doctor/monitoring-due` lists the doctor's own patients with overdue
measurements, sorted by days overdue, excluding sensitive observations.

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
- Lab order context returns `pregnancy_suggested_status: "yes"` while a pregnancy
  is active; the order dialog clearly shows that the pregnancy record suggests
  “Pregnant” and the doctor must explicitly confirm/change it before signing.
  Ending/delivering the record removes the suggestion.
- Antenatal panel items carry optional `applies_from_gestational_week`; care-gap
  logic ignores items before that week. The chart uses gestational weeks on the
  horizontal axis when an active pregnancy exists.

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

- Trends/conditions/pregnancies/events read endpoints: doctor via the existing
  patient clinical relationship, admin per the existing clinical-read rule.
  Reception, cashier, patient, lab technician, senior technologist and lab manager
  receive 403; unauthenticated 401. Lab roles do not get a trends view.
- Writes (conditions, pregnancies, events, targets, external results) are doctor
  only.
- Panel administration is admin; approval is the designated doctor reviewer or an
  admin with typed confirmation when no reviewer exists.
- Audited: condition create/update, pregnancy create/update, clinical events,
  external observations, target sets, panel create/update/clone/approve, trend
  settings updates, backfill, and every trends read (`trends.read`).

## Deviations / not included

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
- The existing visit vitals are already structured JSON (`systolic`, `diastolic`,
  `weight_kg`, `height_cm`, etc.), so no duplicate free-text vitals migration was
  needed.

## Tests

- `backend/tests/test_trends.py` (12 tests):
  - release snapshot observation and idempotent re-capture;
  - amendment marks old observation amended and adds final version;
  - vitals capture (BP pair, weight, height, BMI);
  - approved panel + condition + external results + patient target → improving
    direction, patient target origin, at-target and overdue care gap;
  - pregnancy gestational age, EDD calculation, order prefill suggestion and
    clearing on end;
  - authorization matrix (patient/reception/cashier/lab roles 403, unauthenticated
    401);
  - panel approval without reviewer (typed confirmation) and clone-on-edit;
  - backfill dry-run/idempotency;
  - sensitive observations visible to ordering doctor, excluded for admin;
  - unit change marker;
  - 500-observation response under one second;
  - direction labels for lower, higher, band, no threshold, one point and
    reversing series.
- `backend/tests/test_trends_migration.py`: 0019 round trip.
- Updated existing phase 3/4 tests for the new order-context key and head
  revision.
- `frontend/e2e/patient-trends.spec.ts`: condition/panel setup, external results,
  doctor patient record Health trends tab, improving/at-target card, chart,
  table view and Monitoring due dashboard list.

## Final delivery notes

1. Migrations: SQLite fresh round trip and dev PostgreSQL upgrade to
   `0019_patient_trends (head)`. `flask backfill-observations --dry-run` on the
   dev database reported 7 lab observations and 52 vital observations with no
   changes (2026-12-15).
2. Tests: targeted phase 5/3/4 suites and frontend build/typecheck/lint; full
   backend suite run documented in the PR.
3. No mock data: panels are draft-only source-note configs with no targets,
   intervals or thresholds; observations come from real releases/vitals/manual
   entry/external entry.
4. Authorization: all new endpoints use server-side role checks; clinical access
   checks `assert_can_view_clinical`.
5. Unreleased/unverified/sensitive data: capture only released snapshots;
   sensitive observations filtered from other roles/admin/dashboard/AI input.
6. Accessibility: table view, text labels, keyboard focusable controls; chart is
   supplemented by the table rather than being the only representation.
7. PRD deviations: documented above (AI/print/attachment modal/new-panel form).
