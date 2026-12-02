# Laboratory phase 1: roles, catalog engine and seeded test library

Branch: `feat/lab-foundation-catalog`, from `feat/pharmacy-inventory-and-pricing`.

Why not `main`: this phase reuses code that exists only on unmerged branches:
- the pharmacist role pattern (role enum, routing, navigation, Staff access);
- the append-only trigger helper (`app/common/append_only.py`);
- the `system_settings` store and the notification service;
- the audit log immutability (AUD-4).

The branches stack as follows: `feat/notifications-and-channel-settings`, then
`fix/todays-schedule-and-no-show`, then `feat/pharmacy-inventory-and-pricing`,
then this branch.

## PRD

- The committed PRD copy (`backend/docs/PRD.md`) has **no Section 7.11
  Laboratory** and the old BIL-17. In the working tree, a new
  `backend/docs/MediFlow-PRD.md` replaces it. That file has Section 7.11
  Laboratory (LAB-1 to LAB-20) and the revised BIL-17 (a lab order invoice is
  finalized when the doctor signs the order).
- That change is the user's own work in progress. It is **not committed on
  this branch**: `PRD.md` deleted and `MediFlow-PRD.md` untracked. This work
  follows the requirements in `MediFlow-PRD.md`.
- `MediFlow-PRD.md` numbers Laboratory as 7.11, which the committed copy
  used for Pharmacy (PHM-1 to PHM-8). It has no PHM, ADM-6 or ADM-7
  requirements, and its Section 5 matrix has no pharmacist. Recorded for the
  user to reconcile. Nothing here depends on it.
- Section 13 of the PRD names Next.js. The frontend is actually **TanStack
  Start/Router** (file routes under `frontend/src/routes`, React Query). This
  work follows the actual code.

## Discovery

Evidence was gathered on 2026-12-02 against `2fbdb1f`.

- **Roles**:
  - `Role` enum (`backend/app/common/enums.py`): `PATIENT`, `DOCTOR`,
    `RECEPTIONIST`, `CASHIER`, `ADMIN`, `PHARMACIST`.
  - `users.role` is a non-native enum (`String(32)`, no CHECK), so new values
    need no migration.
  - `STAFF_ROLES` drives the staff inactivity timeout.
  - The server enforces roles on every route with `@auth_required(Role...)`
    (`app/common/decorators.py`).
  - The pharmacist was added with the same pieces this phase needs: the
    enum value, `STAFF_ROLES`, the `create_staff` whitelist
    (`app/auth/service.py`), a seeded user, and the frontend pieces listed
    next.
- **Frontend role wiring**:
  - the `Role` type (`frontend/src/types/api.ts`);
  - `homeForRole()` and `requireRole()` (`frontend/src/lib/roleGuard.ts`);
  - per-area layouts with `beforeLoad: requireRole([...])` and `RoleGate`
    (`frontend/src/routes/pharmacy/route.tsx`);
  - `roleNavigation` and `roleHome` (`frontend/src/lib/navigation.ts`);
  - notification deep links (`NotificationsInbox.targetFor`).
- **Staff access**: Admin → Doctors & Staff (`frontend/src/routes/admin/staff.tsx`).
  The roles a new account may take come from a list there (line 54), and the
  server creates the account in `create_staff()`. Activation and
  deactivation use the existing user status toggle (Settings → Staff access,
  `PATCH /admin/users/<id>`).
- **Settings**:
  - Admin Settings (`frontend/src/routes/admin/settings.tsx`) has the tabs
    Profile & security, Staff access, Notifications, Appointment rules, Drug
    prices and Integrations.
  - Key/value settings live in `system_settings`, read through a module
    with defaults in code (`app/scheduling/settings.py`,
    `app/pharmacy/service.py:get_settings`), and every change is audited with
    before and after values.
- **Audit**:
  - `record_audit(action, entity_type, entity_id, actor, before, after)`
    (`app/common/audit.py`) is shown on the admin Audit Log page.
  - `audit_logs` is append-only: ORM listeners plus database triggers that
    refuse UPDATE, DELETE and TRUNCATE (AUD-4, migration `0009`).
  - `make_append_only(table)` adds the same triggers to any table.
- **Seeding and migrations**:
  - Alembic through Flask-Migrate. `0001_initial` runs `create_all`, so later
    migrations are idempotent. The current head is `0010_pharmacy`.
  - Seeds are Flask CLI commands: `flask seed` (full demo, skips when the
    admin exists) and per-module idempotent seeds (`flask seed-pharmacy`,
    `app/pharmacy/seed.py`).
- **Tests**:
  - pytest on SQLite in memory by default; on Postgres when
    `MEDIFLOW_TEST_DATABASE_URL` points at a schema (`mediflow_pytest2`
    here).
  - Concurrency and trigger tests are skipped unless that variable names
    Postgres.
  - Playwright E2E runs against a backend on 5001 and a frontend on
    8081/8082, with a Postgres schema `mediflow_e2e`.
- **Existing lab, catalog or LOINC code**:
  - Only a lab "service" in the price list: the demo seed has a "Complete
    blood count" service that doctors can add to a bill.
  - Notification templates for "New lab result or scan" (attachment
    uploads).
  - No lab tests, parameters, ranges, LOINC tables, lab roles or `/lab` pages.
- **Components**:
  - `frontend/src/components/kit.tsx`: `Panel`, `PageHeader`, `Badge` (tones
    success, warning, danger, info, muted; a `statusTone` map lowercases the
    label), `Field`, `Modal`, `FilterSelect`, `DetailRow`, `EmptyState`, and
    the table class names.
  - `DataState.tsx`: `LoadingRows`, `ErrorBlock`, `EmptyBlock`.
  - `ui/button.tsx` and `ListPagination`.
  - Tabs on pages are styled links or buttons with the same pill classes.

## Roles and permissions (LAB-1)

| Role | Phase 1 rights |
| --- | --- |
| `LAB_MANAGER` | Edit the whole catalog, approve or discard drafts (single and department bulk), lab settings, INR calibrations, LOINC mapping. |
| `ADMIN` | Read the catalog and lab settings. Create and deactivate lab staff (Staff access). **Cannot edit catalog content** (decision; see below). |
| `SENIOR_LAB_TECHNOLOGIST`, `LAB_TECHNICIAN` | Read-only catalog (later phases: verify and release; collect and enter results). |
| `DOCTOR` | `GET /lab/search` only: orderable items with name, department, specimen, turnaround and sensitive flag; no ranges, formulas or rules. |
| Everyone else | 403 on every lab endpoint. |

- **One permission map**: `backend/app/lab/permissions.py` (`CATALOG_EDIT`,
  `CATALOG_APPROVE`, `CATALOG_VIEW`, `SETTINGS_EDIT`, `SETTINGS_VIEW`,
  `LOINC_VIEW`, `DOCTOR_SEARCH`). Every route uses it, and the frontend
  mirrors it in `frontend/src/lib/labAccess.ts`. Letting admins edit the
  catalog is a one-line change there.
- **Roles**: added to `Role`, `STAFF_ROLES` (inactivity timeout) and the
  `create_staff` whitelist, and to the Staff access role list.
- **Frontend**:
  - `homeForRole` sends lab roles to `/lab`.
  - `/lab` (layout `routes/lab/route.tsx`) allows lab roles and the admin,
    who keeps the admin navigation and sees everything read-only.
  - Lab navigation lists only built features: Overview, Test catalog,
    Approvals, Lab settings (hidden from technicians) and Notifications.
- **Demo accounts** (`flask seed`, fresh databases only):
  - `labmanager@mediflow.test` / `LabManager12345!`
  - `senior.lab@mediflow.test` / `SeniorLab12345!`
  - `labtech@mediflow.test` / `LabTech12345!`

## Schema (migration `0011_lab_catalog`)

| Table | Purpose |
| --- | --- |
| `lab_departments` | Hematology, Biochemistry, Parasitology and infectious, Urinalysis, Serology, Coagulation, Immunoassay and endocrinology. |
| `lab_specimen_types` | EDTA whole blood, serum, heparin plasma, fluoride plasma, citrate, capillary blood, urine, stool; with container notes. |
| `lab_units`, `lab_unit_conversions` | Display units with UCUM codes. Conversions are data: `to = from × factor + offset`, analyte-specific when the factor depends on molar mass. |
| `lab_tests` | Orderable test: code, short code, department, primary and alternate specimens, routine and STAT turnaround (minutes), LOINC code and `loinc_status`, `loinc_hint`, `service_id` (price link placeholder for the lab billing phase, unused), `is_active`, `is_sensitive` (LAB-17), description, patient preparation, workflow status, current approved version, seed bookkeeping. |
| `lab_panels`, `lab_panel_tests` | Orderable groups of tests, ordered. A test can be in many panels and still orderable alone. |
| `lab_parameters` | Reportable values: code (the formula variable), name, unit and UCUM, decimals, display order, result type (`numeric`, `coded`, `semi_quantitative`, `titre`, `text`, `calculated`), value set with normal or abnormal per value (ordered for semi-quantitative), plausibility limits, delta check (percent or absolute, window in hours), visibility (printed or hidden), LOINC. |
| `lab_reference_ranges` | Per parameter: sex (`any`, `male`, `female`), age band [low, high) as entered and normalized to days, optional condition (`pregnant`), low, high, critical low and high, normal text, valid-from, status (`draft`/`approved`), source note, approver and time. |
| `lab_interpretation_rules` | Ordered rules per test or panel: restricted condition, text, severity (`info`, `abnormal`, `critical`). |
| `lab_formulas`, `lab_formula_test_cases` | Calculated field per parameter: expression, inputs, applicability expression and message, required lab settings, output unit and decimals, version, status; test cases (inputs, expected or "not calculable", tolerance). |
| `lab_coag_calibrations` | Mean normal PT and ISI per analyzer and reagent lot (no defaults). |
| `lab_catalog_versions` | **Immutable approved snapshots**: full JSON of the test or panel (parameters, ranges, rules, formulas and test cases; panels record each member's version), version number, submitter, approver and time. Append-only: ORM listeners plus database triggers refuse UPDATE, DELETE and TRUNCATE. |
| `lab_loinc_terms` | The imported LOINC table, read-only for the app (number, component, property, time aspect, system, scale, method, long common name, short name, class, status, external copyright notice). |
| `system_settings` keys | `lab.require_separate_verifier` (default true), `lab.ldl_method` (`friedewald`), `lab.loinc_import` (version, import time, counts). |

- Soft delete only (`is_active`). Foreign keys are `ON DELETE RESTRICT`. No
  money is stored.
- Every create, update, approve, discard, deactivate and settings change
  writes an audit entry with before and after values (`lab.*` actions).
- **Rollback**: `flask db downgrade 0010_pharmacy` drops the lab tables and
  all catalog, version and LOINC rows.
- Tested on SQLite (`test_lab_migration.py`) and on the seeded Postgres E2E
  schema, followed by `flask seed-lab-catalog` twice.

### Versioning

- **Draft and approval**:
  - The editable tables are the working copy. Any edit marks the item
    `draft`.
  - **Submit** checks it and moves it to `pending_approval`. **Approve**
    re-checks it, marks its ranges and formulas approved and writes version
    *n + 1*. Approved versions never change.
  - **Discard** restores the working copy from the current approved version.
    It never deletes rows; anything added in the draft is deactivated.
- **Blocking errors**:
  - overlapping ranges for the same sex, age and condition;
  - a calculated field without a formula, without test cases, with a failing
    test case, or with inputs outside the test;
  - a panel with an unapproved or inactive member.
- **Warnings only**: age or sex gaps, "range required", and an unmapped
  LOINC code.
- **Functions for later phases** (`app/lab/service.py`):
  - `active_snapshot(item_type, id)` returns the current approved version;
  - `get_version(item_type, id, n)` returns a specific one;
  - `is_orderable(test)` is true for an active test with an approved
    version.
  Phase 2 stores the version id on orders and results (LAB-14).

## Engines (`backend/app/lab/engine.py`, pure)

- **Restricted expressions**:
  - `ast.parse` then a whitelist walk. Never `eval`, `exec` or `compile`.
  - **Allowed**: numbers, true/false, short text constants (for comparisons
    only), parameter, context and setting names (no leading underscore or
    dunders), `+ - * / **`, unary `- + not`, `and or`, comparisons, `x if c
    else y`, and the functions `min`, `max`, `abs`, `round`, `ln`, `log10`,
    `pow` and `sqrt` (positional arguments, argument counts checked).
  - **Rejected**: attributes, subscripts, imports, calls to anything else,
    keyword or unpacked arguments, lambdas, comprehensions, f-strings, walrus,
    `%`, `//`, bit operators, and arithmetic on text.
  - **Limits**: 1,000 characters, depth 25, 300 nodes, exponent magnitude
    200, results at most 10¹⁵, 50 ms per evaluation.
  - Checked when a formula or rule is saved and again when it runs.
- **Ages**:
  - `age_parts` gives completed days, months and years (calendar exact).
  - A band is compared in its own unit, so a band edge falls exactly on the
    birthday.
- **Range resolver**:
  - Only approved ranges count (drafts only in the editor's draft preview).
  - It filters on sex (or any), age band, condition and valid-from.
  - The most specific range wins (condition, then sex). It returns
    `no_range` or `ambiguous` explicitly and never falls back silently.
- **Classifier** boundaries:
  - `critical_low` when value ≤ critical low; `critical_high` when value ≥
    critical high.
  - Otherwise `low` when value < low and `high` when value > high.
  - Low and high themselves are `normal`.
  - No range or no limits gives `unclassified`.
  - Coded, semi-quantitative and titre values are `normal` or `abnormal`
    from the value set.
- **Units**: `convert()` uses explicit factors from data, tries the inverse,
  and raises when no conversion is configured. It never guesses.
- **Formulas** (`compute_formula`): returns "not calculable" with a reason
  for a missing input, an unmet applicability, missing lab settings (named),
  division by zero or an undefined function value.
- **Harness**: `run_test_cases`. A formula cannot be approved without at
  least one active test case, all of them passing.
- **Preview** (`POST /lab/tests/<id>/preview`): computed fields,
  per-parameter range status and flag, plausibility, and the interpretation
  rules that fire, for the draft or the approved definition.

### Seeded formulas (all drafts, each with test cases)

| Field | Expression | Constraint |
| --- | --- | --- |
| eGFR, CKD-EPI 2021 race-free | `142 × min(Scr/κ,1)^α × max(Scr/κ,1)^−1.200 × 0.9938^age × 1.012 [female]`, Scr = µmol/L ÷ 88.4, κ 0.7/0.9, α −0.241/−0.302 | Not reported under 18 years |
| LDL (Friedewald, the `ldl_method` setting) | `TC − HDL − TG/2.2` (mmol/L) | Not calculable when TG ≥ 4.5 mmol/L |
| INR | `(PT / mean normal PT) ^ ISI` | Needs an active calibration; otherwise "Not configured: mean_normal_pt, isi" |
| Indirect bilirubin, globulin, A/G ratio, non-HDL, HbA1c IFCC | `tbil − dbil`, `tp − alb`, `alb/(tp − alb)`, `tc − hdl`, `(% − 2.15) × 10.929` | A/G ratio not calculable when the globulin is 0 |

- **eGFR test vectors** were computed from the published equation and
  coefficients: Inker et al., N Engl J Med 2021;385:1737-49, and the NKF
  formula page. The hand-worked example is male, 50 years, Scr 1.0 mg/dL,
  giving 91.7.
- The NKF implementation document's own examples could not be extracted
  here: the PDF text is font-encoded and no PDF tools are installed. **A lab
  manager should confirm two or three values against the NKF online
  calculator before approving.** The checklist says so.

## LOINC

- **No LOINC content ships.** The seed carries `loinc_hint` lookups
  (component, system, property, scale, method, or a search string), never
  LOINC numbers. A test checks the seed file for this.
- **Import**:
  1. Download the official table from loinc.org (free account).
  2. Place `Loinc.csv` anywhere outside the repository; it must never be
     committed (for example `~/loinc/Loinc_2.80/LoincTable/Loinc.csv`).
  3. Run `flask lab-import-loinc /path/to/Loinc.csv [--version 2.80]`.
  - It is idempotent (upsert on the LOINC number). It reports the rows read,
    the table count, the version (from `--version`, else the highest
    `VersionLastChanged`) and the rows with an `EXTERNAL_COPYRIGHT_NOTICE`.
- **Mapping**: `flask lab-map-loinc [--report report.json]`.
  - Exactly one active match gives `mapped`, none gives `pending`, several
    give `ambiguous` with the candidates listed.
  - A hint without a method only matches the method-less (generic) term.
  - Deprecated and discouraged terms are excluded.
  - Manual picks are never changed.
  - If a mapping changes an approved item, the item returns to draft for
    re-approval.
- **Third-party copyright rows** are imported (read-only) but excluded from
  the picker and the mapper, and their count is logged in the import result
  and the LOINC status card.
  - This follows the spec's "exclude and log the count"; I didn't ask
    separately.
- **Picker**: on the test editor's LOINC tab, search the imported table and
  choose a code (status `manual`), or clear it back to pending.
- **Copyright notice**: the standard LOINC notice ("This material contains
  content from LOINC® … Regenstrief Institute, Inc. …") is shown:
  - in the footer of every `/lab` page (`components/lab/LoincNotice.tsx`);
  - on the LOINC card in Lab settings;
  - in `GET /lab/loinc/status`.
- **Without LOINC data** everything stays `pending` and the app works
  (tested).

## Seed library (`flask seed-lab-catalog`)

- **Contents**: `backend/app/lab/seed_data/catalog.json`.
  - 28 tests, 93 parameters, 5 panels (Antenatal profile, Fever workup,
    Diabetes review, Liver and renal panel, Coagulation screen).
  - Departments, specimen types, units and conversions.
- **Everything loads as a draft** with the banner "Seed default, requires
  lab validation." and a source note on each range.
- **Idempotent**: a seeded item is refreshed from the file only while it is
  an untouched draft. Anything a lab manager edited or approved is skipped
  and reported (tested). `flask seed` includes it.
- **Ranges**:
  - only widely published adult SI intervals, stratified by sex where
    standard;
  - left empty, showing "range required", where method-, analyzer- or
    population-dependent: ALT, AST, ALP, PT, APTT, fT3, fT4, MPV, the
    differential percentages and parasite density;
  - critical limits only for haemoglobin, platelets, glucose, sodium and
    potassium, as commonly cited values flagged for local policy.
- **Sensitive by default**: HIV, HBsAg, Anti-HCV, VDRL, the pregnancy test
  and the antenatal profile.
- **Review checklist**: `docs/changes/lab-seed-review.md`, generated from
  the same file.

## API (all under `/api/v1`, role sets from `app/lab/permissions.py`)

| Method and path | Roles | Purpose |
| --- | --- | --- |
| `GET /lab/reference-data` | view | Departments, specimen types, units, conversions, result types |
| `GET /lab/catalog` | view | Tests and panels; filters `q`, `kind`, `department_id`, `specimen_type_id`, `status` (draft, pending_approval, approved, inactive, range_required), `sensitive`, `loinc_status`, `has_approved_version`; paginated |
| `GET /lab/tests/<id>`, `GET /lab/panels/<id>` | view | Full working copy plus validation report |
| `GET /lab/{tests,panels}/<id>/versions` | view | History, approver, draft changes |
| `GET /lab/{tests,panels}/<id>/versions/<n>` | view | One snapshot |
| `GET /lab/{tests,panels}/<id>/diff?from=&to=` | view | Changes between versions (or a version and the draft) |
| `POST /lab/tests/<id>/preview` | view | Engine preview |
| `GET /lab/approvals` | view | Pending items with diffs and checks |
| `GET /lab/formulas/<id>/run-tests` | view | Run the test cases |
| `GET /lab/loinc/search`, `GET /lab/loinc/status` | view | Picker search; import status and notice |
| `GET /lab/settings`, `GET /lab/coag-calibrations` | lab manager, admin | Settings and calibrations |
| `GET /lab/search` | doctor, view | Orderable items only, no ranges or formulas |
| `POST /lab/tests`, `PATCH /lab/tests/<id>`, `POST /lab/tests/<id>/duplicate` | lab manager | Test drafts |
| `POST /lab/{tests,panels}/<id>/{activate,deactivate}` | lab manager | Soft delete |
| `POST /lab/tests/<id>/parameters`, `PATCH /lab/parameters/<id>`, `POST /lab/tests/<id>/parameters/order` | lab manager | Parameters and display order |
| `POST /lab/parameters/<id>/ranges`, `PATCH /lab/ranges/<id>` | lab manager | Ranges (409 `RANGE_OVERLAP`) |
| `PUT /lab/parameters/<id>/formula`, `POST /lab/formulas/<id>/test-cases` | lab manager | Formula (validated at save) and test cases |
| `POST /lab/rules`, `PATCH /lab/rules/<id>` | lab manager | Interpretation rules (validated at save) |
| `POST /lab/panels`, `PATCH /lab/panels/<id>` | lab manager | Panels and ordered members |
| `PUT /lab/{tests,panels,parameters}/<id>/loinc` | lab manager | Manual LOINC pick or clear |
| `POST /lab/{tests,panels}/<id>/submit` | lab manager | Submit (409 `CATALOG_INVALID` with errors) |
| `POST /lab/{tests,panels}/<id>/approve`, `.../discard` | lab manager | Approve (new version) or discard |
| `POST /lab/approvals/bulk` | lab manager | Department bulk approval of the listed codes |
| `PATCH /lab/settings` | lab manager | `require_separate_verifier`, `ldl_method` |
| `POST /lab/coag-calibrations`, `POST /lab/coag-calibrations/<id>/{activate,deactivate}` | lab manager | INR calibrations |

The CLI commands are `flask seed-lab-catalog [--file]`,
`flask lab-import-loinc <path> [--version]` and
`flask lab-map-loinc [--report]`.

## Decisions

| Decision | Choice | Why |
| --- | --- | --- |
| Admin and catalog content | Read-only (one mapping to change) | As specified; separation between system administration and clinical content |
| Approval | Lab manager only; drafts submitted first; bulk only per department after an explicit list and a confirmation checkbox; each approval audited | LAB-3 |
| Approved versions | Immutable JSON snapshots, append-only at the application and database level | LAB-14: past reports never change |
| Orderable | Active and has an approved version | As specified |
| Age bands | [low, high), compared calendar-exact in their unit; normalized days kept for overlap and gap checks | Birthday edges must be exact (18 years means the 18th birthday) |
| Range overlaps | Blocked at save (409) and at approval; gaps are warnings only | As specified |
| Engine limits | Length 1,000, depth 25, nodes 300, exponent 200, magnitude 10¹⁵, 50 ms | Enough for eGFR (`0.9938^age`), too small for abuse |
| INR | No default ISI or mean normal PT; newest active calibration used | As specified |
| LDL method | Setting `ldl_method`, `friedewald` only for now; formulas carry a method and a version | Another method can be added and versioned later |
| LOINC | Hints only; copyright rows excluded and counted | No invented codes; licence |
| Seed | Drafts only; refresh untouched drafts only | Clinical safety |

## Assumptions and known gaps

- The PRD file swap (`PRD.md` to `MediFlow-PRD.md`) is yours and is left
  uncommitted on this branch.
- **eGFR vectors**: see the formulas section.
- **Drag to reorder**: parameters reorder by drag-and-drop or the arrow
  buttons. The drag uses native HTML5 drag and drop, which keyboard users
  cannot operate, so the arrows remain for them.
- **Panel interpretation rules**: they exist in the schema and API (rules
  can belong to a panel), but the panel page has no rule editor yet.
- **Coded results**: no reference-range UI (normal or abnormal comes from
  the value set).
- **No doctor-facing lab page**: doctors only get the search endpoint;
  ordering is Phase 2.
- **Single unit per parameter**: unit conversion is an engine function and
  reference data; unit-aware entry comes with result entry (LAB-11).
- **Delta checks and plausibility**: stored and shown, enforced in Phase 2.
- **Full backend and Playwright suites not re-run** (they take over an hour
  here). The lab tests, the suites near the changes, and the new E2E spec
  were run; see Verification.

## What Phase 2 needs from this phase

- Order lines store `LabCatalogVersion.id` (or the item and version number)
  and read definitions through `get_version()`. Results store the resolved
  range and the formula version from that snapshot (LAB-14).
- `is_orderable()` gates ordering; `doctor_search()` is the ordering picker.
- `resolve_range`, `classify`, `compute_formula`, `plausible`, `convert` and
  `preview` are the result-entry engines (LAB-10, LAB-11).
- The `lab.require_separate_verifier` setting is read at verification; a
  same-user verify writes an audit entry (LAB-1).
- `LabTest.is_sensitive` restricts delivery (LAB-17).
- `LabTest.service_id` is the price link for the lab billing phase
  (BIL-17 revised).

## Other bugs noticed (not fixed)

- The working tree carries your uncommitted PRD swap; whichever branch you
  commit it on, note that its Section 7.11 now means Laboratory while the
  pharmacy notes and code refer to PHM-1 to PHM-8 under 7.11.

## Verification

| Check | Result |
| --- | --- |
| Engine tests (`test_lab_engine.py`, 60) | Pass. They cover:<br>• unsafe expressions (imports, attributes, subscripts, builtins, lambdas, f-strings, walrus, string tricks), length, depth, size, exponent, magnitude and time limits;<br>• classifier boundaries at every limit;<br>• age-band edges in days, months and years; sex, pregnancy and no-range;<br>• unit conversions both ways;<br>• eGFR vectors and the under-18 rule;<br>• Friedewald inside and outside the triglyceride limit;<br>• INR with and without calibration;<br>• derived values and the harness. |
| Catalog tests (`test_lab_catalog.py`, 15) on SQLite **and Postgres** | Pass. They cover:<br>• the authorization matrix (31 endpoints × 8 roles);<br>• the draft, approve, snapshot and discard flow, with immutability at the application and database level;<br>• overlaps and gaps; formulas needing passing cases;<br>• preview flags and interpretation; audit before and after;<br>• settings validation; panels; doctor search;<br>• seed idempotence and never overwriting edits or approvals; bulk approval;<br>• INR calibration;<br>• LOINC import and mapping with a synthetic fixture (mapped, ambiguous, pending, copyright exclusion, manual pick); working without LOINC;<br>• no LOINC numbers in the seed. |
| Migration | SQLite round trip (`test_lab_migration.py`); upgrade on the seeded Postgres E2E schema. |
| Related suites | Auth, demo seed (now loads the lab library), audit/RBAC: pass. |
| Frontend | Type-check, lint (the 9 old warnings), vitest (52) and build pass. |
| E2E (`lab-catalog.spec.ts`, Postgres backend) | Passes. A lab manager creates a test with parameters, a range and a calculated field; preview shows H and the computed value; submit and approve; an approved panel containing it; editing makes a new draft while version 1 stays unchanged. The admin is read-only, a doctor finds it, and a technician can neither edit nor open lab settings. |
