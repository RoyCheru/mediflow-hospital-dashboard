# Billing state consistency (BIL-18)

Branch `fix/billing-state-consistency`, based on
`fix/invoice-finalization-payment-guard` (BIL-16/17, not yet in `main`): this fix
builds on that branch's payment guard and its "Unbilled visits" panel, which do
not exist on `main`.

## Investigation

All database reads below ran inside `BEGIN TRANSACTION READ ONLY` against the dev
database (revision `0006_invoice_number_checks`) and were rolled back. API payloads
were produced by the same service serializers the endpoints call, also read-only.

### 1. What "Unbilled visits" does today

| | |
|---|---|
| Tab | `frontend/src/routes/receptionist/billing.tsx:32`, tab id `ready`, label "Unbilled visits" |
| Component | `frontend/src/components/billing/ReadyToBillPanel.tsx`, panel title "Visits without a finalized bill" |
| Endpoint | `GET /api/v1/billing/ready-to-bill` (`backend/app/billing/routes.py:260`), roles reception, cashier, admin |
| Query | `ready_to_bill_query()` (`backend/app/billing/service.py:251`) |
| Origin | Endpoint added in `a6d3580` (2026-11-18, "feat(api): add a ready-to-bill work-list of completed, uninvoiced visits"); the current wording added in `45e5075` (2026-11-27, "feat(web): drafts read-only; no finalize actions; admin force-complete"). Both authored as RoyCheru by Claude Code sessions. |

The exact condition:

```python
finalized = select Invoice.visit_id
            where Invoice.visit_id IS NOT NULL
              and Invoice.status NOT IN (VOIDED, DRAFT)
Visit where completed_at IS NOT NULL and Visit.id NOT IN finalized
```

It matches invoices to the visit **by `visit_id` only**.

The row message (`ReadyToBillPanel.tsx:80-82`) is chosen by one field,
`draft_invoice_id` (a DRAFT invoice found by `visit_id` *or* `appointment_id`):

- present → "Bill still a draft: an admin force-completes the visit to issue it"
- absent → "Bill cancelled: an admin force-completes the visit to reissue it"

So "cancelled" is not read from any void record or `VOIDED` status. It is
inferred from "listed, and no draft found". Any listed visit whose bill is not a
draft gets the "cancelled" sentence, whatever its real status.

The section's original purpose (before BIL-17) was a work-list: the desk created
or finalized bills for completed visits. Since BIL-17, completing a visit
finalizes its bill, so the only legitimate members are completed visits that
truly lack an active invoice. That purpose is still real (a voided bill on a
seen patient must be replaced), so the section is kept and narrowed, not removed
(see the Decisions section).

### 2. Amina's case

Patient **Amina Hassan**, `MF-2026-000001`, `7a5b3de5-…`.

| Record | Value |
|---|---|
| Appointment `dd0bd685-…` | WALK_IN, status COMPLETED, arrived and checked in 2026-11-27 13:36:13, completed 16:32:49 |
| Visit `d886835f-…` | appointment `dd0bd685`, started 16:31:16, completed 16:32:49 |
| Invoice `6dc4170a-…` | **INV-2026-000018**, status **ISSUED**, `appointment_id = dd0bd685`, **`visit_id = NULL`**, total 320,000 (line "Chest X-ray" 350,000 less an approved 30,000 discount), paid 0, balance 320,000, created 13:36:13, finalized 13:37:53, `void_reason` NULL, not replaced |
| Void requests | none |
| Transactions / payment intents / claims | none |
| Other invoices | INV-2026-000001 (PAID, 2026-11-05, no visit or appointment link; an unrelated seeded invoice) |

Audit timeline (Africa/Nairobi, 2026-11-27):

| Time | Actor | Action |
|---|---|---|
| 13:36:13 | ADMIN | `appointment.walk_in`, `invoice.draft_create` |
| 13:37:53 | CASHIER | `invoice.finalize`: number INV-2026-000018 (desk finalization, the pre-BIL-17 flow, before the visit existed) |
| 16:08:22 | RECEPTIONIST | `invoice.discount_request` 30,000 "Todays offer" |
| 16:16:17 | ADMIN | `invoice.discount_decision` approved |
| 16:16:48, 16:17:51, 16:19:17 | RECEPTIONIST | `invoice.payment_rejected` ×3: "The patient has not been seen: no completed visit for this appointment" (correct at the time: there was no visit yet) |
| 16:31:16 | DOCTOR | `appointment.status_change`, `visit.create` |
| 16:32:49 | DOCTOR | `visit.update`, `appointment.status_change`, `visit.complete` |

API responses now (read-only, same serializers):

- `GET /billing/ready-to-bill` → one item: visit `d886835f`, appointment `dd0bd685`, **`draft_invoice_id: null`**, patient "Amina Hassan" → reception renders "Bill cancelled: …".
- `GET /invoices/6dc4170a…` → `status: "ISSUED"`, `visit_id: null`, `appointment_id: dd0bd685`, `balance_minor: 320000` → cashier list renders "Ready for payment".
- Payment guard `payable_problem(INV-2026-000018)` → `None`: the invoice **is payable**.

### 3. Explaining the contradiction

The answer is **(b) with an (e) root cause**. (a), (c) and (d) are ruled out by the evidence.

- (a) Two invoices: **false.** The visit's appointment has exactly one invoice; nothing is voided or replaced.
- (b) Different conditions: **true.** Reception decides "billed" by `Invoice.visit_id = visit.id`. The cashier list and the payment guard decide by the invoice's own status, and the guard resolves the visit through `visit_id` *or* `appointment_id` (`encounter_of`). For an invoice linked by appointment only, reception says unbilled and the cashier says payable.
- (c) Stale data: **false.** The reception response is freshly computed and still lists the visit.
- (d) Half-applied void: **false.** There are no void requests on the invoice, and the status is ISSUED.
- (e) Root cause: **true.** The invoice never received the visit's id, for two reasons.
  - `create_visit` (`clinical_records/service.py:172-177`) links only a DRAFT invoice of the appointment to the new visit. Amina's was already finalized.
  - `finalize_encounter_invoice` (`billing/service.py:664`) returns early for a non-draft invoice, before the `visit_id` backfill at line 695.

  Then the panel's wording turned "not matched by `visit_id`" into "cancelled".

A second, smaller inconsistency was found on the same invoice earlier that afternoon. Before the visit existed, `InvoiceCheckout` showed "Ready for payment" and the payment buttons for any ISSUED invoice. The server refused the payment three times ("patient has not been seen"). The screen and the guard used different conditions.

### 4. Every consumer of billing state

| Consumer | Decides | Condition today | Agrees with the guard? |
|---|---|---|---|
| `lifecycle.payable_problem` / `ensure_payable` (cash, card, bank, STK, allocations, SHA claim/settlement/resubmission, reconciliation) | payable | status ∈ {ISSUED, PARTIALLY_PAID}; visit by `visit_id` or `appointment_id` must be completed; appointment without visit → no | reference |
| `service.ready_to_bill_query` (reception "Unbilled visits") | unbilled | completed visit with no non-draft, non-voided invoice **by `visit_id` only** | **no**: misses appointment-linked invoices |
| `ReadyToBillPanel.tsx` | "draft" / "cancelled" wording | `draft_invoice_id` present or not | **no**: says "cancelled" without any void |
| `service.find_invoice_for_visit` (doctor bill, force-complete, completion) | the visit's invoice | non-voided, `visit_id` or `appointment_id`, newest | yes |
| `GET /invoices` + `InvoiceListPanel.tsx` (reception and cashier lists) | "Ready for payment" | `invoiceStatusHint(status)`: ISSUED → "Ready for payment" | **no**: ignores visit completion |
| `InvoiceCheckout.tsx` (payment buttons) | payable | `!closed && !isDraft` (closed = VOIDED, REFUNDED, PAID) | **no**: ISSUED before completion shows buttons |
| `admin/billing.tsx` | payable | `isPayableStatus(status)` (ISSUED, PARTIALLY_PAID) | **no**: ignores visit completion |
| `patient/invoices.tsx` | payable (M-Pesa) | `balance_minor > 0 && isPayableStatus(status)` | **no**: same |
| `ForceCompleteVisit.tsx` | draft / finalized | `status === "DRAFT"` | partly |
| `EncounterBillPanel.tsx` (doctor) | draft | `status === "DRAFT"` | yes for its purpose |
| `cashier/refunds.tsx` | refundable | not VOIDED and not DRAFT | separate rule (refunds), unchanged |
| `admin/service.invoice_totals` (dashboard) | outstanding | status ∈ {ISSUED, PARTIALLY_PAID} | **no**: counts unseen-patient invoices as outstanding |
| `claims/service` draft lookups (`:133`, `:244`, `:274`) | the appointment's draft | `appointment_id` and DRAFT | yes |

### 5. Existing data (dev database)

| Check | Count | Rows |
|---|---|---|
| Visits (all completed) | 6 | |
| Completed visits with no active invoice (matching by `visit_id` or appointment) | **0** | |
| …with no invoice at all / only voided invoices | 0 / 0 | |
| Visits with more than one active invoice | **0** | |
| Appointments with more than one active invoice | 0 | |
| Active invoices whose appointment has a visit but `visit_id` is NULL | **1** | INV-2026-000018 (Amina, ISSUED) |
| Finalized invoices with a pending or approved void request | **1** | INV-2026-000007: PAID, void request PENDING (a pending void does not change status; it can never be approved while money is collected, because `decide_void` re-checks under a lock) |
| Completed visits still holding a draft | 0 | |
| Visits listed by today's "Unbilled visits" query | 1 | Amina's, wrongly |

Nothing was changed. INV-2026-000018 keeps `visit_id = NULL`. The fix resolves the visit by appointment as well, so the row needs no rewrite.

### Reproduction tests

`backend/tests/test_billing_state.py` are marked `xfail(strict=True)` in Step 1, so they prove the failure while the pushed branch stays green (Lovable syncs this branch). Step 2 removes the markers.

- `test_finalized_invoice_linked_by_appointment_is_not_unbilled`: Amina's sequence (desk finalization, then visit, then completion). It fails today at "visit not in Unbilled visits": the visit is listed while the cashier sees ISSUED.
- `test_every_billing_view_reports_the_same_state`, `test_voided_bill_needs_reissue_then_admin_reissues`, `test_only_admin_reissues[...]`, `test_a_second_active_invoice_for_a_visit_is_rejected`: the target behavior.
- `test_seeded_visits_with_an_active_invoice_are_not_unbilled`: the demo seed now includes an Amina-style legacy encounter (`demo_seed.py`, "Legacy encounter"). It is listed today.

## Fix

### Root cause, fixed

1. **Linking.** `create_visit` now links the appointment's active invoice to the new visit **whatever its status** (it linked drafts only). `finalize_encounter_invoice` writes `visit_id` onto an already-finalized bill before returning (it returned first). New encounters can no longer end up linked by appointment only.
2. **One rule.** `backend/app/billing/state.py` is the single billing-state service. It matches invoices to a visit by `visit_id` **or** the visit's appointment, so existing rows like INV-2026-000018 resolve correctly **without being rewritten**.
3. **Wording.** The "Bill cancelled: an admin force-completes the visit to reissue it" sentence and its draft twin are gone. Every message is generated from the server's `billing_state` and `reason_code`.

### The single billing state (rule 1 and 2)

`visit_billing_state(visit)` and `invoice_billing_state(invoice)` return `billing_state`, `reason_code`, `active_invoice_id`, `payable` and `void_pending`.

| billing_state | Stored status, visit | reason_code | Payable |
|---|---|---|---|
| `awaiting_completion` | visit open, DRAFT, or no invoice yet | `DRAFT_OPEN`, `NO_INVOICE_YET` | no |
| | visit open, ISSUED (legacy desk finalization) | `FINALIZED_BEFORE_COMPLETION` | no |
| | appointment with no visit, finalized | `NOT_SEEN` | no |
| | visit completed, DRAFT never finalized (legacy, 0 rows) | `DRAFT_AFTER_COMPLETION` | no |
| `ready_for_payment` | ISSUED, visit completed, balance > 0 | `FINALIZED` | yes |
| `partially_paid` | PARTIALLY_PAID, visit completed | `BALANCE_DUE` | yes |
| `paid` | PAID, or ISSUED with nothing left | `PAID`, `NOTHING_DUE` | no |
| `no_charge` | ISSUED at zero total | `ZERO_TOTAL` | no |
| `refunded` (added; the spec's list had no state for it) | REFUNDED | `REFUNDED` | no |
| `needs_reissue` | visit completed, no active invoice | `INVOICE_VOIDED` (bill voided), `NO_INVOICE` (none created: a failure) | no |
| `voided` (invoice-level only) | this invoice VOIDED | `VOIDED`, or `REPLACED` when reissued (`active_invoice_id` = the replacement) | no |

There is no "cancelled" invoice status in this codebase: cancellation is VOIDED.

Consumers:
- The payment guard (`lifecycle.payable_problem`) now returns `invoice_billing_state(invoice).message`. Every payment path uses it: cash, card, bank, STK, allocations, SHA claim, settlement and resubmission, and reconciliation.
- `find_invoice_for_visit` delegates to `state.active_invoice_of_visit`.
- Reception's Unbilled visits uses `state.needs_reissue_visits_query`.
- `GET /invoices?payable=true` and the dashboard outstanding totals use `state.payable_invoice_clause`. This SQL form of the rule is tested to agree with the Python rule on every seeded invoice.

API additions:
- Every invoice payload (lists, detail, patient view): `billing_state`, `reason_code`, `active_invoice_id`, `payable`, `void_pending`, `void_reason`, `replaces_invoice_id`, `replaced_by_invoice_id`.
- Unbilled-visit rows: the same fields plus `voided_invoice` (number, total, void reason, voided at).
- Admin visit rows: the same state fields.
- New `GET /visits/:id/billing-state`, for doctor-owners and billing roles.

### One active invoice per visit (rule 3)

Migration `0007_one_active_invoice` adds:
- `invoices.replaces_invoice_id`: a foreign key to `invoices`, unique, so a voided invoice is replaced at most once.
- Partial unique indexes `uq_invoices_active_visit` (`visit_id`) and `uq_invoices_active_appointment` (`appointment_id`), both `WHERE status <> 'VOIDED'`.

The migration is reversible. It refuses to run when any visit or appointment already has two active invoices: it names the rows, points to `flask invoice-violations` / `GET /admin/reports/invoice-violations` (which gains a `multiple_active_invoices` rule), and changes nothing. The dev database has 0 such rows.

Like the earlier migrations, it is idempotent, because `0001_initial` builds a fresh database from the current models. Verified on seeded Postgres: `0001 → 0007`, `0007 → 0006 → 0007`, and a second active invoice rejected by `uq_invoices_active_visit`.

**Downgrade caveat:** downgrading drops the `replaces_invoice_id` column, so reissue links recorded since the upgrade are lost (the invoices themselves are kept). The round trip on seeded Postgres showed exactly this: the seeded link was gone after re-upgrading. Do not downgrade a database that has reissues you need to keep.

Known gap: an invoice linked by `visit_id` only and another by `appointment_id` only, for the same encounter, would satisfy both indexes. Only legacy data could produce that, and the service checks both links before creating an invoice (reissue, and completion via `find_invoice_for_visit`).

### Reissue invoice (rule 5)

`POST /admin/visits/:id/reissue-invoice` with `{reason}` (at least 10 characters):
- Admin only (403 for everyone else).
- Requires a completed visit (409 `VISIT_NOT_COMPLETED`, "force-complete it instead").
- Requires no active invoice (409 `ACTIVE_INVOICE_EXISTS`).
- The visit and appointment rows are locked; a race that slips through hits the unique index and returns 409.

In one transaction it creates an invoice for the same visit and appointment with `replaces_invoice_id` set to the voided one, then finalizes it through the normal `finalize_invoice`. The new invoice gets the next official number and the `invoice.finalize` audit.

**Line choice (recorded):** the reissue copies the voided invoice's **services, descriptions and quantities**, and finalization **snapshots today's prices** for lines that reference a service. A line without a service keeps its amount. A visit that never had a bill gets the consultation line at today's price. **Discounts are not carried over**; they need a fresh request and approval. Finalization stays a single code path. If the void was for wrong services, the admin cannot edit lines during reissue; that would need a new feature (noted below).

Audit:
- `invoice.reissue` on the new invoice: replaced id and number, void reason, reason, visit, total and the line choice.
- `invoice.replaced` on the voided invoice.

Force-complete now refuses a completed visit with 409 `VISIT_ALREADY_COMPLETED`. When the bill was voided, the message says "Use Reissue invoice". The single legacy exception is a completed visit whose draft was never finalized (`DRAFT_AFTER_COMPLETION`, 0 rows in dev), which force-complete still finalizes.

### Unbilled visits (rule 4): kept, narrowed

The section is kept because it has a real purpose: completed, seen patients with no active bill. It now lists only `needs_reissue` visits, titled "Completed visits without an active invoice".
- Reception and cashier see it read-only: "Invoice was voided. Waiting for an admin to reissue it." with the void reason, or "No invoice was created for this visit. Waiting for an admin to issue one."
- Admin sees the same list as **Needs attention** on the admin Billing page, plus in the admin visit view, with the **Reissue invoice** action.
- Visits awaiting completion no longer appear there; they show in the invoice list as "Awaiting visit completion".

### Frontend

The screens render the server's `billing_state`, `reason_code` and `payable`, and derive nothing:
- Removed: `isPayableStatus`, `invoiceStatusHint` (which mapped ISSUED straight to "Ready for payment"), and the status checks in `InvoiceCheckout`, admin Billing, patient invoices and `ForceCompleteVisit`.
- New `lib/billingState.ts` holds the wording per audience (desk, admin, patient).
- The "Awaiting payment" filter is now `payable=true` (value `PAYABLE`), so a finalized invoice of a patient not yet seen is no longer listed as awaiting payment.
- The stored-status label for VOIDED is now "Voided" (was "Cancelled").

Staleness, found and fixed: completing a visit from the consulting room refreshed only `["clinical"]` queries. New `lib/billingQueries.ts` (`invalidateBillingViews`) refreshes the admin, clinical, doctor and patient query roots; all billing, dashboard, claims and visit lists live under them. It runs after:
- payments (desk and admin), and void, refund and discount decisions;
- reissue, completion (consulting room and doctor bill panel) and force-complete;
- reconciliation and refunds.

### Not changed (noted for later)

- INV-2026-000018 (Amina): left as is (`visit_id` NULL). It is correctly `ready_for_payment` now, and the Unbilled list no longer shows it.
- INV-2026-000007: PAID, with a void request still PENDING. The billing state reports `void_pending: true` and staff see "A void request is waiting for an admin decision". The request can never be approved while money is collected, so an admin should reject it.
- Reissue with edited lines (if the void was for wrong services) is a separate feature.
- Invoice lists compute the state per row (a few queries per invoice; lists are paginated at 10 to 50 rows).

## Verification

| Check | Result |
|---|---|
| Step 1 reproductions (`test_billing_state.py`, 9 tests) | Verified failing on commit `0d6bd22` in an isolated worktree (strict xfail); now passing, markers removed |
| Consistency: every seeded visit gives the same `billing_state` and `active_invoice_id` from reception, cashier and admin (visit and invoice endpoints); Unbilled visits holds exactly the `needs_reissue` ones; seed covers awaiting_completion, ready_for_payment, partially_paid, paid and needs_reissue | pass |
| SQL payable filter equals the Python rule on every seeded invoice, and `GET /invoices?payable=true` returns exactly those | pass |
| Amina scenario: voided → Unbilled visits (reception) and not payable (cashier: 409); admin reissues → off the list, ready for payment, `replaces_invoice_id` linked, `invoice.reissue` and `invoice.replaced` audited | pass (API and Playwright) |
| Authorization: reissue and force-complete as reception, cashier, doctor, patient → 403 | pass |
| Reissue validation: open visit 409 `VISIT_NOT_COMPLETED`; active invoice 409 `ACTIVE_INVOICE_EXISTS`; short reason 400; second reissue 409 | pass |
| Force-complete on a completed visit → 409 `VISIT_ALREADY_COMPLETED` ("Use Reissue invoice") | pass |
| Constraint: second active invoice for a visit rejected (SQLite and Postgres); 4 concurrent reissues on Postgres → 1 created, 3 × 409 | pass |
| Migration 0007: SQLite round trip and refusal over duplicates; Postgres fresh `0001 → 0007`, seeded `0007 → 0006 → 0007` | pass |
| Backend suite, SQLite | all pass. Two older tests were updated because they asserted the behavior this fix removes: a leftover draft on the Unbilled list, and reissue via force-complete |
| Billing tests on Postgres (53, incl. concurrency) | pass |
| Playwright on Postgres, 39 tests incl. new `billing-state.spec.ts` | 39/39. Three older specs were updated: new wording (2), and the patient journey's cash check now polls instead of reading the `Ksh 0` placeholder before the summary loads (a pre-existing race) |
| Frontend type-check, lint (9 old warnings), vitest (40), build | pass |

### To run this branch locally

The dev database is still at `0006`. Before starting the backend on this branch, run `flask db upgrade`: the dev data has no duplicate active invoices, so 0007 applies.
