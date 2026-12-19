# Step 4 — Sensitive results (C3 critical sensitive test)

Branch: `test/critical-e2e`. Database: throwaway `mediflow_critical_e2e`;
sandbox console adapter active (`MESSAGING_MODE=console`, `EMAIL_PROVIDER=console`,
all channels `provider=console`); no real messages were sent. Evidence is in
`docs/changes/e2e-critical/evidence/step-04/`. All records are synthetic and
phones/emails are masked in this report.

## Method

- Created C3 Sensitive's sensitive critical work through the app API: walk-in
  appointment `80985aca-…`, visit `8af4d626-…`, order `3FCBACFB`
  (`3fcbacfb-cfe4-4cc6-8d7b-e22172acff60`, test `E2ESENS`, item
  `9d9c4a3e-…`), paid KES 600, specimen collected/received/processed, result
  `k=1.9` (`critical_low`), lab communication recorded, senior release. Two
  more C3 sensitive critical orders were created for alert-chain scenarios:
  `5C650083` (`k=2.0`) and `ECC107AC` (`k=2.2`).
- Delegation window `2026-12-19T10:00:00Z`–`13:00:00Z`:
  - N without `include_sensitive_results` (`f3a475b7-…`) at 10:05Z; locked
    checks, alert-chain checks, sharing-bypass probes.
  - S with `include_sensitive_results=true` (`c2c880fe-…`) after revoking N;
    unlocked views/actions/audit/share checks.
  - N2 without flag (`da815a62-…` created after revoking S) to verify immediate
    flag-off effect; revoked after checks.
- File-controlled clock wrapper (same harness as Step 3) drove API/UI at exact
  instants; escalation jobs used `run_critical_escalations(now=…)`. Escalation
  settings were temporarily changed for alert-chain cases and restored to the
  default chain (`restore_default_chain` 200, `is_default=true`).
- A fresh sandbox/console check is in `start-sandbox-verification.txt`; masked
  console captures for Step 4 are in `sandbox-capture.log`.

## Checks

| Check | Result | Evidence |
| --- | --- | --- |
| Sandbox/console active and C3 sensitive critical result created via app flow | PASS | `start-sandbox-verification.txt`: health OK, frontend 200, config `console`/`console`, channel providers `console`; `setup-c3-order.json`: C3 visit/order `3FCBACFB`, test `E2ESENS`, KES 600 paid, `k=1.9` entered (`flags.critical=true`), communication required, later released. |
| Default delegation without filter: Dr B sees sensitive result as locked; raw API contains no value/test name | PASS | `phase1-locked.json`, `dr-b-locked-order-raw.json`: `GET /lab/orders/3FCBACFB` as Dr B → 200 with item `name="Restricted test"`, `is_sensitive=true`, `results=[]`, `critical_alert=null`, `test_id/code=null`; raw JSON contains **none** of `1.9`, `E2E SENSITIVE`, `Potassium`. Reports metadata returns 200 (`has_sensitive=true`, no values); report PDF → 403 “This report contains restricted tests”; worksheet → 403; admin order also masked/PDF 403. |
| Default delegation: sensitive order excluded from unreviewed list, exports, PDFs and dashboard widgets | **PARTIAL/FAIL** (DEF-001) | `phase1-locked.json`: awaiting-review excludes C3 sensitive orders (only non-sensitive `A631A682` listed); exports by Dr B (`/lab/catalog/export`, `/reports/exports`, `/admin/audit-exports`) all 403; PDFs 403. **However** `GET /lab/results/recent` returns all C3 orders as `tests:["Restricted test"]`, and `locked-dr-b-dashboard.json` + `locked-dr-b-dashboard.png` show the dashboard **Lab results** widget rendering C3 Sensitive cards (`Restricted test`, `No flagged values`, `Covering for Amina Ordering`). The sensitive orders are not excluded from that widget/recent feed. |
| Critical alert without sensitive flag: delegate excluded / value-free alert / chain escalation | PASS for default & ineligible-delegate chain; **FAIL for targeted user-rule acknowledgment** (DEF-002) | Default chain `ordering_doctor`: `phase1-locked.json` + `db-step4-state.txt`: C3 `3FCBACFB` alert `9baf599a-…` notified only Dr A (`ordering_doctor`); Dr B alerts list contains only non-sensitive `A631A682`; after `run_critical_escalations(now=released+31m)` (`phase1-alert-cases.json`, `s1_job_1036={'escalated':1}`) alert `9baf599a-…` advanced to level 2 `role:admin` (E2E Admin notified) with no sensitive value/test name; Dr B never notified. Targeted chain `user:DrB` for order `5C650083`: Dr B received value-free in-app notification `"Critical lab result awaiting your acknowledgment for C3 Sensitive (order 5C650083). You are covering for Amina Ordering."`, alert list showed `test_name="Restricted test"`/no value, order remained locked (`s2 locked raw leaks false`), **but** Dr B `POST /lab/critical-alerts/88233cce-…/acknowledge` → **200**, marked `acknowledged_on_behalf=true` of Dr A with action taken and audit `delegation_id=null`. Chain `covering_doctor` for order `ECC107AC`: sensitive-aware resolution skipped level 1 (`outcome=skipped`, error `No active covering doctor`), immediately notified level 2 admin (`0fe9e4e7-…`, escalation history in `db-step4-state.txt`), Dr B got no alert/notification — chain still escalates when delegate is ineligible. |
| Sensitive delegation with flag on: Dr B sees and acts on result; every view audited; UI warning text checked | PASS | `phase2a-flag-on.json`, `dr-b-unlocked-order-raw.json`, `phase2-flag-on-audits.json`: Dr B `GET /lab/orders/3FCBACFB` → raw JSON contains `E2E SENSITIVE TEST – NOT CLINICAL`, `Potassium`, `1.9`; PDF downloads 200 (7809 bytes) with test name/value (`dr-b-sensitive-report-with-flag.pdf`, `dr-b-sensitive-report-by-id.pdf`); `phase2-flag-on-audits.json` shows every view created `lab.sensitive_result_view`: order detail 1, order list 4, recent 4, awaiting-review 3, critical alerts 2, order reports metadata 1, report metadata 1, order PDF 2 (report + order), report-id PDF 1; all rows carry actor Dr B, `on_behalf_of=Dr A`, `delegation_id=S` (e.g. `e50d7b27-…`). Review, acknowledge (action_taken), share, unshare all 200; audit rows `lab.result_reviewed`, `lab.critical_acknowledged_on_behalf`, `lab.report_shared` (sensitive_items `[item]`), `lab.report_unshared` carry Dr B/Dr A/delegation S. Note: separate `lab.report_download` metadata audit still has `after:null` (Step 3 DEF-004 persists), but sensitive-view audit exists for both PDF endpoints. UI warning text (`ui-locked-and-warning.json`, `delegation-sensitive-flag-checked.png`): label **“Include sensitive results — Off by default. Restricted tests remain hidden from the delegate unless you explicitly include them; every delegated sensitive view is audit-logged.”** remains static when checked (no extra confirmation dialog); after creating S, history shows **Sensitive Included** badge. During S, Dr B dashboard (`unlocked-dr-b-dashboard.png`) shows full sensitive test name and 3 Critical To Acknowledge; awaiting-review shows C3 sensitive rows with full test names. Step 3 DEF-003 UI dead-end for opening the consultation/order detail UI still applies; actions were verified via API and widgets. |
| Flag off mid-delegation (or revoke/recreate): immediate effect | PASS (edit not supported; revoke+recreate immediate) | `phase3-flag-off.json`: `PATCH/PUT /lab/delegations/{S}` and `PATCH /doctor/delegations/{S}` → 404 (no update endpoint; UI has no edit control). Revoke S with reason → 200 `revoked`; **same Dr B token** immediately `GET /lab/orders/3FCBACFB` → 404, PDF → 404, alerts 0, covering 0. Recreated N2 without flag → 201 active false-sensitive; same token GET order → 200 locked (`Restricted test`, `results=[]`, no `critical_alert`; raw no `1.9`/test name), PDF → 403, awaiting-review excludes C3, alerts exclude sensitive, and `lab.sensitive_result_view` count delta = 0. Cleanup revoked N2; same token afterward → 404. |
| Dr C locked out; lab roles and admin existing rules unchanged | PASS | `phase1-locked.json`, `phase2-flag-on-audits.json`, `final-checks.json`: Dr C GET C3 order → 404, report PDF → 404, alerts → 200 empty; patient record/timeline/trends → 403. Lab tech/senior/lab manager GET order → 200 with test name and `1.9`, worksheet → 200, report PDF → 200; `/lab/worklist/completed` → 200 and lists full sensitive test names; admin worklist shows `Restricted test`, admin order masked/PDF 403. |
| Sensitive report sharing: admins/delegates without flag blocked from sharing; runtime bypasses; delegates with flag allowed and audited | **PARTIAL/FAIL** (DEF-003, DEF-004) | `phase1-locked.json`: admin `POST /share` sensitive → 403 (“Admins cannot share a report containing a restricted test…”); Dr B no-flag `POST /share` → 403 (“delegation does not include sensitive results”); admin PDF 403. `phase1-sharing-bypass.json`: **admin unshare active sensitive share → 200**, **Dr B no-flag unshare active sensitive share → 200**, **Dr B no-flag resend sensitive notice → 200**, **admin resend sensitive notice → 200**, **Dr B no-flag review sensitive order `5C650083` → 200** (`reviewed_by=Brian Delegate`, `reviewed_on_behalf_of_id=Dr A`). With S flag on (`phase2-flag-on-audits.json`): share without `sensitive_item_ids` → 422 `LAB_SENSITIVE_CONFIRM_REQUIRED`; with `sensitive_item_ids=[item]` + `critical_contact_confirmed` → 200 `on_behalf=true`, `shared_by=Brian Delegate`; audit `lab.report_shared` has `on_behalf_of=Dr A`, `delegation_id=S`, `sensitive_items=[item]`; sensitive view audit also created; unshare with flag → 200 audited. **Additionally**, patient-notification records show share notices for C3 (and C2) delivered to unrelated active patient C1 (DEF-004). |
| Other paths for sensitive result: trends, print view, patient record page, search, notification content, audit log viewer | **LEAKS FOUND** (DEF-001, DEF-004, DEF-005); other paths clean | `phase1-locked.json`, `phase2-flag-on-audits.json`, `ui-leaks.json`, `patient-notification-leak.json`, `db-step4-state.txt`: **trends** — Dr A (ordering) sees sensitive Potassium `1.9` (allowed), Dr B and Dr C get 403 both with/without flag. **Print view** — Dr B `/lab/worklist/completed` 403, PDF 403 no flag / 200 with flag & audited; `/lab` UI role-gated to lab area; lab roles worklist/PDF 200 (unchanged). **Patient record page** — Dr B `/patients/C3` and `/timeline` → 403 both with/without flag and UI modal shows permission error (`dr-b-patient-record-denied.png`); admin `/patients/C3` 200 demographics only, `/timeline` 200 visit summary only; no result value/test name. **Search** — Dr B `/patients?q=MF-2026-000003` and `?q=C3` empty; `/lab/search?q=E2E` returns catalog test metadata (`E2ESENS`/name/`is_sensitive:true`, no patient/result value); `/lab/search?q=1.9` empty. **Notification content** — DB scan of all C3 notifications for values/test name/Potassium = **0**; S2 value-free alert body has no value/test name; but C1 patient receives C3 share notices and C3 payment receipts (DEF-004). **Audit log viewer** — admin `GET /admin/audit-events?entity_id={C3 item}` returns `lab.results_released` `after` with `catalog.test_name="E2E SENSITIVE TEST – NOT CLINICAL"`, `parameter.name="Potassium"`, `display_value="1.9"` and `lab.results_submitted` `value_numeric=1.9`; admin UI audit modal shows same raw AFTER JSON (`admin-audit-sensitive-leak.png`, `leaksValue=true`, `leaksTestName=true`, `leaksPotassium=true`) — DEF-005. Admin audit CSV export contains metadata columns only (no after/value fields; exact value/test-name matches 0). **Dashboard widget** — sensitive C3 orders appear as `Restricted test` cards under recent/dashboard Lab results (DEF-001). |
| Audit entries for Dr B delegated actions carry both identities | PASS for flag-on delegated actions (with note) | `phase2-flag-on-audits.json`: `lab.sensitive_result_view` rows all have actor Dr B + `on_behalf_of=Dr A` + delegation S; review/ack/share/unshare audits include Dr A + delegation S. `lab.critical_acknowledged_on_behalf` for the no-flag S2 targeted alert has actor Dr B, `on_behalf_of=Dr A`, but **`delegation_id: null`** (part of DEF-002). `lab.report_notice_resent` for sensitive resend has `after` only `report_id` (no on-behalf/delegation context; part of DEF-003); `lab.report_download` `after:null` persists from Step 3 DEF-004. |

## Defects

### DEF-001 — Sensitive orders remain visible in Dr B's recent-results API and dashboard Lab results widget without sensitive scope

- Severity: **major** (explicit exclusion requirement missed; patient/order metadata exposed without value/test name)
- Steps to reproduce:
  1. Create an active Dr A→Dr B delegation with `include_sensitive_results=false` and a released C3 `E2ESENS` order.
  2. As Dr B call `GET /lab/results/recent` and open `/doctor` dashboard.
- Expected (Step 4 item 1): sensitive result is excluded from Dr B's unreviewed list, exports, PDFs **and dashboard widgets**.
- Actual: awaiting-review correctly omits C3 sensitive orders and PDFs are 403, but `GET /lab/results/recent` returns the C3 orders with `tests:["Restricted test"]`, `flags:{}`, `covering_for:"Amina Ordering"`, and the dashboard **Lab results** widget renders a card for each (`C3 Sensitive · Restricted test · No flagged values · Covering for Amina Ordering`, `locked-dr-b-dashboard.json` / `locked-dr-b-dashboard.png`). No value or real test name is shown, but the sensitive order/patient/order-reference metadata is present and the widget is not excluding it.
- Suggested fix: filter sensitive-only orders out of `recent_released()`/dashboard Lab results for doctors whose access is via a delegation without sensitive scope (or return an explicit excluded placeholder; requirement says excluded). Keep awaiting-review exclusion and add tests for `recent_released`/dashboard widget with a sensitive-only order.

### DEF-002 — Delegate without sensitive scope can acknowledge a sensitive alert targeted by a user chain rule; audit records on-behalf with no delegation id

- Severity: **major**
- Steps to reproduce:
  1. Keep N active for Dr A→Dr B with `include_sensitive_results=false`. Temporarily configure escalation chain level 1 `user:<Dr B user id>` (level 2 `role:admin`) and release a C3 sensitive critical order (`5C650083`, `k=2.0`).
  2. Observe Dr B gets the value-free in-app notification and alert list shows `Restricted test`; order remains locked.
  3. As Dr B call `POST /lab/critical-alerts/88233cce-6cb5-4b29-9a6b-f1a05f7183ee/acknowledge` with `action_taken`.
- Expected: either Dr B cannot act on a sensitive alert without sensitive scope and the chain escalates when he cannot act, or the action is explicitly authorized and audited with a delegation; a sensitive alert should not be acknowledged on behalf of Dr A without an active sensitive-scoped delegation.
- Actual: acknowledge returns **200** (`acknowledged_by=Brian Delegate`, `acknowledged_on_behalf=true`, `acknowledged_on_behalf_of=Dr A`, action taken stored). Audit row `lab.critical_acknowledged_on_behalf` has `actor_user_id=Dr B`, `on_behalf_of=Dr A`, but **`delegation_id: null`** because `delegation_acting_for(..., "sensitive")` is null for N. The result stays locked, but the delegate can stop escalation on a sensitive alert they are not authorized to view. (When the chain level 1 was `covering_doctor` for `ECC107AC`, sensitive-aware resolution skipped the ineligible delegate with `No active covering doctor` and escalated to admin as expected — `phase1-alert-cases.json` / `db-step4-state.txt`.)
- Suggested fix: enforce sensitive scope for `acknowledge_alert` when the order item is sensitive (e.g., allow only ordering doctor/lab roles or delegates with active `include_sensitive_results=true`), or restrict alert recipient resolution to sensitive-aware recipients in the first place; ensure auditor never records `acknowledged_on_behalf=true` with `delegation_id=null`; add chain-recipient sensitive tests.

### DEF-003 — Sensitive report sharing/review gates are bypassed by admin and delegates without sensitive scope via unshare, resend-notice and direct review

- Severity: **major** (authorization/policy bypass; values still hidden but actions are permitted)
- Steps to reproduce (active Dr A→Dr B delegation without sensitive scope; C3 sensitive report shared by Dr A):
  1. As admin call `POST /lab/orders/{C3 order}/unshare` (or `/report/resend`); as Dr B without sensitive scope call the same endpoints.
  2. As Dr B without sensitive scope call `POST /lab/orders/{sensitive order}/review`.
  3. Inspect responses/audit/order fields.
- Expected: sensitive reports/shares remain doctor-only; admin and delegates without sensitive scope are refused for share and all share-management/review actions on sensitive reports, consistent with `share_order`/`report_for_download`.
- Actual: share itself is blocked (admin 403, Dr B 403) and admin PDF 403, **but**:
  - admin unshare of an active sensitive share → **200** (`phase1-sharing-bypass.json`);
  - Dr B no-flag unshare of an active sensitive share → **200**;
  - Dr B no-flag resend sensitive notice → **200**; admin resend sensitive notice → **200**;
  - Dr B no-flag review of sensitive order `5C650083` → **200**, setting `reviewed_by=Brian Delegate`, `reviewed_on_behalf_of_id=Dr A`.
  - Audit rows for these actions: `lab.report_unshared` by Dr B no-flag records delegation N (which lacks sensitive scope), `lab.report_notice_resent` has `after` only `report_id` (no on-behalf/delegation), `lab.result_reviewed` records on-behalf/delegation N for an order Dr B cannot view values for.
- Suggested fix: require `can_act_for_order(order, actor, "sensitive")` (or equivalent) for `unshare_order`, `resend_notice`, and `review_order` whenever the order/report contains sensitive items, for both admin and delegate paths; include delegation context in resend audit; add tests mirroring `share_order`/PDF negative cases.

### DEF-004 — Patient report-share notices and payment receipts for C3 are delivered to unrelated patient C1

- Severity: **major** (cross-patient notification confidentiality leak; no result value but patient/order/report metadata exposed)
- Steps to reproduce:
  1. Share a C3 sensitive report as Dr A or Dr B with flag on (or make a C3 payment).
  2. Log in as the unrelated synthetic patient C1 account and call `GET /notifications` / inspect notifications.
- Expected: patient-scoped notifications go only to the patient they concern (C3 has no linked patient account in this environment; at minimum not to unrelated C1).
- Actual: `patient-notification-leak.json` shows C1 received multiple `lab.report_shared` notifications `"A lab report is ready for C3 Sensitive (order 3FCBACFB). Open your results to view it."` (and one for C2 order `081AA11D`) plus C3 `payment.receipt` messages `"Hello C3 Sensitive, we received your payment of KES 600.00..."`. C1's `/patients/me/lab-reports` is empty (no report access), but notifications leak another patient's name/order/report/payment existence. Root cause: notification rules `lab.report_shared`/`payment.receipt` have `recipient_roles:["PATIENT"]`; `_recipient_users` resolves all active users with that role and `notify()` adds the target patient user in addition, rather than targeting only the event's patient user.
- Suggested fix: for patient-scoped notifications resolve recipients only from the event's `patient_id` / `patient.user_id` (never role-wide `Role.PATIENT` lookup); add negative test with multiple active patient accounts ensuring no cross-patient delivery.

### DEF-005 — Admin audit log viewer/API exposes raw sensitive result values, test name and analyte

- Severity: **major**
- Steps to reproduce:
  1. Release a sensitive critical result (`E2ESENS`, `k=1.9`, C3).
  2. As admin call `GET /admin/audit-events?entity_id=9d9c4a3e-612f-4948-b0aa-18f7388470b7` (or open `/admin/audit-log` → filter action `lab.results_released` → View).
- Expected: audit viewer should not expose restricted result values/test names to roles that are masked from the clinical result (admin order detail and PDF are masked/403).
- Actual: `phase1-locked.json` (`admin_audit_order_events`) and `ui-leaks.json` / `admin-audit-sensitive-leak.png` show `lab.results_released` AFTER JSON containing `"test_name":"E2E SENSITIVE TEST – NOT CLINICAL"`, `"parameter":{"name":"Potassium"}`, `"display_value":"1.9"`, `"value":1.9`; `lab.results_submitted` AFTER contains `value_numeric:1.9` and `flag:"critical_low"`. The admin UI modal renders this raw AFTER JSON. Audit CSV exports omit before/after columns, so the CSV export itself does not include the value/test name.
- Suggested fix: redact/mask sensitive result fields in audit serialization for viewers without sensitive scope (while preserving hash/audit integrity), or restrict raw audit `before`/`after` payloads to authorized lab/ordering roles; add tests for admin audit API/UI with sensitive results.

## Chat summary

- Step 4 sensitive-result E2E completed on `test/critical-e2e` with C3 `E2ESENS` critical result `k=1.9`; console sandbox active, no real messages; no product defects fixed; evidence in `docs/changes/e2e-critical/evidence/step-04/`.
- PASS: no-filter Dr B sees locked `Restricted test`/`results=[]` raw with no value/test name; PDF 403, awaiting-review excluded, exports 403; default-chain sensitive alert stays with Dr A and escalates to admin; targeted `user:DrB` alert is value-free; `covering_doctor` chain skips ineligible delegate and escalates to admin; with flag S Dr B sees `1.9`/test name/PDF, can review/ack/share/unshare, and every view creates delegated `lab.sensitive_result_view` audit; UI warning text and `Sensitive Included` badge present.
- PASS: flag cannot be edited (no endpoint/UI); revoke+recreate takes effect immediately with same token (404 then locked 200, audit delta 0); Dr C 404/403; lab roles retain full access/print; trends/patient record/search/print/notification content contain no value/test name; admin CSV has no result payload.
- FAIL/LEAKS: **DEF-001** recent API/dashboard widget still show sensitive orders as `Restricted test` cards without flag; **DEF-002** Dr B no-flag can acknowledge targeted sensitive alert (audit on-behalf with `delegation_id:null`); **DEF-003** admin/no-flag delegate can unshare/resend sensitive report and review sensitive order; **DEF-004** unrelated patient C1 receives C3 report-share/payment notifications; **DEF-005** admin audit log viewer exposes `1.9`, test name and Potassium.
- Evidence: `docs/changes/e2e-critical/evidence/step-04/`; report: `docs/changes/e2e-critical/step-04.md`.
