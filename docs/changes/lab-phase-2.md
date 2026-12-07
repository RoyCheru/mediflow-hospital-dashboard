# Laboratory phase 2: orders, order invoice and clearance, specimens, worklist

Branch: `feature/lab-phase-2-orders-specimens`, from `feat/lab-foundation-catalog`.

Why not `main`: Phase 1 (lab roles, the versioned catalog, the engine) exists
only on `feat/lab-foundation-catalog`, which is not merged yet. That branch in
turn stacks on the pharmacy, no-show and notifications branches (see
`lab-foundation-notes.md`). Merge those first; this PR's diff is then only
phase 2.

Out of scope (later phases): result entry, verification, release, PDF reports,
amendments, critical-value communication, QC and analyzer interfaces.

## Schema (migration `0012_lab_orders`)

- `lab_orders`: visit, patient, ordering doctor, `priority` (routine | stat),
  `status`, `clinical_notes`, `signed_at`, `clearance` (not_cleared | cleared
  | exempt | override) with reason and time, override actor and
  justification, cancel reason, actor and time. Check constraints on every
  enumerated column; a non-draft order must have `signed_at`.
- `lab_order_items`: one row per test, pinned to the approved
  `lab_catalog_versions` row (`catalog_version_id`, `version_number`); for
  panels also `panel_id` and `panel_version_id`. Code, name, specimen type,
  container and sensitivity are copied from the pinned snapshot, so later
  catalog edits never change an order. One test once per order. Status, every
  step timestamp, cancel reason, the specimen and the invoice line.
- `lab_specimens`: `accession_id` (unique, assigned at collection), order,
  specimen type, container, status, collector and time, receiver and time,
  processing actor and time, rejection code, reason, actor and time,
  `recollection_of`. A database check refuses a collected, received or
  processed specimen without an accession ID.
- `invoices.lab_order_id`: the order's own invoice, with a partial unique
  index (at most one non-voided invoice per lab order).
- `patient_profiles.is_credit_patient` (default false).

Idempotent and reversible, like `0010` and `0011`. Additive only: no existing
row changes. Verified on a fresh SQLite file (round-trip test), a fresh
PostgreSQL schema (all 12 migrations, then 0012 down and up again) and the dev
database with existing data (23 invoices and 16 patients unchanged).

## State machines (server-enforced, every step timestamped and audited)

Items: `ordered → cleared_for_lab → sample_collected → sample_received →
in_processing`, plus `cancelled` from `ordered` or `cleared_for_lab`. A
rejected specimen sends its items back to `cleared_for_lab` (awaiting
recollection). `results_entered`, `verified` and `amended` are valid values
but nothing reaches them yet. Any other move is a 409 `INVALID_LAB_TRANSITION`.
The order's status is its least advanced live item.

Specimens: `awaiting_collection → collected → received → in_processing`;
`rejected` from collected, received or in processing; `cancelled` when all
its items are cancelled before collection.

## Orders (LAB-6)

- A doctor creates a draft for **their own** visit (any other visit is a 404),
  adds or removes tests and panels, then signs. Panels expand into their
  member tests at the member versions the panel's approval pinned; removing a
  panel member removes the whole panel from the draft.
- Only approved, active tests and panels can be added, and every item is
  checked again at signing.
- A signed order is immutable (409 on any change).
- Specimens are created at signing, one per specimen type (for example serum
  and urine).

## Order invoice and clearance (LAB-6, LAB-7, BIL-17)

- Signing creates the order's own invoice in the same transaction: the
  existing `Invoice` model, `lab_order_id` set, `visit_id` and
  `appointment_id` empty, so the one-active-invoice-per-visit rule and the
  consultation invoice are untouched. It is finalized at once through the
  existing `finalize_invoice` (official number, frozen prices, `ISSUED`).
- Price: each test links to a priced `Service`
  (`lab_tests.service_id`, the phase 1 placeholder). The price is the
  service's effective-dated price at signing and is frozen on the line. A
  test without a current price cannot be signed (409 `LAB_TEST_NO_PRICE`).
  Admins set the link on the test page ("Billing" card) or through
  `PUT /lab/tests/<id>/billing`. Panels are billed as their member tests.
- Clearance (`refresh_clearance`), which only ever moves up:
  - **cleared**: the invoice is `PAID`. This runs inside `recompute_invoice`,
    so it shares the payment's transaction (desk payments and the M-Pesa
    callback alike). A test proves a failure there rolls the payment back. A
    partial payment does not clear.
  - **exempt**: credit patient (an admin sets it on the patient record; the
    patient cannot set it), or a verified SHA member (latest eligibility
    check active) with claims on this invoice that cover it. Claims count when
    approved or paid, and also when submitted or under review in simulated SHA
    mode. Runs on claim creation and on every claim transition (including the
    SHA callback).
  - **override**: the doctor (own orders), a technician, a senior technologist
    or an admin, with a written justification of at least 10 characters.
    Audit-logged; the admin, the cashier and the ordering doctor are notified.
    The invoice stays open and on the cashier's unpaid list; once paid, the
    order becomes `cleared`.
- An uncleared order is locked: its specimens cannot be collected (409
  `LAB_NOT_CLEARED`), and the worklist shows the reason (invoice number and
  balance).
- Payments still require finalized invoices. M-Pesa late callbacks are
  handled as before; the regression suites for billing, M-Pesa and SHA were
  rerun.
- Billing views: invoices carry `lab_order_id` and `invoice_kind`; the
  invoice list and checkout label them "Lab order".

## Cancellation

- Reason required (at least 5 characters), audit-logged, only for items not
  yet collected. Allowed for the doctor (own orders), senior technologist,
  lab manager and admin.
- Cancelling the whole order with nothing paid voids its invoice. Money
  already taken goes back through the existing refund workflow. Cancelling
  one item does not change the finalized invoice (BIL-17: corrections only
  through void or refund).

## Specimens (LAB-8, LAB-9)

- Accession ID `LAB-YYYYMMDD-NNNN` (hospital day, Africa/Nairobi). The
  sequence restarts daily (one `number_sequences` row per day, locked with
  `SELECT … FOR UPDATE`), and the unique column is a second guard. Twelve
  concurrent reservations on PostgreSQL produced twelve distinct IDs.
- Collection: technician or senior technologist only, cleared orders only. It
  records the collector and the time, and assigns the ID before the status
  changes.
- Rejection: a coded reason (hemolyzed, clotted, insufficient, wrong
  container, unlabelled, other with text). It creates a linked recollection
  specimen (`awaiting_collection`, `recollection_of`), moves the items back,
  notifies the ordering doctor and writes two audit entries.
- Label (`GET /lab/specimens/<id>/label`): accession ID, patient name, patient
  number, date of birth, sex, specimen type, container and collection time.
  The barcode value is the accession ID. The UI shows a printable label with
  the value. It does not draw bars: a label printer encodes the value, so the
  screen never shows an unscannable barcode.

## Laboratory Portal (LAB-18)

`/lab/worklist` for technicians, senior technologists, the lab manager and
the admin:
- **KPI bar**, acting as filters: STAT, awaiting collection, in processing.
  Pending verification and critical alerts show 0 and are disabled until
  phase 3.
- **Incoming Orders**: signed orders with a specimen awaiting collection, STAT
  first, then oldest. Locked orders show the reason. Actions: collect, view,
  override, cancel; reject from the order view.
- **Sample Processing**: collected, received and in-processing specimens, with
  time since order and time since collection. Actions: received, in
  processing, reject, label.
- **Verification Queue** and **Completed and Reports**: visible but disabled
  ("next phase").

Doctors use the consultation page instead: the "Lab orders" section shows
their orders for the visit, with live status per item (no results), and the
"Order lab tests" dialog (search by name, code or LOINC; panels; STAT; notes).

## Authorization (server-side; `app/lab/permissions.py`)

| Action | Doctor | Lab tech | Senior | Lab manager | Cashier | Reception | Admin |
|---|---|---|---|---|---|---|---|
| Create, edit, sign | own visits | – | – | – | – | – | – |
| Cancel | own, before collection | – | yes | yes | – | – | yes |
| View orders | own | all | all | all | invoice only | invoice only | all |
| STAT override | own | yes | yes | – | – | – | yes |
| Collect, receive, process | – | yes | yes | – | – | – | – |
| Reject | – | yes | yes | – | – | – | – |

Additions: the admin links tests to priced services and sets credit status.
Another doctor's orders and visits answer 404, never 403, so their existence
is not revealed.

## Sensitive tests

A test or panel flagged sensitive keeps its name and code visible only to lab
roles and the ordering doctor. Everyone else (including the admin) sees
"Restricted test". Its invoice line reads "Laboratory test (restricted)" with
no service code. Lab notifications are in-app only and never include test
names, for any test. Payment receipts carry only the invoice number and
amount.

## Notifications (central service)

| Event | Recipients |
|---|---|
| `lab.stat_order` | lab roles |
| `lab.order_cleared` | lab roles |
| `lab.stat_override` | ordering doctor, admins, cashiers |
| `lab.sample_rejected` | ordering doctor |

All are in-app only, with templates and rules in
`app/notifications/catalog.py`. A cleared-by-payment alert is sent from the
`payment_received` emitter, after the payment commits.

## Fix found along the way: unseeded notification rules were dropped

`notify()` falls back to the built-in rule when an event has no rule row
(any database seeded before the rule was added, which is every existing
install for the new lab events). The unsaved fallback rule had
`enabled = None`, because column defaults do not apply before saving, so every such
notification was silently dropped. With no template row, the body was just
the rule name. Both now fall back to the defaults in `catalog.py`. A
regression test deletes the lab rules and templates and checks a STAT alert
still arrives with its full text. The E2E found this; the unit tests had not,
because their database seeds every rule.

## Tests

- `backend/tests/test_lab_orders.py` (19 tests, also run on PostgreSQL):
  - the invoice is created and finalized at signing, and its prices are frozen;
  - immutability, version pinning and panel expansion;
  - only approved tests can be ordered, and unpriced tests cannot be signed;
  - clearance: partial and full payment, payment atomicity, credit patients, SHA, and the override with and without justification;
  - the state machine, with invalid transitions refused;
  - accession IDs: sequence, daily reset, uniqueness and concurrency;
  - rejection and recollection;
  - cancellation;
  - sensitive tests;
  - the full authorization matrix;
  - worklist ordering and filters.
- `backend/tests/test_lab_orders_migration.py`: 0012 round trip.
- `backend/tests/test_appointment_no_show_migration.py`,
  `test_pharmacy_migration.py`: their "run it again" step upgraded a minimal
  hand-made database to head, which later migrations cannot alter (the 0009
  test already failed on the base branch). Pinned to the revision under test.
- `frontend/e2e/lab-orders.spec.ts`:
  - the doctor orders STAT in the UI;
  - the order is locked in the worklist and unlocked by payment;
  - the technician collects (label), receives, processes and rejects;
  - the recollection appears and the doctor is notified, without the test name.

## Deviations and decisions

- Branch base: as above (`feat/lab-foundation-catalog`, not `main`).
- PRD: `backend/docs/MediFlow-PRD.md` is still the user's uncommitted rename
  of `PRD.md` and is left uncommitted. Its LAB-6..9, LAB-18 and BIL-17 rows
  match this behaviour; the items below refine details the PRD leaves open.
- Clearance never moves down automatically (for example after a refund). A
  collected sample is not un-collected by a billing event.
- SHA "verified" means the patient's latest eligibility check is active and
  the invoice's claims cover it. In simulated mode a submitted claim counts,
  because simulated claims stay submitted.
- Panels have no price of their own; they bill as their member tests.
- Cancelling one item of a signed order does not alter the finalized invoice;
  cancelling the whole unpaid order voids it.
- Lab test pricing is billing metadata, outside the versioned catalog snapshot,
  so changing a price link needs no catalog re-approval.
- The admin is not a lab role for sensitive tests: admins see "Restricted
  test" in order views.
- Label: barcode value only, no drawn symbology (see above).
