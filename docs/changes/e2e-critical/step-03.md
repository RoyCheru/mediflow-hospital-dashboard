# Step 3 — Covering-doctor delegation (Dr A → Dr B)

Branch: `test/critical-e2e`. Database: throwaway `mediflow_critical_e2e`;
sandbox console adapter active (`MESSAGING_MODE=console`, `EMAIL_PROVIDER=console`,
all channels `provider=console`); no real messages were sent. Evidence is in
`docs/changes/e2e-critical/evidence/step-03/`. All records are synthetic and
phones/emails are masked in this report.

## Method and clock control

- API calls were made against the running backend on `127.0.0.1:5050`; UI checks
  used Playwright against the running frontend on `127.0.0.1:8085`.
- Window boundaries used a file-controlled test clock wrapper
  (`fakeclock_backend.py`, copied into evidence) so API/UI authorization could be
  evaluated at exact instants without waiting real time. Expiry/reassignment and
  escalation checks also used the documented `run_critical_escalations(now=...)`
  job clock (`phase2-boundary-expiry.json`).
- Main delegation window: `2026-12-18T20:00:00Z`–`2026-12-18T20:30:00Z`
  (EAT `23:00`–`23:30`); before-window probes at `19:50Z`, during-window probes
  at `20:10Z`, boundary probes at `20:29:59Z` and `20:30:00Z`. Revocation and
  admin/head tests used later probe times (`20:40Z`, `20:45Z`).
- A second Step 3 sensitive order (`A680BF58`, test `E2ESENS`, normal `k=4.2`)
  was created via the app flow before the window to verify the no-sensitive-scope
  rule. Existing Step 2 orders `081AA11D`, `E1817E33`, plus new orders
  `E455F603` and `A631A682`, were used for non-sensitive coverage.
- Environment note: the Step 2 PDF object for `081AA11D` was no longer in local
  object storage after the scratch `/tmp` directory was reset between sessions,
  so its download returned 500 (stored evidence renamed
  `old-step2-report-pdf-missing-storage-500.json`). Fresh reports created in
  Step 3 downloaded successfully (200); this was fixture storage loss, not
  counted as a Step 3 product defect.

## Checks

| Check | Result | Evidence |
| --- | --- | --- |
| Sandbox/console active; delegation rules/channels configured | PASS | `start-sandbox-verification.txt`: health OK, frontend 200, config `console`/`console`; EMAIL/SMS/WHATSAPP `provider=console`, enabled/configured; `lab.delegation_created`/`revoked`/`expired` rules `IN_APP`+`EMAIL`, severity INFO, quiet-hours exempt; `lab.critical_result` `IN_APP`/`WHATSAPP`/`SMS`. |
| Creation validation: reason required, active doctor, not self, end after start, overlap rejected | PASS | `phase0.json`: missing reason → 422; delegate self Dr A → 422; delegate patient account → 422; end before start → 422; valid Dr A→Dr B future window → 201 (`83bab071-…`, status `scheduled`, reason saved); overlapping Dr A→Dr C same scope → 409 `DELEGATION_OVERLAP`. Validation path also requires delegate role DOCTOR + ACTIVE + profile (`delegation.py::_require_doctor`). |
| Both Dr A and Dr B get creation notifications (in-app + sandbox capture) | PASS | `db-step3-state.txt`: 2 `lab.delegation_created` notifications SENT (Dr A `432b53d0-…`, Dr B `f7c8cfeb-…`) with start/end; 2 EMAIL deliveries SENT with refs `email-sim-5f92c93ae24c` / `email-sim-f09bc6f8631a`; two masked `Simulated email … subject=Covering doctor delegation` captures in `sandbox-capture.log`. |
| Dr B dashboard shows "Covering for Dr A" with end date after creation of matching future window | **FAIL** (DEF-002) | `before-window-ui.json` + `before-window-dr-b-dashboard.png`: at `19:50Z` (before `20:00Z` start) Dr B dashboard says `You are not covering another doctor's results right now.` (no "Covering for Amina Ordering", no end date). After moving clock into window, `during-window-ui-dashboard.json` shows `Covering for Amina Ordering` + `18 Dec 2026, 23:00 – 23:30` + reason. The panel only lists currently active delegations (`covering_for` uses `active_delegations_for_delegate`). |
| Before window: Dr B denied Dr A's orders, results, alerts, share endpoints (strict 403 as specified) | **FAIL status expectation** (DEF-001); no data leak | `phase0.json`: Dr B direct order/result endpoints all denied with **404 NOT_FOUND** (`GET /lab/orders/{081AA11D}`, `E455F603`, sensitive `A680BF58`, `/reports`, `/report`, `/report/pdf`, `/lab/reports/{id}`, `/lab/reports/{id}/pdf`, POST `/share`, `/unshare`, `/report/resend`); list endpoints returned **200 empty** (`/lab/orders`, `/lab/results/recent`, `/lab/results/awaiting-review`, `/lab/critical-alerts`, `?include_acknowledged=1`); covering panel empty. Visits/prescriptions/appointments were 403. Dr A had an open alert (`E455F603`); Dr B banner count 0 (`before-window-ui.json`). No Dr A data returned. |
| During window: Dr B opens Dr A's orders/released results (API); order shows owner + covering label | PASS | `phase1-read.json`: Dr B `GET /lab/orders/081AA11D` → 200, `ordering_doctor=Amina Ordering`, `covering_for=Amina Ordering`, released `k=2.1` visible; `E455F603` 200 with `k=2.3`; order list includes `E455F603`, `E1817E33`, `081AA11D`; `GET /lab/orders/{E1817E33}` 200. `covering_panel` active includes delegation dates/reason. |
| During window: Dr B cannot see Dr A's sensitive results | PASS (with masked order metadata) | `phase1-read.json`: sensitive order `A680BF58` `GET` → 200 with item `name="Restricted test"`, `is_sensitive=true`, `results=[]`, `critical_alert=null`; report metadata 200 (`has_sensitive=true`) but report PDF → **403** "This report contains restricted tests"; awaiting-review excludes it; recent list shows only `Restricted test` with `flags={}`; alerts exclude it. No sensitive value/test name/PDF content exposed. |
| During window: Dr B's UI shows covering labels on dashboard/banner/awaiting-review/review | PARTIAL (DEF-003) | `during-window-ui-dashboard.json`, `during-dr-b-dashboard.png`: banner text `Critical lab result … order E455F603 … · covering for Amina Ordering`; `Covering for` panel shows `Covering for Amina Ordering` with start–end and reason; Lab results cards show `Covering for Amina Ordering`; awaiting-review row shows `Covering For Amina Ordering`, owner Amina. `during-window-ui.json` + `during-dr-b-review-dialog.png`: Dr B opened `Mark reviewed` dialog, entered note, row disappeared, toast `Result marked reviewed`; audit row `lab.result_reviewed` carries on-behalf context. However covered order/result/share/unshare UI is unreachable — see DEF-003. |
| During window: Dr B reviews, acknowledges with action taken, shares and unshares report (API) | PASS | `phase1-actions.json`: `POST /lab/critical-alerts/901c8717-…/acknowledge` body `action_taken="Called ward and reviewed critical potassium as covering doctor"` → 200; response/DB `acknowledged_by=Brian Delegate`, `acknowledged_on_behalf=true`, `acknowledged_on_behalf_of` Dr A, action stored; alert prewindow was covering-labelled (`covering_for=Amina Ordering`) and banner visible before ack. `POST /lab/orders/081AA11D/share` `{comment, critical_contact_confirmed:true}` → 200, `on_behalf=true`, `shared_by=Brian Delegate`; `POST /unshare` reason → 200 `revoked:1`; Dr B order detail after share shows `ordering_doctor=Amina Ordering`, covering label, share record; after unshare share null. |
| During window: Dr B cannot open Dr A's consultations, prescriptions or appointments (403), cannot create/revoke delegation for Dr A's work or re-delegate to Dr C | PASS | `phase1-read.json`: GET `/visits/41ebab82-…` → 403; GET `/visits/…/prescriptions` → 403; GET `/appointments/87e8fcca-…` → 403; Dr B POST `/lab/delegations` with `delegator_id=Dr A` → 403; Dr B POST revoke main → 403 ("A delegate cannot revoke a delegation"). No chaining: Dr B created own active delegation to Dr C (`6940aac7-…`, 201) and Dr C `GET /lab/orders/081AA11D` → 404, Dr C `/lab/critical-alerts` → 200 empty. Dr E create for others also 403 (`phase4-admin-head.json`). |
| During window: UI cannot open covered consultation/orders/released results/share review (dead-end) | **FAIL** (DEF-003) | `during-window-ui-dashboard.json` `consult` + `consult-route-error.txt`: navigating Dr B to `/doctor/consultations/41ebab82-…` calls `GET /visits/41…` → 403 (retried), then shows only the critical banner / later `Could not load this data — You do not have permission to perform this action`; no `Lab orders` panel, `ReleasedResults`, or `Lab report review` dialog. Dashboard Lab results and Awaiting-review `Open results` links use that same route. `LabOrdersPanel` is mounted only inside `routes/doctor/consultations.$visitId.tsx`. |
| Boundary: one second before end works, end second stops access | PASS | `phase2-boundary-expiry.json`: at fake clock `20:29:59Z` Dr B GET `081AA11D`, `E455F603`, `A631A682` → 200, covering panel active (`end_at=20:30:00Z`), `GET /lab/critical-alerts` → 1 covering alert; at `20:30:00Z` all three orders → **404**, covering panel empty, Dr B alerts empty. |
| Expiry job: open alert reverts to Dr A and is reassigned in the chain; notifications/audit | PASS | `phase2-boundary-expiry.json` + `db-step3-state.txt`: `run_critical_escalations(now=2026-12-18T20:30:00Z)` returned `{"escalated": 0, "minutes": 30}`; main delegation `83bab071-…` status `ended` (B→C `6940aac7-…` also `ended`); cover alert `5d29555d-…` (order `A631A682`, released under `covering_doctor` chain so assigned to Dr B) changed from `current_recipient_id=Dr B`/rule `covering_doctor` to `current_recipient_id=Dr A`, `current_level=1`, `delivery_state=delivered`, `last_notified_at=2026-12-18T20:30:00Z`; escalation history has `covering_doctor` notified Dr B then `ordering_doctor` **`reassigned`** Dr A with error `"Covering doctor access ended"`; audit `lab.critical_alert_reassigned` (`from_delegate=Dr B`, `to_doctor=Dr A`, delegation id, level 1); `lab.critical_result` notification to Dr A with dedupe `…:reassigned:83bab071-…`; `lab.delegation_expired` notifications to Dr A and Dr B (and B→C pair); masked console emails in `sandbox-capture.log`. UI after expiry: `ui-audit-after.json`, `after-expiry-dr-a-banner.png` (Dr A sees banner for `A631A682`), `after-expiry-dr-b-dashboard.png` (no covering panel/banner/orders). |
| Revoke active delegation: reason required, access stops immediately using same Dr B token (no relogin), audit/notifications | PASS | `phase3-revoke.json`: second active Dr A→Dr B delegation `30b236a0-…` (20:31–21:00) created 201; Dr B existing token before revoke GET order 081 → 200 and covering active; revoke missing reason → 422, short reason → 422; valid reason `"Returned early — coverage no longer needed"` → 200, status `revoked`, revoked_by Dr A at `20:40:00Z`; same Dr B token immediately: GET order → **404**, POST share → **404**, alerts 0, covering 0, order list 0; second revoke → 409. `db-step3-state.txt`: audit `delegation.revoke` before active/after revoked+reason; `lab.delegation_revoked` notifications to Dr A/B SENT + console emails; `delegation.create` audit for second period. |
| Admin and department head create delegation for any doctor (reason required) | PASS | `phase4-admin-head.json`: Admin missing reason → 422, valid Dr C→Dr E next day 09:00–10:00 → 201, `created_by=E2E Admin`, scheduled; Department head Dr D missing reason → 422, valid Dr B→Dr E next day 10:30–11:30 → 201, `created_by=David Head`, scheduled. Both recipients got `lab.delegation_created` notifications; email deliveries sent via sandbox (masked captures). Doctor with no rights (Dr E) creating for Dr A→Dr C → 403. |
| Audit: Dr B delegated actions carry actor Dr B + on_behalf_of Dr A + delegation id | **PARTIAL/FAIL for report download** (DEF-004) | `db-step3-state.txt`, `phase5-audit-api.json`, `admin-audit-log-ui.json`: `lab.result_reviewed`, `lab.report_shared`, `lab.report_unshared`, `lab.critical_acknowledged_on_behalf` all have `actor_user_id=Dr B`, `on_behalf_of=Dr A`, `delegation_id=83bab071-…` (and `lab.report_shared` has `on_behalf:true`). `lab.report_download` rows for Dr B (3 rows) have `after:null` — no on_behalf_of/delegation id. Dr B's own B→C delegation and auth.login rows are not Dr A actions (no on-behalf expected). |
| Audit entries cannot be edited or deleted through the app (or DB) | PASS | `phase5-audit-api.json`: PATCH/PUT/DELETE `/admin/audit-events/{id}` → 404; POST/PATCH/DELETE `/admin/audit-events` → 405; event unchanged; `admin-audit-log-ui.json` + `admin-audit-log.png`: UI shows only View/Export/Previous/Next, no edit/delete controls; `audit-immutability-db.json`: ORM UPDATE/DELETE and TRUNCATE on `audit_logs` blocked by Postgres trigger `mediflow_refuse_change` ("audit_logs is append-only: UPDATE/DELETE/TRUNCATE refused"); row/count unchanged (302). |
| Ordering doctor remains Dr A; patient-facing report does not name Dr B as ordering doctor | PASS | `ordering-owner-check.txt`: all 5 lab orders have `ordering_doctor_id=f658a7dc-…` (Dr A's profile / Dr A user); Dr B order views during window show `ordering_doctor=Amina Ordering`, `covering_for=Amina Ordering`; after expiry Dr A own view has `covering_for=null`. Share record `5ef5c3e8-…` has `doctor_id=Dr A profile`, `shared_by_id=Dr B`, `on_behalf=true`, then revoked; report PDF `LAB-RPT-2026-000004` generated for `E455F603` contains `Ordering doctor` → `Amina Ordering`, zero occurrences of `Brian Delegate`. |

## Defects

### DEF-001 — Before-window/outside-window denial uses 404 and 200-empty instead of the specified 403

- Severity: **minor** (authorization still denies access; no Dr A data returned)
- Steps to reproduce:
  1. Create Dr A→Dr B delegation starting later; while before the start (or after end/revoke), call as Dr B:
     `GET /lab/orders/{order}`, `/lab/orders/{order}/reports`, `/lab/orders/{order}/report`, `/lab/orders/{order}/report/pdf`, `/lab/reports/{report}`, `/lab/reports/{report}/pdf`, `POST /lab/orders/{order}/share`, `/unshare`, `/report/resend`; and `GET /lab/orders`, `/lab/results/recent`, `/lab/results/awaiting-review`, `/lab/critical-alerts`.
  2. Observe HTTP statuses.
- Expected (per Step 3 item 2): 403 on Dr A's orders, results, alerts and share endpoints.
- Actual: direct object/share endpoints return **404 `NOT_FOUND`** (`Lab order not found` / `Lab report not found`, deliberately used for non-enumeration) and list endpoints return **200 with empty `items`**; Dr B's visit/prescriptions/appointments endpoints return 403. No data leaks. (`phase0.json`.)
- Suggested fix: either align the endpoint contract/acceptance criteria to the deliberate 404/empty-list non-enumeration design (and document it), or return 403 for these denied doctor actions if the security policy requires that exact status. Add tests pinning the chosen contract.

### DEF-002 — Future scheduled delegation does not appear on Dr B's dashboard “Covering for” panel with end date

- Severity: **minor** (display gap; no access is granted before start)
- Steps to reproduce:
  1. As Dr A create a delegation for Dr B with a future start (e.g. 20:00–20:30 when now is 19:50).
  2. As Dr B open `/doctor` before the start time.
- Expected (Step 3 item 1): Dr B's dashboard shows “Covering for Dr A” with the end date after creation.
- Actual: the dashboard panel says “You are not covering another doctor's results right now.” and shows nothing until the window starts. `CoveringForPanel` uses `listCoveringDelegations` → `active_delegations_for_delegate` which filters `start_at <= now < end_at`; scheduled delegations are only visible in `Delegation history` on `/doctor/delegations`. Once active, the panel shows `Covering for Amina Ordering`, date range (`23:00–23:30` EAT), and reason (`before-window-ui.json`, `during-window-ui-dashboard.json`).
- Suggested fix: show scheduled/upcoming covering delegations in the panel with a “Scheduled” badge and end date (or explicitly document that the dashboard only shows active coverage and adjust the requirement/test); add UI test for both scheduled and active states.

### DEF-003 — Covered orders/results/share UI is unreachable for the covering doctor; only API works

- Severity: **major**
- Steps to reproduce:
  1. While Dr A→Dr B delegation is active, as Dr B open `/doctor` and click `Open results` (critical banner or Lab results card) or `/doctor/awaiting-review` row's `Open results`; or navigate directly to `/doctor/consultations/41ebab82-eac9-48ff-872d-5f40aa71881e`.
  2. Observe the consultation request and rendered page.
  3. Try to reach the order/results panel, released-results acknowledgement, or `LabReportReviewDialog` share/unshare controls for Dr A's order in UI.
- Expected (Step 3 item 3): Dr B can open Dr A's lab orders and released results, review/acknowledge/share/unshare in UI, with “covering for” labels on every action (while still not opening Dr A's clinical consultation itself, item 4).
- Actual: all those actions are only available via API during this test. `LabOrdersPanel`, `ReleasedResults` and `LabReportReviewDialog` are rendered only inside `/doctor/consultations/$visitId` (`frontend/src/routes/doctor/consultations.$visitId.tsx`), whose query calls `GET /visits/{visitId}`. That endpoint is clinical-visit ownership gated (`_assert_read` → 403 for Dr B) independently of lab delegation; the UI retries and then renders `Could not load this data — You do not have permission to perform this action`, with no lab orders/released results/share controls. Dashboard/awaiting-review links lead to this dead-end. The `Mark result reviewed` UI action works from the awaiting-review list and its row has a `Covering For Amina Ordering` badge, but the review dialog itself does not mention covering-for; the covering-labelled `LabReportReviewDialog` is unreachable. (`during-window-ui.json`, `during-window-ui-dashboard.json`, `consult-route-error.txt`, `during-dr-b-consult-denied.png`.)
- Suggested fix: provide a covered-result UI path that does not require access to the clinical consultation (e.g. a covering-aware doctor order/results route/component using `/lab/orders`/`/lab/orders/{id}` and delegated report endpoints), link dashboard/awaiting-review items there, and show covering-for in all action dialogs. Keep clinical consultation/prescriptions/appointments denied per item 4. Add frontend tests for delegate access labels/actions.

### DEF-004 — `lab.report_download` audit entries for covering-doctor downloads omit on-behalf-of and delegation identity

- Severity: **major** (audit attribution requirement)
- Steps to reproduce:
  1. While Dr A→Dr B is active, as Dr B download a released report PDF (`GET /lab/orders/{order}/report/pdf` or `/lab/reports/{id}/pdf`).
  2. Query `audit_logs` for `actor_user_id=Dr B` and `action='lab.report_download'`.
- Expected (Step 3 item 8): every Dr B delegated action audit entry carries `actor = Dr B`, `on_behalf_of = Dr A`, and `delegation_id`.
- Actual: `lab.report_download` rows `9559f66f-…`, `483aeec3-…` (for `081AA11D` report) and the fresh-report download row have `actor_user_id=Dr B` and `actor_role=DOCTOR` but **`after=null`** — no `on_behalf_of` and no `delegation_id`. By contrast `lab.result_reviewed`, `lab.report_shared`, `lab.report_unshared`, `lab.critical_acknowledged_on_behalf` all correctly include both fields (`phase5-audit-api.json`, `db-step3-state.txt`). (`report_routes.py::order_report_pdf`/`report_pdf` call `record_audit("lab.report_download", "lab_report", ..., actor=current_user())` without the delegation context; `reports.report_for_download` returns the report but does not return/record delegation for the audit.)
- Suggested fix: resolve `delegation_acting_for(user, order, "view"/"sensitive")` (or call a helper) when recording `lab.report_download` and include `on_behalf_of`/`delegation_id` in `after`; add an audit test for a delegate downloading a report.

## Chat summary

- Step 3 delegation E2E completed on `test/critical-e2e`; console sandbox active, no real messages, all synthetic data; artifacts in `docs/changes/e2e-critical/evidence/step-03/`.
- PASS: creation validation (reason/self/non-doctor/date/overlap), Dr A+B creation notifications + masked sandbox emails, Dr B before-window no data/banner, active-window API order/results/review/ack(work noted)/share/unshare, sensitive values/PDF hidden, Dr B denied consultations/prescriptions/appointments and delegation abuse/no chaining, boundary 20:29:59→200 vs 20:30:00→404, expiry reassigns open alert to Dr A with audit/notifications, revoke stops same Dr B token immediately, admin/head creation works, audit immutable, owner/PDF remain Dr A.
- FAIL defects: DEF-001 before/outside-window denials return 404/200-empty not 403; DEF-002 scheduled future delegation absent from Dr B dashboard Covering panel/end date; DEF-003 covered order/results/share UI unreachable because consultation route is 403 (only API works); DEF-004 `lab.report_download` audit rows for Dr B lack `on_behalf_of`/`delegation_id`.
- Evidence: `docs/changes/e2e-critical/evidence/step-03/`; report: `docs/changes/e2e-critical/step-03.md`; no product defects fixed.
