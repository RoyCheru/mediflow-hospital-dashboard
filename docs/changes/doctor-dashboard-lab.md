# Doctor dashboard: lab invoices on the encounter bill, and live lab results

Branch: `fix/doctor-dashboard-lab`, stacked on `fix/lab-uat-round-2`.
Merge that first; until then this PR's diff also shows its commits.

## 1. Lab tests are not encounter-bill services

**Definition:** a *lab service* is a service linked to a lab catalog test or panel (`lab_tests.service_id` or `lab_panels.service_id`). It is billed on the lab order's own invoice (LAB-6, BIL-17).

**Server:**
- `POST /invoices/<id>/lines` on an encounter bill (an invoice without a lab order) refuses a lab service. It returns 409 `LAB_SERVICE_NOT_ON_ENCOUNTER` with the message "Order lab tests from the Lab orders section".
- `GET /services?exclude_lab=true` leaves lab services out. The encounter bill's picker uses it.
- Without the parameter, the list is unchanged (admin price management, booking).
- Who may edit encounter-bill lines is unchanged: the encounter's doctor (cashiers get 403, as before).

**Encounter bill (consultation page):**
- The picker no longer offers lab tests or panels. Its placeholder now reads "Imaging, procedure, supplies…", and a note points to the Lab orders section.
- The total is labelled **"Encounter bill total"**.
- A read-only **"Lab invoices"** section lists each lab order invoice of the visit: invoice number, status and amount in shillings. It is not part of the encounter total.
- Each entry links to its lab order on the same page, which also shows the invoice. Doctors cannot open invoices (`GET /invoices/<id>` is for billing roles and the patient), and that is unchanged.
- The section reads the same query and cache as the Lab orders panel.

**Cashier and reception views:** not changed.

**Existing encounter bills with lab-test lines (dev database, read-only check, 2026-12-09):**
- **1 bill, 1 line**: a draft encounter bill with a `UAT-Potassium` line of KSh 999.00, left from UAT.
- Not edited or deleted. Being a draft, it is not yet billed; the doctor can remove the line, or it will be finalized as it is when that visit is completed.
- In all, 4 services are linked to lab tests or panels in dev, and 33 encounter invoices were checked.

## 2. Dashboard "Lab results" widget: released results, live

**What it read before:** the "New results" panel listed in-app notifications of type `attachment.uploaded`, that is, files uploaded to a visit. It never showed results from the lab module.

**Now:**
- **Source:** `GET /lab/results/recent` (doctor only). It returns released results of the doctor's own orders, from the same release snapshots as the consultation page. One row per order, newest release first, at most 8:
  - patient;
  - tests;
  - flag summary, critical first (`critical`, `abnormal`, `normal` counts);
  - released time;
  - `unacknowledged_critical`.
- Unreleased values never appear: the feed holds verified (released) items only. The widget had no pending-order rows before, so none were added.
- **Each row** opens the consultation page at that lab order (`/doctor/consultations/<visit>#lab-order-<order>`).
- **Sensitive tests** are named only for the ordering doctor, as on the consultation page. The feed contains only the doctor's own orders.
- **Live:** the app has no push channel; the top bar polls in-app notifications every 25 s while the window has focus. The widget:
  - polls every 30 s while the window has focus;
  - refetches as soon as that poll brings a `lab.results_released` or `lab.critical_result` notification (it reads the top bar's cached list; no extra request, no new realtime stack, and TopBarActions is unchanged).
- **Uploads:** the old upload-based list stays as its own panel, now called **"External reports and scans"**. On the consultation page the upload panel is now **"External reports and scans"**, with the button **"Upload external report"**, the type "Outside lab report", and a note that our own lab's results are under Lab orders.

## Tests

`backend/tests/test_doctor_lab_dashboard.py`:
- The add-service endpoint refuses a lab test and a lab panel (409 and the message) and keeps the total. A non-lab service is still added.
- `?exclude_lab=true` leaves lab services out, and the full list keeps them.
- A signed lab order leaves the encounter bill (lines and total) unchanged, and its invoice is listed with the visit's lab orders.
- The feed is empty while results are entered and while they await verification, and shows the result once released.
- Another doctor sees nothing, and every other role gets 403.
- Newest first; the critical count comes first; the sensitive test is named for its ordering doctor; the unacknowledged-critical marker is set, then clears after acknowledgment.

Frontend:
- `lib/labResultsFeed.test.ts`: the flag summary text (critical first), and picking the notification that triggers a refetch.
- `e2e/lab-results.spec.ts` (extended):
  - the encounter bill lists the lab invoice and its total equals the encounter invoice's total;
  - the doctor's dashboard is opened in its own tab before release and shows nothing for the patient;
  - after release it shows the row (test, "1 critical", "Critical, unacknowledged", link to the consultation) **without a reload**;
  - the marker clears after acknowledgment.
- `e2e/patient-journey.spec.ts`: the doctor now adds "Chest X-ray" to the encounter bill instead of the demo seed's "Complete blood count" service. That service is not linked to the lab catalog, so it is still offered, but billing a lab test on the encounter is exactly what this change steers away from.

**Results (2026-12-09):**
- **Backend:** about 195 tests passed (2 skipped): billing amounts, billing phase D, encounter billing, invoice lifecycle, lab orders and the new file. The lab results and lab catalog suites pass too.
- **Frontend:** `tsc`, eslint and prettier are clean; vitest passes (63 tests).
- **E2E (run one at a time):** `lab-results.spec.ts` and `patient-journey.spec.ts` pass. Together they cover the consultation page, the lab orders panel and cashier billing (payment and reconciliation).
- **Not run:** the full backend suite. This machine ran short of memory with the dev servers up. The change touches the billing add-line path, the services list and the lab module, and those suites were run.

## Migrations

None.

## Authorization

| Endpoint | Roles | Notes |
|---|---|---|
| `GET /lab/results/recent` | DOCTOR | new; own orders only, released only (`P.RESULT_FEED`) |
| `GET /services?exclude_lab=true` | any signed-in user | same roles as `GET /services`; the parameter only filters |

The add-line endpoint keeps its roles; it now refuses lab services on encounter bills.

## Deviations from the PRD

- **NTF-6, LAB-13:** "live" means within about 30 s (polling, or the next notification poll) rather than an instant push. The app has no push channel, and none was added.
- **Lab invoice link:** it opens the lab order on the consultation page, not the invoice, because doctors have no invoice view (unchanged authorization).

## Notes for the team

- **Dev data:** in the dev database, the draft panel "Diabetes review" (`DM-REVIEW`) was linked to the **Pediatric consultation** service on 2026-12-09, through the new panel Billing card. Under this change that makes Pediatric consultation a lab service: it is hidden from the encounter picker and refused as an extra encounter line. The consultation line created at check-in is not affected. Link the panel to a lab service, or clear its link, in the panel's Billing card.
- **Demo seed:** the demo seed's "Complete blood count" service (`LAB-CBC`) is not linked to the lab catalog's CBC test, so doctors can still add it to an encounter bill. Linking it to the CBC test removes it from the encounter picker automatically.
