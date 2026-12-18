# Step 1 — Static audit

Branch: `test/critical-e2e`. This step was static only: **no app, HTTP request, browser,
worker, scheduler or test process was run**. The sandbox adapter remains configured as in
Step 0 (`MESSAGING_MODE=console`, `EMAIL_PROVIDER=console`, all external channel configs
`provider=console`); no messages were sent. All paths below are relative to the repo root;
evidence is in `docs/changes/e2e-critical/evidence/step-01/`.

## 1. Old ownership-pattern grep

Patterns searched across `backend/app` (`--glob '!**/__pycache__/**'`):
`order\.doctor\.user_id`, `\.doctor\.user_id`, `doctor_user_id`, `doctor_id\s*(==|!=)`,
`doctor\.id\s*(==|!=)`, `ordering_doctor` (119 raw hits; full output:
`evidence/step-01/ownership-grep.txt`).

### Hits in or directly adjacent to lab orders/results/reports

| Hit(s) | Disposition / written reason |
| --- | --- |
| `app/lab/access.py:19,86,91,108,119,122,156` | **Single access implementation** (`order_doctor_user_id`, `can_act_for_order`, `delegation_acting_for`, `active_delegates_for_order`). This is the only file allowed to evaluate delegation; the comparisons are inside `can_act_for_order` / its helpers. |
| `app/lab/escalation.py:24,53,117,149` | Escalation **recipient-rule vocabulary/defaults** (`ordering_doctor`, `covering_doctor`, `department_head`, `role:DOCTOR`), not order authorization. Stays. |
| `app/lab/escalation.py:329,331,358,359` | Recipient resolution: gets ordering doctor for `ordering_doctor`/`department_head` rules; notification targeting, not access control. Stays. |
| `app/lab/escalation.py:409,416,439,440` | Covering-for text and `doctor_name` display values; access is decided by `_can_access_alert`/route auth. Stays. |
| `app/lab/escalation.py:411` | Calls `active_delegation()` from `app/lab/access.py`; delegation goes through the access helper. Stays. |
| `app/lab/escalation.py:736,743,758,765,776,781` | Alert reassignment lookup/fallback history metadata and notification/audit fields; no order-authorization decision. Stays. |
| `app/lab/escalation.py:876,881,882,886` | Delegation-expiry reassignment identifies the delegated recipient and calls `active_delegation()` before reassigning; access window goes through `access.py`. Stays. |
| `app/lab/results.py:1411` | Persists `doctor_user_id` on a newly created `LabCriticalAlert`; not authorization. Stays. |
| `app/lab/results.py:1490,1491` | `_notify_amended_alert_closed` notification recipients include ordering doctor + eligible delegates via `active_delegates_for_order()`; notification targeting only. Stays. |
| `app/lab/results.py:1753,1764,1790,1791,1793` | Computes `acknowledged_on_behalf` metadata/audit fields; actual authorization is `get_alert_for` → `_can_access_alert` → `can_act_for_order`. Stays. |
| `app/lab/results.py:1845,1860,1861` | Unreviewed-row output (`ordering_doctor`/id); access is decided earlier by `_order_visible_for_review` → `can_act_for_order`. Stays. |
| `app/lab/results.py:1936,1945,1946` | Overdue-row output; endpoint is admin/lab-manager role-gated aggregate (no doctor order access). Stays. |
| `app/lab/results.py:2055` | Recent-results cover label; access decided earlier by `can_act_for_order("view"/"sensitive")`. Stays. |
| `app/lab/results.py:2134` | Chain-recipient exception inside `_can_access_alert`; doctor access still requires the preceding `can_act_for_order` check. Stays (no bypass). |
| `app/lab/results.py:2165,2166` | Alert serializer display fields; list/get access is enforced with `_can_access_alert`; sensitive name is masked by `serialize_alert`. Stays. |
| `app/lab/results.py:2257,2259` | `_notify_released` recipient targeting (ordering doctor + `active_delegates_for_order`). Stays. |
| `app/lab/results.py:2577` | Worksheet/amendment ordering-doctor display; worksheet routes are lab-role-only and call `_require_sensitive_access`. Stays. |
| `app/lab/orders.py:354` | `_visit_for_doctor` direct visit-ownership check for **new order creation/context**; no order exists yet so `can_act_for_order` cannot apply; delegates must not create/manage orders (role DOCTOR). Stays with this reason. |
| `app/lab/orders.py:494` | Persists `ordering_doctor_id` on draft creation. Stays. |
| `app/lab/orders.py:1266,1267` | Serialized `ordering_doctor`/id labels. Stays. |
| `app/lab/orders.py:1512,1515` | STAT override notification recipient targeting (ordering doctor + admins/cashiers); not access. Stays. |
| `app/lab/orders.py:1536,1538` | Rejection notification targeting (ordering doctor + `active_delegates_for_order`). Stays. |
| `app/lab/reports.py:284` | PDF payload `ordering_doctor` label. Stays. |
| `app/lab/reports.py:357` | Persists `doctor_user_id` on `LabReport`. Stays. |
| `app/lab/reports.py:520` | Share `on_behalf` flag/audit metadata; access is `_can_manage_order("share")` plus sensitive check. Stays. |
| `app/lab/reports.py:27` (hardcoded `RESEND_SECONDS`, no ownership hit) | Not an ownership hit; reported under §6. |
| `app/lab/order_models.py:120`, `app/lab/result_models.py:65,233` | Schema columns for ordering/doctor ownership and joining. Stays. |
| `app/integrations/lab_report_pdf.py:225` | Renders `ordering_doctor` text from the immutable report payload. Stays. |

### Hits outside lab-order authorization (different modules; written reason why they stay)

| Hit(s) | Reason it stays |
| --- | --- |
| `app/trends/service.py:652,678` | Writes `ordering_doctor_id` into `Observation` when capturing a released lab result (data provenance); does not authorize access. Stays. |
| `app/trends/service.py:1487` | Direct sensitive-observation visibility rule (`observation.ordering_doctor_id == user.id`) in the separate trends module; no `LabOrder` object and no covering-delegation support. Stays out of `can_act_for_order`, but see **DEF-005** (residual gap). |
| `app/trends/service.py:1593` | `monitoring_due` selects the logged-in doctor's own visits (`Visit.doctor_id`); visit ownership, not lab order. Stays. |
| `app/trends/models.py:104` | Trend `Observation.ordering_doctor_id` model column. Stays. |
| `app/patients/service.py:225` | Clinic patient search filters the doctor's own appointments (`Appointment.doctor_id`). Stays. |
| `app/scheduling/today.py:118` | Today's schedule query filters `Appointment.doctor_id`. Stays. |
| `app/scheduling/service.py:418,599,604,648,995` | Appointment/availability ownership and filters. Stays. |
| `app/scheduling/routes.py:172,306,393,458,557` | Doctor availability/appointment route ownership. Stays. |
| `app/claims/routes.py:123,140` | Doctor/visit ownership for claims. Stays. |
| `app/clinical_records/service.py:131,212,338,382,503,558` | Appointment/visit doctor ownership for clinical records. Stays. |
| `app/clinical_records/routes.py:34,53,83` | Visit/appointment doctor checks/routes. Stays. |
| `app/ai_assistance/service.py:69,108` | Visit doctor ownership for AI summary/assistance. Stays. |
| `app/analytics/service.py:150,181` | Doctor-workload analytics filters by `Appointment.doctor_id`/`Visit.doctor_id`. Stays. |
| `app/notifications/emitters.py:16,24,34,42,211,225` | Appointment notification recipient lookup (`appointment.doctor.user_id`), not authorization. Stays. |
| `app/tasks/notifications.py:66,88` | Appointment-reminder notification recipient lookup. Stays. |
| `app/common/permissions.py:87` | `assert_doctor_owns_visit` for clinical visit access (separate from lab order delegation). Stays. |
| `app/admin/staff_routes.py:37,50` | Admin staff availability rules/exceptions by owner doctor. Stays. |
| `app/admin/routes.py:28` | Admin visits filter by `doctor_id`. Stays. |
| `app/admin/staff_service.py:181,504,509,558,705,716,728,798` | Admin staff availability/appointment doctor filters. Stays. |
| `app/demo_seed.py:912` | Demo seed fixture appointment query. Stays. |

Every one of the 119 raw grep hits is covered by the rows above; no other direct
`order.doctor.user_id`/`doctor_id ==`/`ordering_doctor` authorization hit exists in
`backend/app`. The lab-order access decision paths listed in §3 pass through
`app/lab/access.py::can_act_for_order` (directly or via `get_order_for` / `can_see_sensitive`
/ `_require_sensitive_access`).

## 2. Architecture test and mutation check

| Check | Result | Evidence |
| --- | --- | --- |
| Architecture/static guard test exists | **FAIL** | `evidence/step-01/architecture-test-search.txt`: `backend/tests/` contains functional tests only (including `test_covering_doctor_escalation.py`, which exercises endpoints but does not inspect source/AST); no file named architecture, no test references `can_act_for_order` or an ownership-pattern guard. |
| Re-adding a direct check in a scratch copy makes the architecture test fail | **BLOCKED (no architecture test exists)** | No architecture test to execute; mutation was not run (and the app/test suite was not run in this static step). The change note claimed "covered by grep/architecture tests" but no such test is present. |

**DEF-001** records the missing guard. With no guard, adding a direct check (for example
replacing `list_orders`' `can_act_for_order` filter with `order.doctor.user_id == user.id`)
would not fail any existing test by construction.

## 3. Endpoint inventory and access-function calls

Abbreviations: `CAO(a)` = `app.lab.access.can_act_for_order(user, order, a)`;
`GOF(a)` = `app.lab.orders.get_order_for(..., a)` → `CAO(a)`;
`CS` = `app.lab.orders.can_see_sensitive(order, user)` → `CAO("sensitive")`;
`SA` = `app.lab.results._require_sensitive_access(item, user)` → `CS`;
`—` = no `can_act_for_order` call (reason given).

### Lab orders, specimens and worklist

| Endpoint | Access function called | Note |
| --- | --- | --- |
| `POST /lab/orders` | — | `_visit_for_doctor` direct visit-doctor check; new order does not exist, delegates must not create/manage orders. |
| `GET /lab/orders` | `CAO("view")` + `CAO("sensitive")` audit gate | Doctor rows filtered; `list_orders` calls `audit_sensitive_delegated_view` for sensitive delegated rows. |
| `GET /lab/orders/{order_id}` | `GOF("view")` | Sensitive delegated view audited when applicable. |
| `PATCH /lab/orders/{order_id}` | `GOF("view")` then `update_draft` → `_draft_for_doctor` → `_is_own` → `CAO("manage")` | Only own doctor passes manage; delegates rejected. |
| `POST /lab/orders/{order_id}/items` | `GOF("view")` then `CAO("manage")` via `_draft_for_doctor` | Same. |
| `DELETE /lab/orders/{order_id}/items/{item_id}` | `GOF("view")` then `CAO("manage")` via `_draft_for_doctor` | Same. |
| `POST /lab/orders/{order_id}/sign` | `GOF("view")` then `CAO("manage")` via `_draft_for_doctor` | Same. |
| `POST /lab/orders/{order_id}/cancel` | `GOF("view")` then `_check_cancel_rights` → `_is_own` → `CAO("manage")` for doctors | Lab senior/manager/admin roles allowed by role policy. |
| `POST /lab/orders/{order_id}/items/{item_id}/cancel` | `GOF("view")` then `CAO("manage")` via `_check_cancel_rights` | Same. |
| `POST /lab/orders/{order_id}/pregnancy-status` | `GOF("view")` then `change_pregnancy_status` → `_is_own` → `CAO("manage")` | Same. |
| `GET /lab/order-context` | — | `_visit_for_doctor` direct visit-doctor ownership; no order exists; delegates must not create orders. |
| `POST /lab/orders/{order_id}/override` | `GOF("view")`; doctor branch `_is_own` → `CAO("manage")` | Lab/admin roles allowed by `ORDER_OVERRIDE`; doctors own only. |
| `POST /lab/specimens/{id}/collect` | `CS` (for response masking only) | Role `SPECIMEN_HANDLE` lab tech/senior only; no per-order doctor access (lab worklist operation). |
| `POST /lab/specimens/{id}/receive` | `CS` (response masking only) | Same. |
| `POST /lab/specimens/{id}/process` | `CS` (response masking only) | Same. |
| `POST /lab/specimens/{id}/reject` | `CS` (response masking only) | Same. |
| `GET /lab/specimens/{id}/label` | — | Role `WORKLIST_VIEW` (lab/admin); label data only, no order-authorization call. |
| `GET /lab/rejection-reasons` | — | Static enum lookup; role `WORKLIST_VIEW`. |
| `GET /lab/worklist/summary` | — | Role `WORKLIST_VIEW` (lab/admin); counts only. |
| `GET /lab/worklist/incoming` | `CS` only (via `serialize_order` masking) | Role `WORKLIST_VIEW`; no per-order `CAO`; lab/admin only. |
| `GET /lab/worklist/processing` | `CS` only (via `processing_specimens` masking) | Role `WORKLIST_VIEW`; no per-order `CAO`; lab/admin only. |
| `PUT /lab/{test,panel}s/{id}/billing` | — | Role `BILLING_LINK` admin only; catalog/billing metadata. |

### Lab results, amendments, attachments and critical alerts

| Endpoint | Access function called | Note |
| --- | --- | --- |
| `GET /lab/items/{id}/worksheet` | `get_item_for` → `GOF("view")`; `_lab_item` + `worksheet` → `SA` (`CS`/`CAO("sensitive")`) | Role `RESULT_VIEW_UNRELEASED` (lab/admin; doctors/delegates cannot call). |
| `PUT /lab/items/{id}/results` | `_lab_item` → `GOF("view")` + `SA` | Role `RESULT_ENTER` (lab tech/senior). |
| `POST /lab/items/{id}/submit` | `_lab_item` → `GOF("view")` + `SA` | Same. |
| `POST /lab/items/{id}/attachments` | `_lab_item` → `GOF("view")` + `SA` | Same. |
| `GET /lab/attachments/{id}` | `attachment_for` → `get_item_for` → `GOF("view")` + `SA` | Role `RESULT_VIEW`; doctor/delegate access goes through order access. |
| `GET /lab/amendment-reasons` | — | Static `AMENDMENT_REASONS` lookup; role `WORKLIST_VIEW`. |
| `GET /lab/items/{id}/amendments` | `_lab_item` → `GOF("view")` + `SA` | Role `RESULT_VIEW`. |
| `POST /lab/items/{id}/amendments` | `_lab_item` → `GOF("view")` + `SA` | Role `AMENDMENT_START` senior only. |
| `GET /lab/items/{id}/result-versions` | `_lab_item` → `GOF("view")` + `SA`; `result_versions` also `SA` | Role `RESULT_VIEW`. |
| `GET /lab/amendments/{id}/worksheet` | `get_amendment_for` → `GOF("view")`; explicit `SA`; `worksheet` `SA` | Role `RESULT_VIEW_UNRELEASED`. |
| `PUT /lab/amendments/{id}/results` | `get_amendment_for` → `GOF("view")` + `SA` | Role `AMENDMENT_ENTER`. |
| `POST /lab/amendments/{id}/submit` | `get_amendment_for` → `GOF("view")` + `SA` | Role `AMENDMENT_ENTER`. |
| `POST /lab/amendments/{id}/verify` | `get_amendment_for` → `GOF("view")` + `SA` | Role `AMENDMENT_VERIFY` senior only. |
| `POST /lab/amendments/{id}/cancel` | `get_amendment_for` → `GOF("view")` + `SA` | Role `AMENDMENT_START`. |
| `POST /lab/amendments/{id}/communications` | `get_amendment_for` → `GOF("view")` + `SA` | Role `CRITICAL_COMMUNICATE`. |
| `POST /lab/items/{id}/verify` | `_lab_item` → `GOF("view")` + `SA` | Role `RESULT_VERIFY` senior only. |
| `POST /lab/orders/{id}/verify` | `orders.get_order_for` → `GOF("view")` | Role `RESULT_VERIFY` senior only; lab role has sensitive access via CAO; no doctor/delegate route access. |
| `POST /lab/results/bulk-verify` | per item `_lab_item` → `GOF("view")` + `SA` | Role `RESULT_VERIFY`. |
| `POST /lab/items/{id}/return` | `_lab_item` → `GOF("view")` + `SA` | Role `RESULT_VERIFY`. |
| `POST /lab/items/{id}/communications` | `_lab_item` → `GOF("view")` + `SA` | Role `CRITICAL_COMMUNICATE`. |
| `GET /lab/results/recent` | `recent_released`: `CAO("view")` + `CS` seen; sensitive delegated audit | **Doctor dashboard "Lab results" widget**; returns own + covered released results; role `RESULT_FEED` DOCTOR. |
| `GET /lab/critical-alerts` | `_can_access_alert`: doctor `CAO(view)` or `CAO(sensitive)`; `serialize_alert` `CS` masking; admin/lab roles role-gated | **Critical banner + queue**: doctor filtering, chain-recipient exception; sensitive delegated view audited. |
| `POST /lab/critical-alerts/{id}/acknowledge` | `get_alert_for`: doctor `_can_access_alert` → `CAO(view/sensitive)`; admin role-gated | Role `CRITICAL_ACK` (doctor/admin); `acknowledge_alert` uses `delegation_acting_for` for on-behalf audit only. |
| `GET /lab/worklist/verification` | `CS` masking in `_row_base` only | Role `WORKLIST_VIEW` (lab/admin); no per-order CAO. |
| `GET /lab/worklist/completed` | `CS` masking in `_row_base` only | Role `WORKLIST_VIEW`; report metadata not test-result values. |

### Reports, sharing, PDFs and patient portal

| Endpoint | Access function called | Note |
| --- | --- | --- |
| `GET /lab/orders/{id}/reports` | `GOF("view")` via `_order` | Role `REPORT_VIEW`; metadata only (no test values/test names). |
| `GET /lab/orders/{id}/report` | `GOF("view")` via `_order` | Metadata only. |
| `GET /lab/orders/{id}/report/pdf` | `GOF("view")` + `report_for_download`: doctor `CAO("view")` + `CAO("sensitive")` if `has_sensitive`; admin forbidden on sensitive; lab roles allowed | Sensitive delegated view audited. |
| `GET /lab/reports/{id}` | `report_for_download`: doctor `CAO("view")` + `CAO("sensitive")`; lab roles allowed; admin sensitive forbidden; patient share branch in service | Role `REPORT_VIEW` (doctor/lab/admin). |
| `GET /lab/reports/{id}/pdf` | same `report_for_download` | Sensitive delegated view audited. |
| `GET /lab/reports/verify/{code}` | — | Public-safe verification: returns only validity/reference/released_at; no patient order data. |
| `POST /lab/orders/{id}/share` | `_order` → `GOF("view")`; `share_order` `_can_manage_order("share")` → `CAO("share")`; sensitive report doctor `CAO("sensitive")`, admin forbidden | Role `REPORT_SHARE` (doctor/admin); audit includes delegation/on-behalf. |
| `POST /lab/orders/{id}/unshare` | `_order` → `GOF("view")`; `unshare_order` `_can_manage_order("unshare")` → `CAO("unshare")`; **no `CAO("sensitive")` check** | **DEF-003**: non-sensitive delegate/admin can unshare a sensitive report. |
| `POST /lab/orders/{id}/report/resend` | `_order` → `GOF("view")`; `resend_notice` `_can_manage_order(order, actor)` default `"share"` → `CAO("share")`; **no sensitive check** | **DEF-003**: notice resend not gated by sensitive scope (content is generic notice). |
| `GET /patients/me/lab-reports` | — | Patient portal; `patient_profile_for_user` + `reports.patient_reports` filters active `LabReportShare` for that patient; audited `lab.report_list_own`. |
| `GET /patients/me/lab-reports/{id}/pdf` | — (patient branch of `report_for_download` checks profile match + active patient share) | Role PATIENT; audited `lab.report_download_own`. |

### Critical-alert review, delegation, settings and dashboard/panel endpoints

| Endpoint | Access function called | Note |
| --- | --- | --- |
| `GET /lab/results/awaiting-review` | `unreviewed_results` → `_order_visible_for_review` → `CAO("view")` + `CAO("sensitive")` per order; sensitive delegated audit | **Results awaiting review widget**; role DOCTOR. |
| `GET /lab/results/overdue-review` | `CS` masking only in rows; no per-order CAO | Role ADMIN/LAB_MANAGER aggregate list across orders; reported as no per-order access function. |
| `POST /lab/orders/{id}/review` | `review_order` → `GOF("review")` → `CAO("review")` | Role DOCTOR; **no explicit sensitive check (DEF-003)**. |
| `POST /lab/results/{id}/review` | same `review_order` → `CAO("review")` | Same. |
| `GET /lab/critical-alerts/admin-closures` | `list_alerts` → `_can_access_alert` → doctor `CAO(view/sensitive)` or chain exception; admin/lab manager role gate; non-head doctor forbidden | **Admin closure review list**; `serialize_alert` CS masking. |
| `GET /lab/delegations`, `GET /doctor/delegations` | — | Delegation list scoped by delegator/delegate/department-head/admin in `delegation.list_delegations`; not an order access call. |
| `POST /lab/delegations`, `POST /doctor/delegations` | — | Delegation creation actor/delegator/head/admin checks; no order exists. |
| `POST /lab/delegations/{id}/revoke`, `POST /doctor/delegations/{id}/revoke` | — | Delegation-management authorization; no order access call. |
| `GET /lab/delegation-candidates`, `GET /doctor/delegation-candidates` | — | Candidate list; role doctor/admin. |
| `GET /lab/delegations/covering`, `GET /doctor/covering` | — (calls `active_delegations_for_delegate` from access module) | **Covering-for dashboard panel**; not order-specific; role DOCTOR. |
| `GET/PATCH /lab/escalation-settings`, `GET/PATCH /admin/lab-escalation-settings` | — | Escalation settings; role ADMIN/LAB_MANAGER. |

### Exports and PDFs (related non-order-data endpoints)

| Endpoint | Access function called | Note |
| --- | --- | --- |
| `GET /lab/catalog/template` | — | Catalog template download; role `CATALOG_EDIT`; no patient/order data. |
| `GET /lab/catalog/export` | — | Catalog workbook export; role `CATALOG_EXPORT`; no patient/order data. |
| `GET /lab/catalog/prices/template` | — | Price template; role `PRICE_IMPORT` admin; catalog metadata only. |
| `GET /reports/exports`, `POST /reports/exports`, `GET /reports/exports/{id}`, `GET /reports/exports/{id}/download` | — | Admin analytics exports; analytics service does not read lab orders/results; no order access call. |
| `POST /admin/audit-exports` | — | Admin audit CSV export; admin-only; audit rows can mention lab actions but endpoint is not lab-order data access. |
| `GET /invoices/{id}/pdf` | — | Invoice PDF, not lab report; no lab-order access call (billing scope). |

### Banner/dashboard widget mapping (frontend → backend)

- `CriticalResultsBanner` → `GET /lab/critical-alerts` (access above).
- `LabResultsWidget` → `GET /lab/results/recent` (`CAO` view + `CS`).
- `AwaitingReviewWidget` → `GET /lab/results/awaiting-review` (`CAO` view + sensitive).
- `CoveringForPanel` → `GET /lab/delegations/covering` (delegation helper; no order).
- Lab worklist → `/lab/worklist/summary`, `/incoming`, `/processing`, `/verification`, `/completed`, `/lab/critical-alerts`, `/lab/critical-alerts/admin-closures`, `/lab/results/overdue-review` (see table).
- Top-bar notifications → `GET /notifications` (recipient-user filter; no lab-order access function; not a lab data list).

**Endpoints that do not call `can_act_for_order` (complete list from the tables above):**
`POST /lab/orders`, `GET /lab/order-context` (visit ownership direct by design);
`POST /lab/specimens/{id}/collect|receive|process|reject` (role gate; `CS` masking only),
`GET /lab/specimens/{id}/label`, `GET /lab/rejection-reasons` (role/static);
`GET /lab/worklist/summary|incoming|processing|verification|completed` (role gate; `CS`
masking on rows; no per-order doctor access); `PUT /lab/{test,panel}s/{id}/billing`
(admin metadata); `GET /lab/amendment-reasons` (static); `GET /lab/reports/verify/{code}`
(public-safe); `GET /patients/me/lab-reports` and its PDF (patient share filter);
all delegation CRUD/settings/covering endpoints (management, no order case);
`GET /lab/results/overdue-review` (admin/lab-manager aggregate; `CS` masking);
catalog template/export/price-template endpoints; analytics/audit exports; invoice PDF.
No endpoint in the lab-order/result/report/alert doctor path is missing a `CAO`
check except the sensitive-scope gaps listed as DEF-003 and the intentional
new-order/visit-ownership exception.

## 4. Sensitive-result checks and delegation path

| Enforcement point | What it checks |
| --- | --- |
| `app/lab/access.py:72-114` (`can_act_for_order`, `"sensitive"`) | Lab roles true; research/admin false; ordering doctor own true; delegate only if active direct delegation has `include_sensitive_results=True`; all others false. |
| `app/lab/access.py:115-127` (`delegation_acting_for`) | Same direct active delegation; `include_sensitive=True` only for `"sensitive"` action; no chaining. |
| `app/lab/access.py:182-201` (`audit_sensitive_delegated_view`) | Writes `lab.sensitive_result_view` with actor/on_behalf_of/delegation_id for eligible delegated sensitive views. |
| `app/lab/orders.py:122-125` (`can_see_sensitive`) | All order/result masking and sensitive-sensitive queries delegate to `CAO("sensitive")`. |
| `app/lab/orders.py:1244-1308` (`serialize_order`), `1173-1200` (`serialize_item`), `1202-1227` (`serialize_specimen`) | Hidden sensitive item name → `Restricted test`, code/test id/panel ids/results/critical alert removed; specimen tests masked. |
| `app/lab/orders.py:135-157` (`get_order_for`) + `1314-1337` (`list_orders`) | Sensitive delegated view audit on view/review/share/unshare; list audit. |
| `app/lab/results.py:118-120` (`_require_sensitive_access`) and `2441` (`worksheet`), `979-982` (`amendment_worksheet`), `2368-2376` (`attachment_for`), `1100-1101` (`result_versions`) | Forbidden on sensitive item unless `can_see_sensitive`; every lab item route goes through `_lab_item` (`result_routes.py:22-29`), plus explicit amendment route checks (`result_routes.py:124,132,141,150,159,168`). |
| `app/lab/results.py:1813-1818,1888-1902` | Awaiting-review uses `CAO("view")` + `CAO("sensitive")`; sensitive-only rows excluded for non-sensitive delegates; mixed rows mask sensitive names and audit delegated sensitive view. |
| `app/lab/results.py:2011-2075` (`recent_released`) | Uses `CAO("view")` + `CS` filtering; masks sensitive test names; audits delegated sensitive view. |
| `app/lab/results.py:2109-2161` (`_can_access_alert`, `serialize_alert`) and `2216-2240` (`list_alerts`) | Sensitive alert doctor access requires `CAO("sensitive")`; masked test name; audit for delegated sensitive alerts. |
| `app/lab/reports.py:461-556` (`share_order`) | Sensitive report: admin forbidden; doctor requires `CAO("sensitive")`; every sensitive item id confirmation required. |
| `app/lab/reports.py:680-720` (`report_for_download`) | Sensitive report: admin forbidden; doctor requires `CAO("sensitive")`; lab roles allowed; patient only active patient share; sensitive delegated download audited. |
| `app/lab/escalation.py:327-355` (`_resolve_rule`) | Sensitive alert recipient resolution skips delegates without `include_sensitive_results`. |
| `app/lab/orders.py`/`results.py` | Admin is non-sensitive (`CAO("sensitive")` false): order serializers hide restricted tests, admin worksheet/PDF/attachment/result versions blocked; lab roles allowed; ordering doctor allowed. |

**Delegation through sensitive checks / bypass review:** Delegates are not special-cased
around `CS`/`SA`; they must satisfy `CAO("sensitive")` with an active direct delegation that
has `include_sensitive_results=True`. The following gaps were found:

- **DEF-003a — unshare bypass:** `POST /lab/orders/{id}/unshare` calls `_order` (`GOF("view")`)
  then `unshare_order` → `_can_manage_order(...,"unshare")` (`CAO("unshare")`) with no
  `CAO("sensitive")`. A non-sensitive active delegate (and an admin) can revoke sharing on a
  report containing a sensitive test; `share_order` blocks the same actors.
- **DEF-003b — resend bypass:** `POST /lab/orders/{id}/report/resend` calls `resend_notice`
  → `_can_manage_order(order, actor)` defaulting to `"share"`, no `CAO("sensitive")`;
  non-sensitive delegate/admin can resend the generic notice for a sensitive report. It does
  not render values/test names, but the action is not sensitive-scope-gated.
- **DEF-003c — review bypass:** direct `POST /lab/orders/{id}/review` and
  `/lab/results/{id}/review` use `GOF("review")`/`CAO("review")` and do not call
  `CAO("sensitive")` or `SA`. A non-sensitive delegate can mark a sensitive-containing order
  reviewed (serializer hides values and awaiting-review omits sensitive-only rows, so this is
  an authorization/policy inconsistency rather than a value leak).
- Metadata-only report endpoints (`/reports`, `/report`) expose no result values or test
  names, only `has_sensitive`/report metadata; `trends/service.py:1487` is a separate
  fail-closed sensitive-observation check and does not grant a bypass, but it also ignores
  covering delegation (DEF-005).

## 5. `lab.critical_result` / `lab.critical_escalated` templates

| Check | Result | Evidence |
| --- | --- | --- |
| No result values or test-name placeholders in either template | PASS | `evidence/step-01/templates-check.txt`: bodies contain only `patient_name`, `order_reference`, `doctor_name`, `minutes`, `covering_for_text`; no value/test-name/parameter placeholders. `_deliver_recipient` context (`escalation.py:428-442`) also contains no values/test names. |
| No patient names in either template | **FAIL** | `lab_critical_result` body (catalog.py:203-207) is `"Critical lab result awaiting your acknowledgment for {patient_name} (order {order_reference}).{covering_for_text}"`; `lab_critical_escalated` body (catalog.py:209-213) is `"A critical lab result for {patient_name} (order {order_reference}) has not been acknowledged by {doctor_name} after {minutes} minutes.{covering_for_text}"`. `notify()` injects `patient_name` into context at `service.py:491-496`; both render it. Also note related `lab_critical_not_reached` (catalog.py:215-218) and `lab_results_released` (198-201) include `{patient_name}`. **DEF-002**. |

## 6. Hardcoded timeouts, phone numbers and role names

| Item / location | Assessment |
| --- | --- |
| `critical_escalation_minutes` default `30` (`app/lab/service.py:43`, `SETTINGS_DEFAULTS`) | Configurable via `SystemSetting` key `lab.critical_escalation_minutes` and `PATCH /lab/settings`; validation 1–1440. Fallback default only — PASS (not hardcoded-only). |
| Default chain (`app/lab/escalation.py:49-63`) | Level 1 timeout uses the setting; channels `["in_app","whatsapp","sms"]` and level 2 `role:admin` / `["in_app"]` are fallback defaults; custom chain persisted via `/lab/escalation-settings`. PASS with note: default chain is code fallback, not persisted until first admin save. |
| Repeat interval / unreviewed overdue (`escalation.py:20-22, 240-268, 854-946`) | Read from `SystemSetting`; default `null`; no hardcoded numeric fallback. PASS. |
| `RESEND_SECONDS = 60` (`app/lab/reports.py:27`, used at 834-836) | **Hardcoded operational timeout** for report-notice resend cooldown; not in settings. Finding **DEF-004**. |
| `_TEST_SEND_SECONDS = 60`, `_TEST_SEND_LIMIT = 5` (`app/notifications/service.py:970-971`) | **Hardcoded admin test-message rate limit**; not in settings. Finding **DEF-004**. |
| Not-reached lab-manager target (`escalation.py:562-563, 574, 592, 600, 604, 715, 743, 758-759, 778`) | Hardcodes `Role.LAB_MANAGER`, `channels_override=["in_app"]`, fallback `ordering_doctor`/`in_app`; not configurable through chain/settings. Requirement explicitly says notify lab manager, so behavior is intentional, but role/channel policy is hardcoded. Finding **DEF-004** (operational configurability). |
| `TIME_LIMIT_SECONDS = 0.05` (`app/lab/engine.py:25`) | Formula evaluator safety cap; intentionally non-configurable security guard. Stays. |
| Notification defaults (`app/notifications/catalog.py:6-17`: retry attempts 3, backoff 60s, quiet hours 21:00–07:00, claim aging [14,30,60]) | Stored/editable via `/admin/notification-settings`; defaults only. PASS. |
| No-show grace (`app/scheduling/settings.py:9`, default 30) | Stored/editable via appointment settings; default only. PASS. |
| Frontend polling (`30_000`/`60_000` ms in `CriticalResultsBanner.tsx`, `ResultQueues.tsx`, `AwaitingReviewWidget.tsx`) | UI refresh intervals, not escalation/review thresholds; stay unless product wants configurable polling. Note. |
| Hardcoded phone numbers in production covering/escalation/reports | None found in `app/lab`, `app/notifications`, `app/integrations/messaging`: provider sender numbers come from env/channel settings (`TWILIO_WHATSAPP_FROM`, `TWILIO_SMS_FROM`, `settings.sender_number`/`sender_id`), hospital phone from `hospital_profile` DB. Only synthetic demo/seed literals in `app/cli.py:94,97,105,113,121,130,138,146,156,192`, `app/demo_seed.py:240,250`, `app/pharmacy/seed.py:57` (fixtures, not runtime policy). PASS for production paths; seed fixture values masked here. |
| Role names in authorization/validation | `app/lab/access.py`, `permissions.py`, route `@auth_required` sets are policy constants (not settings); `CLINICIAN_RULES = (... "role:DOCTOR")` and allowed chain role check `(Role.ADMIN, Role.DOCTOR)` are hardcoded policy. PASS as intentional authorization policy; lab-manager not-reached target noted above. |

## Defects

### DEF-001 — No architecture/static guard test exists for the single lab-order access function

- Severity: **major**
- Steps to reproduce:
  1. Search `backend/tests/` for an architecture/source-inspection test or any reference to `can_act_for_order`.
  2. Attempt to mutate a scratch copy to replace a `can_act_for_order` check with a direct `order.doctor.user_id == user.id` comparison and run the architecture test.
- Expected: an architecture test exists and fails when a direct ownership check is reintroduced; the change note claims "covered by grep/architecture tests."
- Actual: no architecture test/static source assertion exists in `backend/tests` or elsewhere; mutation check cannot be run; functional tests would not catch this by construction. (Evidence: `evidence/step-01/architecture-test-search.txt`.)
- Suggested fix: add a static pytest (read-only source scan/AST) asserting direct ownership comparisons are limited to `app/lab/access.py`/documented allowlist and that every lab-order/result/report/alert doctor route calls `can_act_for_order`/`get_order_for`/`can_see_sensitive`; include allowlisted non-lab modules (scheduling/clinical/claims/trends) with explicit reasons. Re-run mutation check on a scratch copy then revert.

### DEF-002 — Critical-result notification templates include patient names

- Severity: **major**
- Steps to reproduce:
  1. Read `DEFAULT_TEMPLATES` entries `lab_critical_result` and `lab_critical_escalated` in `app/notifications/catalog.py`.
  2. Inspect notification rendering/context (`service.py:491-496, 498-508`) and `_deliver_recipient` (`escalation.py:428-442`).
- Expected: templates for `lab.critical_result` and `lab.critical_escalated` contain no result values, test names **or patient names**.
- Actual: both templates include `{patient_name}` and render it at runtime; `lab_critical_escalated` also includes `{doctor_name}`. No result-value/test-name placeholders were found. (Evidence: `evidence/step-01/templates-check.txt`.)
- Suggested fix: remove `{patient_name}` from these two templates (use order reference / generic wording), keep values/test names out, and add template/notification tests asserting no patient name, test name or result value appears in rendered critical external messages. Check related `lab_critical_not_reached`/`lab_results_released` templates for the same policy.

### DEF-003 — Sensitive-result scope is not enforced for unshare, resend-notice and direct review actions

- Severity: **major**
- Steps to reproduce:
  1. Share a report containing a sensitive test as the ordering doctor (requires sensitive confirmation).
  2. As a delegate on an active delegation without `include_sensitive_results`, call `POST /lab/orders/{order_id}/unshare` with a valid reason, or `POST /lab/orders/{order_id}/report/resend`, or create an unreviewed sensitive order and call `POST /lab/orders/{order_id}/review`.
  3. Compare with `share_order`/`report_for_download`/`worksheet`, which reject the same delegate via `can_act_for_order(..., "sensitive")`.
- Expected: all sensitive-scope actions (view, share, unshare, resend, review/download) require `can_act_for_order(...,"sensitive")`/`_require_sensitive_access`; admin/restricted delegates should not bypass the sensitive gate; sensitive-only orders should not be reviewable by a delegate who cannot see them.
- Actual: `unshare_order` only checks `CAO("unshare")`; `resend_notice` calls `_can_manage_order(order, actor)` with default `"share"` (not sensitive); `review_order` uses `GOF("review")`/`CAO("review")` with no sensitive check; non-sensitive delegates (and admins where role allows) can perform these actions on sensitive reports/orders. Values/test names remain masked in views, so this is an authorization/policy bypass rather than a value disclosure.
- Suggested fix: in `unshare_order`, `resend_notice` and `review_order`/covering review route, require `can_act_for_order(order, actor, "sensitive")` when the order has released sensitive items (or route through a sensitive-aware action in `can_act_for_order`); return 403/404 consistently with `share_order`/`_require_sensitive_access`; add delegate-without-sensitive/admin negative tests.

### DEF-004 — Operational timeouts and not-reached recipient policy are hardcoded rather than settings

- Severity: **minor**
- Steps to reproduce:
  1. Inspect `app/lab/reports.py:27` (`RESEND_SECONDS = 60`) and its use at `834-836`.
  2. Inspect `app/notifications/service.py:970-971` (`_TEST_SEND_SECONDS = 60`, `_TEST_SEND_LIMIT = 5`).
  3. Inspect `app/lab/escalation.py:562-604`/`715-781` where not-reached notification hardcodes `Role.LAB_MANAGER`, `["in_app"]` and fallback `ordering_doctor`/`in_app`.
- Expected: operational timers/limits and recipient policy that may vary by hospital are configurable settings (with safe defaults), not hardcoded; phone numbers should not be hardcoded in production paths.
- Actual: the report resend cooldown, admin test-message rate limit and lab-manager not-reached role/channel are hardcoded; the escalation chain itself is configurable and `critical_escalation_minutes` is a setting. No hardcoded phone numbers were found in production covering/escalation/messaging paths (only synthetic demo/seed fixtures at `app/cli.py`, `app/demo_seed.py`, `app/pharmacy/seed.py`).
- Suggested fix: move resend cooldown, test-send rate limits and not-reached recipient role/channel/fallback into validated settings/defaults; document test-send limits as safety policy if intentionally fixed; keep seed phone literals isolated to demo seed data.

### DEF-005 — Covering-doctor delegation is not applied to sensitive patient trend observations

- Severity: **minor**
- Steps to reproduce:
  1. Read `app/trends/service.py:1483-1488` (`_visible_observation`): sensitive `Observation` rows are visible only to lab roles or `observation.ordering_doctor_id == user.id`.
  2. Read `patient_trends` (`trends/service.py:1497+`) and `_patient_or_403` (uses `assert_can_view_clinical`/doctor visit relationship).
- Expected (if covering doctors should review covered patients' trends/results): sensitive observations follow the same direct delegation gate used for lab results, or the delegation scope explicitly documents that trends are excluded.
- Actual: direct old ownership comparison remains in the separate trends module; no `LabOrder`/`can_act_for_order` call, so covering delegation is ignored (fail-closed: covered sensitive trend observations stay hidden). This is outside the lab-order access function and fails closed rather than bypassing, but it is a residual ownership-pattern gap.
- Suggested fix: decide/document whether covering delegation includes trends; if yes, store/resolve the order/observation context and check active delegation with sensitive scope via `access.py`; if no, explicitly document the exclusion and add a regression test so it is intentional.

## Chat summary

- Static audit only on `test/critical-e2e`; no app, HTTP, tests or messages were run; sandbox configuration remains as in Step 0.
- All 119 ownership-pattern hits were reviewed and listed; lab-order paths use `can_act_for_order`, with explanatory exceptions for scheduling/clinical/trends/notification/display/seed code.
- Endpoint inventory covers orders, specimens, results, amendments, reports, sharing, PDFs, alerts, banner/widgets, exports and patient portal; gaps identified in DEF-003.
- Sensitive checks are enforced centrally for view/share/download/worksheet/alert/awaiting-review, but unshare/resend/review miss the sensitive-scope gate; both critical templates also include patient names.
- Defects: DEF-001 missing architecture test, DEF-002 patient-name templates, DEF-003 sensitive-scope bypass, DEF-004 hardcoded operational settings, DEF-005 trends delegation gap; full details in `docs/changes/e2e-critical/step-01.md`.
