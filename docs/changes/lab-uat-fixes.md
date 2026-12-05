# Lab fixes from the UAT report

Branch: `fix/lab-uat-findings`, from `feature/lab-phase-3-results-verification`.
It fixes the findings in `docs/changes/uat-lab-report.md`. Merge phases 1 to 3
first; this PR's diff is then only these fixes.

## 1. B-6: unknown sex is never treated as male (major)

The formula context (`engine.context_variables`) gives `male` and `female` the
value null when the patient's sex is not male or female (UNKNOWN, OTHER or
missing). Before, both were false, so `0.7 if female else 0.9` silently used
the male branch.

- **Pregnancy:** it is not recorded on the patient, so `pregnant` is null at
  result entry unless the patient is male. In the editor preview and formula
  test cases, the condition is given explicitly, so it stays known.
- **Age:** a missing age is already null.
- **New status:** reading a null or absent variable returns `awaiting_inputs`,
  with the missing inputs named in text order: "patient sex", "patient age",
  "pregnancy status", or the parameter code. An applicability check that
  cannot be decided, such as `age >= 18` with no age, also waits.
- **Unchanged:**
  - "Not configured" (missing INR calibration), "not applicable" (under 18)
    and arithmetic failures stay `not_calculable`.
  - A formula that never reads sex is not affected.
- **Worksheet and stored row:** the value is null, and `calculation` holds
  `status`, `reason` ("Awaiting inputs: patient sex") and `missing`.
- **Submission:** blocked with 409 `LAB_RESULTS_AWAITING_INPUTS`, listing each
  parameter and what it waits for. The technician has two ways out:
  - correct the patient record (the value is then calculated on the next save);
  - mark the calculated result "Not performed" with a reason.

  "Calculate it instead" clears that again.
- **UI:** the workspace shows the reason in the cell, and a notice above
  "Submit for verification" explains why it cannot be submitted.
- **Tests:**
  - `test_lab_engine.py`: unknown sex in four forms, unknown age, missing
    inputs, pregnancy, a formula without sex, and known sex still giving
    77.7 (female, 30, 88.4 µmol/L) and 97.6 (male, 40).
  - `test_lab_results.py`: end to end with a CKD-EPI 2021 test. Known sex
    gives 77.7 and 97.6. Unknown sex gives `awaiting_inputs` on the worksheet
    and the stored row, submission gets 409, and both resolutions work.

## 2. K-2: an actor on every clearance audit entry

`recompute_invoice(invoice, actor=None, trigger=None)` passes the user and what
caused the recompute on to `refresh_clearance_for_invoice`. The trigger is
built with `payment_trigger(kind, id, reference)`, and each caller passes its
own:

| Caller | Actor | Trigger |
|---|---|---|
| Cash or card payment | cashier | `payment` + transaction id and reference |
| Reconciliation | staff member | `payment` + transaction id and reference |
| Void | staff member | `payment_reversal` |
| Refund | staff member | `refund` |
| Discount | staff member | `discount` |
| Invoice finalization | staff member | `invoice_finalized` |
| SHA claim settlement, SHA cover | staff member | `sha_claim_settlement`, `sha_claim` |
| M-Pesa callback | `SYSTEM` | `mpesa_callback` + receipt number |
| Signing (credit patient) | doctor | `order_signed` |
| STAT override | user | `override` |

- **The audit entries:** `lab.clearance` and the `lab.item_status` entries it
  causes record the actor and add `triggered_by` to `after`. Without a user,
  the entry gets `actor_role = "SYSTEM"`, so the actor is never empty.
- **Audit API:** shows these entries with the actor name "System".
- **Tests:** in `test_lab_orders.py`:
  - a cashier payment records the cashier and the payment;
  - an M-Pesa-style recompute is recorded as SYSTEM with the receipt;
  - no `lab.clearance` or `lab.item_status` entry has an empty actor.

## 3. UI-1: shillings, not cents

`formatMoneyMinor` printed minor units, so a KES 300 invoice showed as "30,000".
- The doctor's Lab orders panel and the lab test billing link card now use
  `formatKshMinor`, the same formatter as the Encounter bill.
- The panel shows the invoice status with `invoiceStatusLabel`.
- `formatMoneyMinor` is removed.
- I searched the other screens: cashier, reception and admin invoice views,
  checkout and the admin dashboard already convert from minor units. The lab
  portal shows no amounts.
- **Tests:** a `formatKshMinor` unit test (`format.test.ts`) and an E2E
  assertion in `lab-orders.spec.ts` ("Ksh 450", never "45,000").

## 4. Catalog editor validation (server-side)

- **Delta check:**
  - A mode of percent or absolute needs a value above 0 and a window in
    hours. Otherwise the save gets 422, naming the field.
  - `"none"` (or null) turns the check off.
  - A stored parameter that breaks this is reported as a validation error,
    which blocks submit and approve.
- **Overlapping ranges:**
  - "any" covers male and female, so it overlaps both for the same condition
    and age span.
  - Saving or editing such a range gets 409 `RANGE_OVERLAP`.
  - Stored overlaps are validation errors.
  - Gap warnings are unchanged.
  - The seed catalog has no such overlaps (checked).
- **Units:**
  - A parameter unit, a formula output unit and an alternative unit must be
    an active row of `lab_units` (exact match), or the save gets 422.
  - A stored unit outside the list is a validation error, so the draft
    Potassium with `mmo1/L` cannot be approved until it is fixed.
  - `POST /lab/units` (lab manager or admin, audited as `lab.unit.create`)
    adds a unit. It refuses:
    - characters outside Latin letters, digits, µ, ×, superscripts and unit
      symbols;
    - a digit 1 or 0 straight after a letter (`mmo1/L`), or a letter O next
      to a digit;
    - near duplicates after folding look-alikes and case (`mmoI/L`,
      `MMOL/L`), with 409 `LAB_UNIT_LOOKALIKE`.
  - The editor's unit field is a list. Lab settings has a Units card where
    the lab manager or admin adds units.
- **Migration `0014_lab_managed_units`** (data only, idempotent):
  - It adds the SI spellings and common units: µmol/L, ×10⁹/L, ×10¹²/L,
    mL/min/1.73m², mL/min, IU/L, ng/mL, ng/L, µg/L, nmol/L, mEq/L, mOsm/kg.
    The seed spec lists the same units.
  - The downgrade removes only units it added that nothing uses.
- **Tests:**
  - `test_lab_catalog.py`: overlap with "any", stored overlap, delta rules,
    stored delta, managed units, eight look-alike cases, who may add a unit,
    and 401.
  - `test_lab_units_migration.py`: round trip.
  - `labAccess.test.ts`: who may add a unit.

## 5. Seed data: a Laboratory department

`flask seed` adds a "Laboratory" department (code LAB) for billing services.
- It does this on an existing database too: before the "already present"
  stop, and only if no department has that code or name.
- Nothing existing is renamed or moved; LAB-CBC stays under General Medicine.
- **Tests:** in `test_demo_seed.py`, the department exists once after seeding
  and after re-seeding, and seeding adds it to an existing database.

## Authorization

Unchanged, apart from one new endpoint:

| Endpoint | Roles |
|---|---|
| `POST /lab/units` | LAB_MANAGER, ADMIN (`UNIT_MANAGE`) |

Admin-only pricing and the payment notification to doctors are unchanged, as
asked.

## Deviations from the PRD

- **AUD-1** ("who"): automatic changes record the role `SYSTEM` and the
  trigger, not a user.
- **LAB-2** (the lab manager edits units): the admin may also add units to the
  list. Units are reference data, as the task asks, and catalog content stays
  lab-manager only.
- **LAB-3:** the range engine still prefers the more specific of two matching
  ranges, but an "any" range can no longer overlap a male or female range, so
  this no longer arises for new edits.
- **LAB-4 and LAB-10:** a calculated result that waits for a patient value is
  not submittable. This is a stricter reading of "calculated fields".
- The unit list keeps both the ASCII spellings used by the seed (umol/L,
  10^9/L, mL/min/1.73m2) and the SI spellings. Existing parameters are not
  rewritten.

## Not committed

These stay uncommitted:
- the user's `backend/docs/PRD.md` deletion;
- `backend/docs/MediFlow-PRD.md`;
- the UAT report and evidence.
