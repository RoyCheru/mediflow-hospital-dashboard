# Lab Portal Improvement — Stage 0 Audit

Status: **Stage 0 only — audit complete, no application code, migrations or tests changed.**
Branch: `feature/lab-portal-improvement`, cut from `fix/critical-batch-1` (`e88df69`, which
includes the D-01 to D-05 safety fixes). Local `main` is far behind and `test/critical-e2e`
does not include the fix batch, so the working development tip was used as the base.

Scope reviewed: `backend/docs/MediFlow-PRD.md` (§LAB, TRD, AUD, ANL, dashboards), all
`backend/app/lab/*`, `app/trends/*`, `app/patients/*`, `app/clinical_records/*`,
`app/common/permissions.py`, audit/redaction, notifications and scheduler; the lab,
doctor, patient and admin frontend routes/components; and `docs/changes/*` plus
`docs/changes/e2e-critical/critical-e2e-report.md` and step notes. The prompt's
`docs/changes/e2e-critical/known-issues.md` does not exist in this branch; the
`critical-e2e-report.md` defect register and step notes were used instead.

Status vocabulary: **Exists** (matches the prompt, leave alone), **Partly exists** (extend
or complete existing model/endpoint/component), **Missing**, **Contradicts** (exists but
conflicts with the prompt's safety/configuration/access rules and must be fixed in its stage).

---

## 1. Inventory of existing lab screens and endpoints

### Screens

| Area | Route/component | What exists |
| --- | --- | --- |
| Lab overview | `frontend/src/routes/lab/index.tsx` | Navigation tiles for Worklist, Test catalog, Approvals (with waiting count), Lab settings (role-gated), plus a LOINC notice. No KPIs or shift summary. |
| Worklist | `frontend/src/routes/lab/worklist.tsx` | Summary cards (STAT, awaiting collection, in processing, pending verification, critical alerts); tabs Incoming Orders, Sample Processing, Verification Queue, Completed and Reports; Critical alerts view reachable from the Critical alerts card; Overdue review tab only for ADMIN/LAB_MANAGER; order modal, rejection dialog, label dialog. |
| Verification/completed/review views | `frontend/src/components/lab/ResultQueues.tsx` | `VerificationTab`, `CompletedTab` (PDF/Print/Amend/History/admin share), `CriticalAlertsView`, `OverdueReviewView`. |
| Result entry | `frontend/src/routes/lab/results.$itemId.tsx`, `frontend/src/components/lab/ResultWorkspace.tsx` | Keyboard-first draft autosave grid, live flag preview, range/critical text, “Not performed” with reason, interpretations/comments, attachments, Checks column, critical communication panel, verify/return controls. |
| Amendments | `frontend/src/routes/lab/amendments.$amendmentId.tsx`, same workspace | Existing amendment flow: start, draft, submit, communications, verify by separate senior. |
| Catalog and approvals | `frontend/src/routes/lab/catalog.tsx`, `tests.$testId.tsx`, `panels.$panelId.tsx`, `approvals.tsx`, `components/lab/TestEditor.tsx`, `StatusBadges.tsx`, `VersionsView.tsx` | Catalog filters, TAT column (routine/STAT), LOINC filters, import/export/prices, test/panel editors, approval queue, bulk seeded approval. |
| Lab settings | `frontend/src/routes/lab/settings.tsx`, `EscalationChainCard.tsx` | Verification policy, escalation chain settings, LOINC status, INR calibrations, managed units, review-overdue threshold. |
| Doctor dashboard/lab widgets | `frontend/src/routes/doctor/index.tsx`, `route.tsx`, `components/lab/CriticalResultsBanner.tsx`, `components/doctor/CoveringForPanel.tsx`, `AwaitingReviewWidget.tsx`, `LabResultsWidget.tsx`, `MonitoringDueWidget.tsx`, `HealthTrendsPanel.tsx` | Global critical banner; covering panel; awaiting-review widget; recent released-results widget; overdue monitoring widget; patient search/schedule/queue; week chart. |
| Doctor awaiting review | `frontend/src/routes/doctor/awaiting-review.tsx` | Full `AwaitingReviewWidget`. |
| Doctor consultation | `frontend/src/routes/doctor/consultations.$visitId.tsx`, `components/lab/LabOrdersPanel.tsx`, `ReleasedResults.tsx`, `LabReportReviewDialog.tsx` | Consultation notes, prescriptions, Lab orders panel with per-item state, released results (snapshot values), critical acknowledgement, Review & share dialog. |
| Doctor patient record / trends | `frontend/src/routes/doctor/patients.tsx`, `components/doctor/HealthTrendsPanel.tsx` | Patient modal with tabs **Record** and **Health trends**; timeline shows visits/prescriptions/attachments, not laboratory results; trends cards/table/chart/sparklines exist. |
| Doctor delegations/monitoring review | `frontend/src/routes/doctor/delegations.tsx`, `monitoring-panels.tsx`, `components/doctor/MonitoringReviewSection.tsx` | Create/revoke covering delegations (sensitive opt-in), list active cover; designated reviewer panel approval. |
| Patient portal | `frontend/src/routes/patient/results.tsx` | Shared official report cards (current/superseded/amended, comment, PDF) and external attachments. No pending-order stage card. |
| Admin analytics/overview/audit | `frontend/src/routes/admin/index.tsx`, `analytics.tsx`, `audit-log.tsx` | Existing admin revenue/claims/workload analytics and audit viewer; no lab KPI dashboard. |

### Backend endpoint groups

| Module | Endpoints (function names) |
| --- | --- |
| `app/lab/order_routes.py` | `create_order`, `list_orders`, `get_order`, `update_order`, `add_order_items`, `remove_order_item`, `sign_order`, `cancel_order`, `cancel_order_item`, `change_pregnancy_status`, `order_context`, `override_order`, `collect_specimen`, `receive_specimen`, `process_specimen`, `reject_specimen`, `specimen_label`, `rejection_reasons`, `worklist_summary`, `worklist_incoming`, `worklist_processing`, `link_billing`. |
| `app/lab/result_routes.py` | `get_worksheet`, `save_results`, `submit_results`, `add_attachment`, `get_attachment`, `amendment_reasons`, `list_amendments`, `start_amendment`, `result_versions`, `amendment_worksheet`, `save_amendment`, `submit_amendment`, `verify_amendment`, `cancel_amendment`, `amendment_communication`, `verify_item`, `verify_order`, `bulk_verify`, `return_results`, `record_communication`, `recent_results`, `list_critical_alerts`, `acknowledge_critical`, `worklist_verification`, `worklist_completed`. |
| `app/lab/report_routes.py` | `list_order_reports`, `latest_order_report`, `order_report_pdf`, `get_report`, `report_pdf`, `verify_report`, `share_order`, `unshare_order`, `resend_report_notice`, `my_lab_reports`, `my_lab_report_pdf`. |
| `app/lab/routes.py` | Reference data/units, catalog list/test/panel/version/diff/preview/upload/import/export/prices, approvals and bulk approval, LOINC search/status, settings, calibrations. |
| `app/lab/covering_routes.py` | Delegation list/create/revoke/candidates/covering aliases, escalation settings and admin aliases, admin closures, awaiting/overdue review, doctor review (`/lab/orders/<id>/review`, `/lab/results/<id>/review`). |
| `app/trends/routes.py` | Patient trends, monitoring due, conditions, pregnancies, clinical events, external observations, patient targets, monitoring panels/settings. |
| `app/patients/routes.py`, `app/clinical_records/routes.py`, `app/analytics/routes.py`, `app/admin/routes.py` | Patient record/timeline, visit/consultation, existing analytics and admin dashboard. |

---

## 2. Stage 0 direct questions

### 2.1 Existing stage timestamps and events

- **Order/item timestamps already present** (`app/lab/order_models.py`): `LabOrder.signed_at`,
  `cleared_at`, `cancelled_at`, `reviewed_at`; `LabOrderItem.cleared_at`, `collected_at`,
  `received_at`, `processing_at`, `results_entered_at`, `returned_at`, `verified_at`,
  `released_at`, `status_changed_at`; `Specimen.collected_at`, `received_at`,
  `processing_at`, `rejected_at`, `recollection_of`.
- **Result/amendment/report/alert timestamps** (`result_models.py`, `report_models.py`,
  `delegation_models.py`): `LabResult.performed_at`, `verified_at`, `released_at`,
  `delta_acknowledged_at`; amendment `started_at`, `submitted_at`, `verified_at`,
  `cancelled_at`; report `released_at`, `generated_at`; alert `released_at`,
  `acknowledged_at`, `last_notified_at`, `escalated_at`; append-only
  `LabCriticalAlertEscalation.notified_at`.
- **Status transitions are audited, not event-sourced**: item transitions go through
  `orders._set_item_status` (writes `lab.item_status` audit rows and timestamps), while
  specimen transitions go through `_set_specimen_status` (no duplicate event model).
  Result rows (`results._release`), amendments (`results.submit_amendment`,
  `verify_amendment`, `cancel_amendment`), alerts (`alert_lifecycle.open_critical_alert`,
  `escalation._advance_chain`) and orders (`sign_order`, `cancel_order`, etc.) write
  separate audit actions. There is **no stage-event table, no `record_stage_event`
  helper, no event idempotency key, and no complete event history for all transitions**.
- **Append-only patterns available to reuse**: `app/common/append_only.py`
  (`make_append_only`), `AuditLog`, `LabCriticalAlertEscalation`, `LabReport`,
  `LabCatalogVersion`, `AppointmentStatusHistory`; database triggers and ORM listeners.
- **Existing backfills/CLI patterns**: `flask backfill-observations` (`app/trends/service.py`),
  `flask backfill-amended-alert-chains` (`app/lab/repair.py`), `flask report-stuck-critical-amendments`
  (`app/cli.py`). None builds item stage events.
- **Existing tests for transitions**: `test_lab_orders.py`, `test_lab_results.py`,
  `test_lab_reports.py`, `test_covering_doctor_escalation.py`, `test_critical_alert_amendments.py`.
  They assert statuses, timestamps, audits and side effects but there is no event-ledger
  invariant test.

### 2.2 What populates the Checks column

Implemented in `frontend/src/components/lab/ResultWorkspace.tsx::Checks` and rendered in
each `ResultRow` `<td className="p-2 text-xs">` after the range cell:

1. `row.plausibility_override_reason` -> “Outside plausible limits, confirmed by …” text.
2. `row.delta_failed && row.delta_previous` -> delta warning with previous value/unit/date,
   change/limit, and an `Acknowledge` button when editable (or “Acknowledged by …”/“Not
   acknowledged”).
3. System interpretation text and the editable interpretation input are also rendered in
   the same Checks cell (`row.interpretation_system`, `interpretation_text`).

It is not actually empty in current code, but it has no hold model, no reason-code badges,
no out-of-range/instrument/manual hold reasons, no previous-final-value row shown when no
delta failure exists, and no separate timing/metric strip. Current delta is checked against
the last released `LabResult` row (`results._previous_released`/`_delta`), not an approved
`DeltaRule` and not the Phase 5 `Observation` timeline.

### 2.3 What Overdue review covers

- Tab visible only to `ADMIN`/`LAB_MANAGER` in `worklist.tsx`; backed by
  `GET /lab/results/overdue-review` (`covering_routes.overdue_review` ->
  `results.overdue_unreviewed_results`).
- It lists released ordinary order results whose `LabOrder.reviewed_at` is null/older than
  latest release and whose age exceeds `lab.unreviewed_overdue_minutes`. It is not a lab
  backlog overdue tracker; it is a doctor-review overdue list for managers/admins.
- Threshold comes from `LabCriticalAlertEscalation` settings (`escalation.py`,
  `UNREVIEWED_OVERDUE_KEY`); empty means the tab shows “No overdue threshold configured”.
- There is no stuck-order threshold, no TAT clock, and no overdue count on the tab.

### 2.4 Catalog TAT storage and use

- `LabTest.tat_routine_minutes` and `LabTest.tat_stat_minutes` exist as nullable positive
  integers with DB checks (`app/lab/models.py`), are serialized by
  `service.serialize_test`, edited in `TestEditor.tsx` / catalog create dialog, included
  in bulk import/export (`bulk.py`), and returned to doctors by `service.doctor_search`.
- **They are not used anywhere to calculate a target, countdown, clock, overdue state or
  worklist sorting.** There is no `expected_ready_at` on orders/items and no metric constants
  mapping start/end stages.
- The seed library currently gives all 28 seeded tests routine/STAT TAT values, and no
  `source_note` on those seed tests in `app/lab/seed_data/catalog.json`; they are draft
  catalog items until approved. Six parameters across three seeded tests also carry
  `delta_mode`/`delta_value`/`delta_window_hours` values (absolute/percent, 24–72 h windows),
  which conflicts with the Stage 2 requirement to ship no seeded delta rules.

### 2.5 Priority sorting

- `orders.incoming_orders`: sorts STAT before routine, then `signed_at` ascending.
- `orders.processing_specimens`: sorts STAT before routine, then `collected_at`.
- `results.verification_queue`: sorts critical/delta/plausibility/resubmitted first, then
  STAT, then `submitted_at`; amendments are appended and sorted by the same key.
- `results.completed`: orders by `released_at` descending; no priority sort or user sort.
- Critical alerts: `not_reached` first then `released_at`; no priority/age sort control.
- No frontend sort controls or priority-first option across all tabs.

### 2.6 Summary card click behavior

`worklist.tsx` defines five `Kpi` buttons (`stat`, `awaiting`, `in_processing`,
`verification`, `critical`) with `aria-pressed`; clicking toggles `filter`, and for cards
with `tab` switches tab. Current behavior is only partial/irregular:

- `in_processing` switches to Sample Processing and filters to `in_processing`; `stat`
  filters only the current tab / selected filter.
- `awaiting` sets `incoming` but `IncomingTab` receives only `filter === "stat"` and ignores
  `"awaiting"`; `verification` switches to Verification tab but `VerificationTab` also
  receives only `stat`.
- `critical` renders `CriticalAlertsView` but the view owns its own `open/not_reached/admin_closures`
  filter and ignores the summary filter.
- No tab counts, no URL persistence.

### 2.7 Cancel order rules

- Backend `orders.cancel_order` / `cancel_order_item`: mandatory trimmed reason of at least
  `MIN_REASON` (5) characters; `_check_cancel_rights` refuses draft (remove items instead);
  refuses items/order once any item is beyond `BEFORE_COLLECTION` (collection received/
  processing/submitted/verified); cancels unpaid invoice and audits
  `lab.order_cancelled`/`lab.item_cancelled`; rejected specimen recollection items are
  returned to `CLEARED_FOR_LAB` and can be cancelled before collection.
- Frontend worklist and `LabOrdersPanel` use `ReasonDialog` (reason field + confirm button
  in a modal), so confirmation + reason exist; worklist shows Cancel order to
  `canCancelLabOrder(role) && role !== "DOCTOR"`, while doctors cancel from the
  consultation Lab orders panel. Backend tests cover reason required and collection lock.
- No dedicated order-cancel confirmation second-step beyond the reason modal, but the
  modal meets the requirement; note role-based placement for review.

### 2.8 Label for rejected specimens, reprints and barcode

- Backend `orders.label_for` only requires `accession_id` and returns patient name,
  patient number, DOB, sex, specimen type/container, collection times and
  `barcode = accession_id`; it does not refuse rejected specimens and does not audit
  reads or reprints.
- Frontend `worklist.LabelDialog` renders a text label with patient name/number/DOB/sex,
  specimen, collection time and a bold accession number plus text `Barcode value: …`.
  **No barcode bars/QR image is generated**, so no scannable graphic exists; the code
  comment explicitly says the printer encodes it and no bars are drawn. There is no
  decode test. `OrderDialog` offers `Label` for any specimen with an `accession_id`,
  including rejected specimens; `ProcessingTab` only lists collected/received/in_processing.
  Thus rejected-specimen reprint restriction/reason/audit is **missing/contradicts**.

### 2.9 Verifier-not-entrant enforcement

- `results._performers` collects every result row `performed_by_id` plus
  `item.submitted_by_id`; `_check_verifiable` rejects the same user with
  `403 LAB_SELF_VERIFICATION` when `require_separate_verifier` is true (default `true` in
  `service.SETTINGS_DEFAULTS`). When false, self-verification is allowed only with
  `item.self_verified=true`, `lab.results_self_verified` audit and visible “Self-verified”
  markers (`ReleasedResults`, snapshots, reports, queue).
- Amendments compute `_amendment_performers` from row performers + `started_by_id` +
  `submitted_by_id` and reject the same user even if self-verification setting is relaxed;
  `worksheet.can_verify` also excludes performers/starters/submitters.
- **Verifier-not-entrant is enforced.** Stage 2 batch release must preserve this for
  single and batch paths; current `verify_items` relies on `_check_verifiable`, meaning
  batch self-entered is only blocked when the separate-verifier setting is on, which is
  looser than the prompt's “never batch-release results entered by the same user”.

---

## 3. Doctor-side screens inspected (Stage 5 baseline)

- **Dashboard** (`/doctor`): `CriticalResultsBanner` sits in the layout above every doctor
  route and lists open alerts with patient name/number/order/reference, covering label,
  escalated marker and `Acknowledge`; `CoveringForPanel` shows active delegations;
  `AwaitingReviewWidget` shows count, oldest age, optional overdue threshold, covering badge,
  sensitive locked badge, test list and flag counts; `LabResultsWidget` shows released
  order rows (tests/flags/released/covering/unacknowledged critical) from
  `GET /lab/results/recent`; `MonitoringDueWidget` shows overdue monitoring; external
  attachments panel is separate.
- **Awaiting review** (`/doctor/awaiting-review`): full list of unreviewed released
  ordinary results, oldest first; review modal accepts optional note; “Open results”
  links to the consultation hash. It has no patient/date/flagged filters, no per-row values/
  unit/reference/previous final/sparkline, and no share action.
- **Lab results widget / consultation lab section**: `LabOrdersPanel` shows each order’s
  priority/status/clearance, per-item result state, `ReleasedResults` with parameter/value/
  unit/flag/reference range/interpretation/comment/sign-off, and `Review & share` opens
  `LabReportReviewDialog` (PDF, comments, sensitive confirmation list, critical contact
  confirmation, admin reason). It does not show pending specimen/order stage tracker,
  expected times, previous final values or sparklines.
- **Patient record** (`/doctor/patients`): modal tabs are **Record** and **Health trends**;
  there is no dedicated Labs tab, no lab order tracker, no pending result section. The
  Record timeline (`patients/service.timeline`) contains visits/prescriptions/external
  attachments only, not laboratory results. Health trends has real chart/table/sparkline
  (`MiniLine`, `TrendChart`) and sensitive observation handling, but `_visible_observation`
  only admits the ordering doctor/lab roles and does not use the delegation access function.
- **Access boundary for covering doctors**: lab endpoints
  (`orders.get_order_for`, `results.*`, `reports.*`) use `can_act_for_order`, but
  consultation read routes (`clinical_records/routes._assert_read`), patient/trends
  (`common/permissions.assert_can_view_clinical`, `trends._patient_or_403`) use direct
  doctor ownership/relationship checks. The e2e notes already record the covering-doctor
  consultation UI dead-end. This must be decided before Stage 5 to avoid changing a
  delegation/clinical access rule without approval.
- **Share flow**: `reports.share_order/unshare_order/resend_notice` enforce sensitive
  scope, explicit sensitive IDs, critical contact confirmation and admin reason; however
  `share_order`/`unshare_order` do not check `order.reviewed_at`. `docs/changes/e2e-critical/step-09.md`
  (DEF-001) records that review currently does not gate sharing, contrary to the intended
  “review gates only patient sharing” design; the prompt also says “Reviewing blocks
  nothing except sharing.” This is a sharing-rule change requiring explicit confirmation.

---

## 4. Gap matrix by stage

### Stage 1 — Stage events and priority

| Item | Status | Evidence / action |
| --- | --- | --- |
| `LabOrderItemEvent` append-only event ledger | **Missing** | No model/table/helper exists. Reuse `make_append_only`; add migration + model with required fields/indexes/append-only guards. |
| Priority + `expected_ready_at` | **Partly exists** | `LabOrder.priority` (`routine`/`stat`) and `Clearance.OVERRIDE` exist; no `expected_ready_at` on order/item. Map existing priority/override semantics without altering override rules; add nullable expected time only if required. |
| TAT targets / metric definitions constants | **Partly exists** | Catalog `tat_routine_minutes`/`tat_stat_minutes` exist in `LabTest` and UI; no constants module mapping metric start/end stage, no runtime target/clock. Seeded TAT values lack source note and need the empty/draft decision. |
| One `record_stage_event` helper at every transition + architecture test | **Missing** | `_set_item_status` centralizes item status and stamps timestamps, `_set_specimen_status` handles specimens; result/amendment/alert/report/review transitions write direct fields and separate audits. No stage event helper or architecture guard. Route all transitions through it in same transaction; list call sites. |
| Backfill command `flask backfill-lab-events` (dry-run, idempotent, incomplete count) | **Missing** | Existing backfill commands cover observations/alert chains, not stage events. Build from audit + status timestamps; never guess unknown times. |
| TAT duration function with rework/missing stages/unknown + DST | **Missing** | No metric/TAT calculator; recollection chain exists only via `Specimen.recollection_of` and can be used for rework. Use hospital timezone utilities (`hospital_tz`, `as_utc`). |
| Tests: one event/transition, duplicates, rollback, rejection/recollection, amendments, append-only, backfill, TAT edges, architecture, Postgres sweep, regression | **Missing / partly existing regression** | Existing lab/critical/covering tests provide regression base; no stage-event tests. Add new tests and migration round-trip/Postgres coverage. |

### Stage 2 — Verification queue, holds, delta rules, result entry

| Item | Status | Evidence / action |
| --- | --- | --- |
| `VerificationHold` + append-only resolutions (critical/delta/out_of_range/instrument_flag/manual/existing reasons) | **Missing** | No hold model. Existing result fields `delta_failed`, `delta_previous`, `delta_acknowledged_*`, `plausibility_override_*`, `return_count/reason` are partial signals, not hold history/resolutions. Add model + append-only resolution history and link existing flags/reasons. |
| `DeltaRule` draft/approved/version/immutability/reviewer workflow; no seeded rules | **Missing / partly contradicts** | No `DeltaRule` table or admin UI/API. Existing ad-hoc delta config lives on `LabParameter` (`delta_mode/value/window_hours`) and is included in catalog approval snapshots; six parameters across three seed tests carry values, and no approved-rule lifecycle exists. Add versioned `DeltaRule`, reviewer rule matching trend panels, seed none; migrate/quarantine legacy parameter delta values per open decision. |
| Result entry previous final value/date from Phase 5 observation; delta warning in Checks | **Partly exists / contradicts** | Checks shows delta against last released `LabResult` only when it fails; no prior final observation lookup/display, no Phase 5 `Observation` source filtering (`final` only, same unit, sensitive masking), no unit-mismatch suppression, no “no delta check” quiet state. Existing delta ack-before-submit must be reconciled with hold-never-blocks-entry rule. |
| Timing strip (collected, received, time in lab, TAT target only if configured) | **Missing** | Worksheet header (`ResultWorkspace`) shows patient/sex/age/specimen/ordering doctor and item/order badges; no timestamps strip or target. |
| Reference-range band label (sex/age band where catalog has several) | **Partly exists** | `rangeText` displays range text, pregnancy condition and critical limits; no explicit sex/age band label from `range_applied`. Add label without changing range engine. |
| Sticky action bar, Submit and open next, persistent two identifiers | **Missing / partly exists** | Submit is bottom-only in `ResultWorkspace`; no sticky bar or next-item flow. Patient name+number and sex/age are in the header; ensure two identifiers on the sticky bar and every entry screen. |
| Verification queue reason badges (critical/delta/abnormal/instrument/manual) | **Partly exists** | `ResultQueues.FlagBadges` shows Critical/Delta/Plausibility/Resubmitted/Abnormal/No flags; no hold reason codes (instrument/manual/etc.) or per-hold badges. |
| Queue sort + “Waiting for verification” threshold setting + Needs review/Clean tabs | **Partly exists / missing** | Queue sorts with critical/delta/plausibility/resubmitted/STAT/submitted time; header says “Since entry”; no configurable waiting warning setting and no two tabs. Add queue sections/badges while preserving sensitive masking. |
| Batch release server re-check, per-item isolation, refused critical/self/amendment/out-of-scope-sensitive | **Partly exists / contradicts** | `result_routes.bulk_verify` + `results.verify_items` exist but are all-or-nothing in one transaction, `require_unflagged` refuses any flagged item globally, `_check_verifiable` only rejects self-entered when the separate-verifier setting is on, no per-item outcomes, no second confirm threshold. Rebuild last with per-item transaction reusing single-release path; preserve critical communication, self-verifier, amendment and sensitive rules. |
| No autoverification; audit hold/resolution/batch/refusal/rule lifecycle; sensitive comments/interpretations | **Partly exists** | Existing release is human-only; audit sanitizer omits sensitive values; hold/rule audits and per-item batch refusal audits are missing. |
| Tests (holds, rules, delta boundary/window/unit/prior status, batch isolation, authorization, audit, accessibility, regressions) | **Missing / partly exists** | Existing tests cover basic delta/plausibility/separation/bulk-verify and critical/amendment/delegation regression; no DeltaRule/VerificationHold/batch isolation/performance/axe tests. |

### Stage 3 — Worklist refinements and safety fixes

| Item | Status | Evidence / action |
| --- | --- | --- |
| Counts on every tab | **Missing** | Summary endpoint returns five aggregate counts only; no per-tab counts or Overdue count in `worklist.tsx`/`ResultQueues.tsx`. |
| Summary cards as filters | **Partly exists** | Five buttons toggle `filter`/tab, but awaiting/verification filters are not passed to tab components and critical tab ignores selected filter; no URL parameters. Complete consistent filter/tab behavior. |
| TAT clock (time left/over) when target configured, hidden when empty | **Missing** | Catalog TAT not propagated to worklist responses; no `expected_ready_at`/clock component. |
| Separate Blocked (billing) filter; keep uncleared out of actionable awaiting count | **Missing** | `worklist_summary` counts all `awaiting_collection` specimens regardless of clearance; incoming renders locked orders mixed in list with lock reason. Add filter and count separation. |
| Stuck-order threshold setting and surfacing to ordering doctor and reception (STAT recollection / billing blocked) | **Missing** | Only `unreviewed_overdue_minutes` exists; no stuck threshold, no doctor/reception pending stuck list or labels. |
| Label ordering doctor on every card (“Ordered by”) | **Partly exists** | Incoming card shows ordering doctor inline; processing/completed/verification tables omit it; order modal has Ordered by detail. Add consistently. |
| Filters persist in URL | **Missing** | Worklist uses local `useState` only; no route search params. |
| Barcode/accession scan input jumps to item | **Missing** | No scan/search input or accession lookup handler in worklist (`specimen_label` exists only for label). |
| Priority-first sorting across worklist | **Partly exists** | Incoming/processing/verification have priority or critical-first sorts; completed is release-time only; no shared sort control. |
| Performance 2,000 open items under 1s, indexes/tests | **Missing / risk** | No 2k performance test; `incoming_orders` has no limit and serializes all orders/items/specimens; `processing_specimens` limit 500; `completed` limit 200; queries have per-item/row serialization work. Add indexes, bounded/paginated/selective queries and benchmark. |
| Two identifiers at collection, label and result entry | **Partly exists** | Label: name+number+DOB+sex; result header: name+number+sex+age; incoming collection card: name+number but no DOB/age/sex. Add missing identifiers without leaking sensitive info. |
| Cancel order/items reason + confirmation + blocked after collection | **Exists** | Backend/tests enforce reason and collection lock; `ReasonDialog` and `LabOrdersPanel` provide reason modal; worklist cancel hidden for doctors (doctors cancel in LabOrdersPanel). Add regression coverage only if needed. |
| Label reprint for rejected specimen blocked or reason+audit | **Contradicts / missing** | `label_for` allows any accession, UI can label rejected specimen from order modal, no audit/reprint counter. Add status rule with reason/audit as chosen by safety decision. |
| Printed label barcode is scannable graphic and decodes to accession | **Missing** | `LabelDialog` prints text accession + `Barcode value:` only; no bars/QR or decode test. Implement generated barcode/QR graphic with decode test. |
| Catalog Status one primary badge + count; compact rows; no horizontal scroll at 1280px | **Missing / partly exists** | `StatusBadges` stacks workflow/range/price/LOINC/sensitive/seed badges and catalog table has overflow wrapper; no compact row/1280 test. TAT column is now populated in code. |
| Accessibility: axe on worklist/queue/order modal/result entry/catalog; dark contrast; text/icon status | **Partly exists / missing evidence** | Many `aria-label`/`role=tab`/`aria-pressed` exist and statuses use text + tone; no axe-core dependency or axe tests and no dark-theme/narrow tests. Run axe, fix contrast/roles, add automated checks. |

### Stage 4 — Overview KPIs

| Item | Status | Evidence / action |
| --- | --- | --- |
| Lab manager/admin KPI landing dashboard (times p50/p90, rejection rate, amended count, critical states, volume, open stages, longest waiting; filters; definitions; table views; CSV) | **Missing** | `/lab` is navigation tiles + LOINC notice only; no lab KPI API/model/chart/table/export. Existing `admin/analytics` is revenue/claims/workload only; reuse chart/theme components and keep admin analytics intact. |
| Technician “my shift” summary (waiting by stage, STAT, critical, oldest wait) + tiles | **Missing** | `/lab` has no KPI/role-specific summary; technicians see only nav tiles. |
| Target settings per KPI, empty by default; text/icon within/outside; no default values | **Missing** | No lab KPI settings keys/tables/UI; use `SystemSetting` pattern and keep targets unset/empty. |
| `LabKpiDaily` roll-up + idempotent scheduled job + rebuild command + histogram/percentile support | **Missing** | No model/table/job; scheduler exists in `app/tasks/celery_app.py` (add job there) and append-only/backfill patterns exist. Store raw durations or histogram buckets; never average percentiles. |
| Sensitive exclusion, performance (<1s 12 months), authorization, export content, accessibility tests | **Missing** | No lab KPI surface/tests. Ensure sensitive names excluded from KPI breakdowns/exports, staff/doctor role matrix, narrow/theme/axe tests. Link to existing billing analytics without duplicating revenue logic. |

### Stage 5 — Doctor-side results experience

| Item | Status | Evidence / action |
| --- | --- | --- |
| Critical results pinned first, linking existing alert flow (no duplicate logic) | **Partly exists** | `CriticalResultsBanner` is global/top and links/aacknowledges via existing alert flow; dashboard `LabResultsWidget` and `AwaitingReviewWidget` sort by released/age and show critical badges/counts but do not pin critical rows first. Pin within existing widgets/list without duplicating alert logic. |
| Awaiting review list: oldest first, age counter, configurable overdue badge, patient/date/flagged filters | **Partly exists / performance failure** | `unreviewed_results` + `AwaitingReviewWidget` implement oldest-first, age, optional overdue threshold and full page; no patient/date/flagged filters. Step 10 measured 2.49–4.45s at 300 results (688 queries) and UI 4–11s; must optimize to <1s at 300/1,000 and fix N+1. |
| Per-row value/unit/flag/range, previous final value/date, sparkline; sensitive lock | **Partly exists** | Awaiting rows show patient/order/tests/flag-group counts/age/owner/cover; released rows in consultation show snapshot values/units/flags/ranges, but no previous final, sparkline or row-level value in awaiting list. `GET /patients/<id>/trends` provides final series and `MiniLine` is reusable; ensure sensitive observations hidden unless in scope. |
| Review optional note + Share with patient through existing gates (critical contact, sensitive, admin reason) | **Partly exists / share-review conflict** | Review modal + note and `LabReportReviewDialog` share gates exist; no share action on awaiting list; share/unshare currently do not require doctor review. Resolve review-gates-sharing conflict before changing sharing rule. |
| Specimen/order tracker (ordered→billing cleared→collected→received→in progress→verified→released; rejected reason category + recollection requested; no values pre-release) on order page, patient record, consultation; reception stage/time only | **Missing / partly exists** | Order/visit `LabOrdersPanel` shows current statuses and rejected/recollection labels in lab worklist/order modal; no event-based tracker, no stage timeline/expected time, no tracker on patient record/consultation/doctor pending list, no reception tracker view. Pre-release values are hidden by order serializer/workspace rules and must remain so. |
| Stuck items (waiting STAT recollection / billing-blocked past threshold) in doctor pending list | **Missing** | No setting or doctor/reception pending stuck query/view; only lab worklist locked warning and rejection label. |
| Covering doctors see covered items labelled “covering for Dr X” through single access; sensitive locked unless delegation includes | **Partly exists / blocking decision** | Lab endpoints and widgets use `can_act_for_order` and labels; `CoveringForPanel`, awaiting/lab/alerts serialize `covering_for`. But consultation read/patient record/trends use direct doctor ownership/relationship; covered doctor cannot open consultation UI or patient trends; sensitive observations/trends do not evaluate delegation. Need decision on scope of covered clinical read access. |
| Narrow viewport, keyboard operability, status text/icon, axe clean, both themes | **Partly exists / missing evidence** | Responsive utility classes and many aria controls exist; no axe dependency/tests, no dedicated narrow/keyboard/theme test evidence for these doctor flows. Add tests and fix findings. |
| Tests: ordering/counts, sparkline data matches trends, sensitive locks, delegation boundaries, 300/1,000 perf, tracker normal/rejected/blocked/cancelled, review/share unchanged, auth matrix, dashboard/critical regression | **Partly exists / missing** | Existing tests cover awaiting review/delegation/access, critical alerts, trends, reports/share; missing filters, sparkline, performance, tracker, reception/stuck, axe/narrow tests. Preserve critical/amendment/delegation sharing tests. |

### Stage 6 — Patient pending-result card (conditional; only if requested)

| Item | Status | Evidence / action |
| --- | --- | --- |
| Per shared-or-pending order item stage + optional expected time; no values/test detail before doctor shares; no sensitive names; existing sharing rules | **Missing (portal exists)** | Patient portal `/patient/results` exists and lists shared reports/external attachments; no pending-order card/tracker or stage endpoint for patient. Implement only if requested; never show values or sensitive names before sharing. |

---

## 5. Open decisions for review (stop before implementation)

1. **TAT metric definitions per priority** — define start/end stages for each metric
   (e.g. collected→verified, received→verified, verified→released,
   verified→critical-acknowledged) in one constants module and display labels; confirm
   required metrics and whether catalog test TAT is configured in minutes or another unit.
2. **Who may write interpretive comments; who reviews/approves delta rules** — lab roles
   that may edit interpretations/comments; reviewer rule for `DeltaRule` (use designated
   clinical reviewer from trends settings, admin typed confirmation fallback, or another
   named role). No reviewer/approval behavior should be invented.
3. **Batch release second confirmation** — whether a second confirmation is required above
   a configurable batch size, and the setting name/empty default (no invented size).
4. **Sex required on lab orders** — whether order signing must refuse an unknown/missing
   patient sex, or continue allowing it with “awaiting inputs”/no matching sex-specific
   range.
5. **Stuck-order thresholds and recipients** — which thresholds (STAT recollection,
   billing-blocked, other stages), whether empty by default, and exactly which ordering
   doctor/reception/lab roles get notified; no default minutes.
6. **Covering-doctor clinical access boundary (Stage 5)** — current `can_act_for_order`
   works for lab endpoints/widgets but consultation, patient record and trends use direct
   doctor ownership. Confirm whether to build dedicated covered-result views or extend
   read-only delegation access to those screens (and whether sensitive observations follow
   `include_sensitive_results`). Changing this touches delegation/clinical access rules.
7. **Review gates sharing (Stage 5 conflict)** — prompt says “Reviewing blocks nothing
   except sharing”; current `share_order`/`unshare_order` do not check `reviewed_at`, and
   e2e Step 09 DEF-001 records this as expected-to-gate share. Confirm exact rule
   (`reviewed_at >= latest release` required for share? does unshare/resend also require
   review? treatment of delegates/admin on behalf/amendment auto-share) before changing a
   sharing rule.
8. **Legacy delta values vs new `DeltaRule`** — six parameters in three seeded catalog
   tests have ad-hoc delta mode/value/window values; Stage 2 requires `DeltaRule` and
   “seed no rules”. Confirm whether legacy catalog delta config is migrated to DRAFT
   DeltaRule rows with source notes or removed/ignored, and whether existing approved
   catalog snapshots lose/retain the legacy fields for reporting compatibility.
9. **Existing controlled defaults** — `critical_escalation_minutes=30` (and its default
   escalation chain) is existing critical-alert behavior to preserve because the prompt
   forbids changing critical-alert/escalation rules; `unreviewed_overdue_minutes` is already
   an optional setting (empty means no badge). Confirm these remain unchanged while all new
   thresholds/targets ship empty/unset.
10. **Existing seeded TAT values** — all 28 seeded tests have routine/STAT TAT numbers with
    no `source_note` in `catalog.json`; confirm clearing them to empty or retaining them
    only as unapproved DRAFT with a source note before they can become usable targets.
11. **Patient pending-result card (Stage 6)** — portal exists but no pending card; confirm
    whether Stage 6 is requested after Stage 5, and whether pending stages for shared vs
    unshared orders follow the sharing gate.

---

## 6. Architecture and safety guardrails checked

- Single lab order access function: `app/lab/access.py::can_act_for_order` (plus
  `delegation_acting_for`, `active_delegation(s)_for_*`, `delegation_audit_context`,
  `audit_sensitive_delegated_view`); route classification guard in
  `tests/test_architecture_guards.py::test_lab_routes_have_explicit_named_access_actions`.
  All new endpoints must use this function; do not add `order.doctor.user_id` checks.
- Audit payload sanitizer: `app/common/audit.py::record_audit` ->
  `app/audit/redaction.py::sanitize_for_write`; read redaction in
  `app/audit/service.py::serialize_audit`; new audit/events must carry identifiers, state
  transitions and metadata only for sensitive lab items (no values/test names/analytes/
  comments).
- Sensitive-result masking: `orders.can_see_sensitive(order,user)` /
  `can_act_for_order(...,"sensitive")`, `results.serialize_alert`/`clinician_view`,
  `reports.report_for_download`/`share_order`, `trends._visible_observation`; new lists,
  queues, trackers, KPIs, exports, notifications, audit rows and comments must follow it.
- Critical communication gate, critical alert chain, delegation and sharing flows:
  existing tests in `test_lab_results.py`, `test_lab_reports.py`,
  `test_covering_doctor_escalation.py`, `test_sensitive_scope_policy.py`,
  `test_critical_alert_amendments.py` must remain green; no rule changes without the
  open-decision confirmation above.
- String-length safety: `app/common/string_limits.py` hooks all `String(length)` columns;
  `tests/test_string_length_contract.py` sweeps model columns/literals. Every new string
  column gets an explicit length or `TEXT`, constants module values fit, and Postgres
  migration round-trip tests are required.
- Scheduler: `app/tasks/celery_app.py` beat schedule and `app/tasks/lab.py`; notifications
  through `app.notifications.service.notify` (console/sandbox in tests; no real messages).
- Existing `docs/changes/e2e-critical` fixes D-01–D-05 are in the base; the new feature
  branch must not regress their tests, and no unrelated dirty workspace files were touched.

---

## 7. Stage 0 conclusion

No application code, migration, fixture, UI or test was changed in Stage 0. The audit and
change-note baseline are committed on `feature/lab-portal-improvement`. **Stopping here
for review of this audit and the open decisions before Stage 1.** Stage 1 will not start
until go-ahead.
