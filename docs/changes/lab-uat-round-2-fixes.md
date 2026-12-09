# Lab fixes from UAT round 2

Branch: `fix/lab-uat-round-2`, from `fix/lab-uat-findings` (already merged into `main` as #3).
It fixes the findings in `docs/changes/uat-lab-report-2.md`:
- POT-1: unpriced tests could be ordered;
- the pregnancy-range check;
- the stale "Awaiting inputs" note.

## 1. POT-1: a test or panel without a price is not orderable

**Definition:** `orderable` = approved AND active AND linked to a priced service. A priced service is an active service with a price in force now.
- Catalog items now also carry `priced` and `needs_price`.
- None of the three is catalog content: they are never in an approved snapshot.

**Doctor search and the order endpoints:**
- `GET /lab/search` offers only orderable items.
- `POST /lab/orders` (items in the body) and `POST /lab/orders/<id>/items` reject an unpriced test with 409 `LAB_TEST_NO_PRICE` ("… has no price configured, so it cannot be ordered", hint "An administrator must link this test to a priced service"). The doctor never reaches signing with an unpriced item.

**Panels:**
- A panel is orderable only with its own price. `lab_panels.service_id` is new (migration `0015_lab_panel_price`).
- `PUT /lab/panels/<id>/billing` links it. It is admin only, like `PUT /lab/tests/<id>/billing`, and audited as `lab.panel_billing_link`.
- A panel is billed as **one invoice line** at the panel's price; its member items share that line. Members need to be approved and active, but not priced themselves.
- An unpriced panel is rejected with 409 `LAB_PANEL_NO_PRICE`.

**The signing check stays**, as a last-resort guard: for example, when the price is withdrawn after the draft was made.

**UI:**
- The lab manager and the admin see a **"Needs price"** badge, with the message "An administrator must link this test to a priced service" (or "panel"):
  - in the catalog list (with a new "Needs price" status filter);
  - on the test page;
  - on the panel page.
- The panel page has the same Billing card as the test page; only the admin can edit it.
- Who can set prices is unchanged: admin only.

**Tests:**
- `test_lab_orders.py`:
  - an unpriced approved test is hidden from search and rejected on create and on add, and the lab manager cannot link a price (403);
  - after the admin links one, it is offered, accepted and billed;
  - the signing guard;
  - a panel without its own price is rejected, and with one it is billed as one line.
- `test_lab_catalog.py`:
  - `orderable` and `needs_price` before and after pricing, and not in the snapshot;
  - doctor search with a priced test and panel.
- `labAccess.test.ts`: who sees the badge, and the message.
- `e2e/lab-catalog.spec.ts`: an approved test and panel are not found by the doctor until the admin prices them.

## 2. Pregnancy status on the lab order

**Who and when:**
- The ordering doctor sets `yes`, `no` or `unknown` at order time.
- The order form shows the question only for female patients aged 12 to 55. The band is one constant, `engine.PREGNANCY_AGE_BAND = (12, 55)`, inclusive, in completed years. The form asks the server through `GET /lab/order-context?visit_id=…`, so the band is not repeated in the UI.

**Deliberate choice:**
- The default is `unknown`.
- When the order contains a test with a pregnancy-specific range or a formula that reads `pregnant`, the doctor must choose a status before signing ("Unknown" counts as a choice). Otherwise signing returns 409 `LAB_PREGNANCY_STATUS_REQUIRED`.
- Doctor search marks such items `pregnancy_sensitive`. A panel is marked when one of its pinned members is.

**Others:**
- Males, other or unknown sex, and females outside the band are `not_applicable`.
- Sending a status for them returns 422.
- `pregnant` is false for males.

**Storage:**
- `lab_orders.pregnancy_status` and `lab_order_items.pregnancy_status` (migration `0016_lab_pregnancy_status`).
- The value is copied to every item at signing.
- The technician sees it on the worksheet ("pregnancy: yes") but cannot change it.

**A change after signing:**
- Only the ordering doctor can change it, through `POST /lab/orders/<id>/pregnancy-status` with `pregnancy_status` and a reason of at least 5 characters.
- It is audited as `lab.pregnancy_status_changed`, with the before and after values, the reason and the items changed.
- Released items keep the status their results used.
- An item awaiting verification blocks the change (409 `LAB_PREGNANCY_LOCKED`): the lab must return it first, so a verifier never signs off on results computed with a different status.

**Ranges and formulas:**

| Status | Ranges used | `pregnant` |
|---|---|---|
| `yes` | the "Pregnant" ranges | true |
| `no` | the non-pregnant ranges | false |
| `unknown` (female in the band, on a parameter with a pregnancy-specific range) | none: `awaiting_inputs` ("Awaiting inputs: pregnancy status") | — |
| `unknown` (formula reading `pregnant`) | — | awaiting inputs ("pregnancy status") |

**Unknown blocks submission:**
- 409 `LAB_RESULTS_AWAITING_INPUTS`, with `parameters: {"code": ["pregnancy status"]}`.
- There are two ways out, the same as for unknown sex:
  - the doctor records the status;
  - the technician marks the parameter not performed with a reason.
- The workspace explains why it cannot submit yet.

**Snapshot (LAB-14):** the release snapshot stores `patient.pregnancy_status` and the range's `condition`.

**Tests:**
- `test_lab_results.py`:
  - female 30 with `yes` (10 – 20, normal) and `no` (1 – 5, high);
  - `unknown`: awaiting inputs, 409, and both ways out;
  - the deliberate choice at signing, the order context and the search flag;
  - a test without pregnancy-specific ranges never asks and is not affected;
  - male 30, female 60 and female 11 are not applicable, and a status is refused;
  - the change after signing: reason, 403 for the technician, 404 for another doctor, locked while awaiting verification, audited;
  - the snapshot keeps `yes` and the pregnant range after a later change.
- `test_lab_engine.py`: the band, sensitivity detection, and the `pregnant` variable for yes, no, unknown and male.
- `labPregnancy.test.ts`: the order form's rule.

## 3. Stale "Awaiting inputs"

- Opening the worksheet while entry is open (`in_processing`) now recomputes calculated fields, ranges and flags from the current patient record and pregnancy status. A corrected sex or date of birth is picked up without a save.
- When something changed, it is committed and audited as `lab.results_recomputed`. Opening it again changes nothing and logs nothing.
- "Not performed" choices are left as they are.
- Submitted and released results are never recomputed here.

**Tests:** in `test_lab_results.py`:
- a corrected sex gives 77.7 on opening, and the audit entry is written once;
- a corrected date of birth gives 97.6;
- a not-performed result stays not performed;
- a submitted item is not recomputed.

## Migrations

`0015_lab_panel_price` and `0016_lab_pregnancy_status`:
- Both are idempotent. On a fresh database the columns already come from the models, because earlier migrations create the tables from them.
- Both are reversible, and no existing row changes.
- `test_lab_round2_migration.py` covers a fresh upgrade, a downgrade to 0014 and a second upgrade.

**Existing rows:**
- Existing orders and items have `pregnancy_status` NULL. Such an item counts as `unknown` for a female patient in the band, and as not applicable otherwise.
- So an item already in processing, for a female in the band, on a test with a pregnancy-specific range, now waits for the status. In dev, only the UAT test UAT-R2-PREG has such a range, and its order is already submitted.
- Released results are not touched.

## Authorization

New endpoints:

| Endpoint | Roles | Notes |
|---|---|---|
| `PUT /lab/panels/<id>/billing` | ADMIN | same set as the test billing link (`BILLING_LINK`) |
| `GET /lab/order-context` | DOCTOR | own visits only (404 otherwise) |
| `POST /lab/orders/<id>/pregnancy-status` | DOCTOR | ordering doctor only (403 for other roles; another doctor gets 404) |

Every other endpoint keeps its roles. Who can set prices is unchanged.

## Deviations from the PRD

- **LAB-6:** a panel is billed as one line at its own price instead of once per member test. Approved panels in dev and in the seed have no price yet, so they are not orderable until an administrator links a priced service. The same goes for the existing Potassium test (POT-1).
- **LAB-3:** condition-specific ranges now take effect, driven by the order's pregnancy status. Pregnancy is recorded per lab order, not on the patient record.
- **LAB-10:** opening the worksheet can update draft results (recompute), with an audit entry.

## Also changed

`test_unreleased_results_are_invisible_to_clinicians` searched the whole serialized order for the text "4.9". That also matched the fractional seconds of a timestamp (for example `10:12:14.943`), so the test failed intermittently. It now matches the number only. The behaviour under test is unchanged.

## Verification

- **Lab backend (SQLite):** the engine, results, orders and catalog tests, plus all lab migration tests, pass.
- **Lab backend (Postgres):** the engine, results, orders and catalog tests pass (169).
- **Full backend suite:** it ran to 100% with no failures or errors in the progress output, but the totals line was lost when the session ended. A rerun was stopped at about 70% (still with no failures) because the machine ran low on memory. Only lab code changed on this branch.
- **Migrations:**
  - SQLite round trip (test);
  - a fresh Postgres schema: upgrade, downgrade to 0014, upgrade;
  - the existing dev database upgraded from 0014 to 0016.
- **Frontend:** `tsc`, eslint and prettier are clean; vitest passes (61 tests).
- **Lab E2E:**
  - the catalog and orders specs pass;
  - the results spec passes when run on its own;
  - in the parallel run it failed once with a server 500: SQLite "database is locked" while the other two specs were writing to the same E2E database file.

  That is a limit of the shared SQLite file the E2E servers use, not something this branch changes. The failing request was recording a critical-value communication; no worksheet was open at the time.

## Out of scope (respected)

- Who can set prices (admin only).
- Existing released results.
