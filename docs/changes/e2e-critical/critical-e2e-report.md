# MediFlow critical-result E2E — final report

Date: 2026-12-21. Branch: `test/critical-e2e`. Scope: synthesis of the Step 0–14
E2E programme and the build-spec 11-point delivery check
(`docs/changes/covering-doctor-escalation.md`). No product defects were fixed
and nothing was merged; this report is evidence only.

Sources read: all `docs/changes/e2e-critical/step-*.md` present in the repo
(`step-00.md` through `step-10.md`, `step-12.md` through `step-14.md`), the
`env.md` environment notes, and the referenced evidence files. **No
`step-11.md` or `evidence/step-11/` exists in the repository**; the numbering
jumps from 10 to 12. All test data and accounts were synthetic; notification
delivery used the console/sandbox adapter only, and no real WhatsApp/SMS/email
messages were sent.

## 1. Summary table by step

Counts are check outcomes from each step's `Checks` table. Step 1 and Step 12
have no `Checks` table: Step 1 counts its 18 row-level findings across the six
static-audit sections (12 PASS / 5 FAIL / 1 BLOCKED); Step 12 counts its five
verification sections (matrix, IDOR, privilege escalation = PASS; audit
completeness and application-log scan = FAIL). Rows containing both a pass and
a fail/partial finding are counted as FAIL.

| Step | Focus | PASS | FAIL | BLOCKED | Key result |
| --- | --- | ---: | ---: | ---: | --- |
| 0 | Environment, isolation, sandbox, clock, fixtures | 13 | 2 | 1 | Environment up and console-only; PR read blocked (`gh` unavailable); upgraded DB missing new rules/templates and staff consent model (DEF-001, DEF-002). |
| 1 | Static ownership/access/security audit | 12 | 5 | 1 | Own-pattern grep and sensitive enforcement audited; no architecture guard test (DEF-001), patient names in templates, sensitive unshare/resend/review bypass, hardcoded ops timers, trends delegation gap. |
| 2 | Existing critical-alert flow (C2/Dr A) | 11 | 3 | 0 | Release/communication/banner/ack/quiet-hours PASS; duplicate hook not idempotent, missing “When” field, 404/200 vs 403 status, retry re-sends SENT delivery. |
| 3 | Covering-doctor delegation (Dr A→Dr B) | 13 | 5 | 0 | Delegation lifecycle, notifications, boundary/expiry, revocation, admin/head create PASS; covered UI dead-end, scheduled panel absent, before-window status contract, download audit gap. |
| 4 | Sensitive results (C3) | 6 | 4 | 0 | Hidden/flag-on/audit majority PASS; sensitive orders in recent/widget, targeted-ack bypass, scope bypasses, cross-patient notices, admin audit raw-value leak. |
| 5 | Escalation chain with clock control | 16 | 1 | 0 | Exact timeouts, validation, warning, dynamic timeout, skips, quiet-hours, delegate co-notification PASS; delegated reassignment resets timer (10 min delay). |
| 6 | Failure handling, outage, repeats, latency | 12 | 1 | 0 | No-phone/provider failures, retries, not_reached, repeats, queue columns/filter, outage latency PASS; raw provider error exposure/sanitisation FAIL. |
| 7 | Acknowledgement rules | 9 | 6 | 0 | Notes off/on, XSS escaping, concurrency, ack-after-L2, admin closure note/audit PASS; note-length, clinical-lead closure review, closure flag, Dr C status, delegate queue visibility, lab-manager communications FAIL. |
| 8 | Amended critical results (C4) | 8 | 3 | 0 | Amendment gate, linked alert creation, double-submit, trends, value-free notices PASS; new alert L1 notification missing, critical→normal 500, broadcast to all doctors. |
| 9 | Sharing with patient (C2) | 9 | 1 | 0 | Contact confirmation gate, patient visibility, delegate/admin share audit, unshare/reshare, no critical alert to patient PASS; review state does not gate sharing; stale notification after unshare (minor). |
| 10 | Results awaiting review | 6 | 1 | 0 | Ordering/covering/sensitive filtering, review audit, overdue threshold, no escalation PASS; 300-result API/UI exceeds 1 s target (2.49–4.45 s API, 4–11 s UI). |
| 11 | *(not present)* | — | — | — | **Missing report and evidence directory**; no checks can be summarised for Step 11. |
| 12 | Authorization, IDOR, privilege escalation, audit, log scan | 3 | 2 | 0 | Matrix 525/525, IDOR 106/106, privilege 31/31 PASS; audit completeness FAIL (6 gaps), log scan FAIL (61 hit lines). |
| 13 | Existing data and defaults / migration rollback | 3 | 2 | 0 | Default fallback, migration execution/rollback, timing PASS; migrated pre-escalated alerts misrepresented/re-escalated with duplicate notices; rollback is destructive. |
| 14 | Regression and test quality | 11 | 0 | 0 | 724 backend tests/65 files (712 passed, 12 skipped, 0 failed with one env-isolated rerun), 17 frontend files/74 tests, smoke, 5/5 mutation checks; 56 spec-vs-suite gaps listed. |
| **Total** | | **132** | **36** | **2** | 170 counted check/finding items (Step 11 absent). |

## 2. Merged defect list (sorted by severity, duplicates combined)

`Blocker` is marked for every defect that could let a critical result go unseen
or unacknowledged by an appropriate clinician, expose a sensitive result, or
otherwise breach patient/credential confidentiality in the same critical-result
path. Duplicate reports are combined with all source references.

### Critical

| ID | Severity | Blocker | Defect (combined source) | Impact / evidence |
| --- | --- | --- | --- | --- |
| D-01 | Critical/major | **YES** — breaks critical-result amendment safety workflow; alert escalates on stale state | **Critical→normal amendment of an open alert returns HTTP 500** (`Step 08 DEF-002`). `closed_amended_no_longer_critical` (34 chars) exceeds `lab_critical_alert_escalations.outcome VARCHAR(32)`; transaction rolls back. | Amendment stays submitted, old alert stays open/escalates L2/L3, banner remains, closure audit/notifications missing, normal result not captured in trends. `step-08/scenario2-critical-to-normal-part2.json`, `ui-s2-banner-after.json/png`. |

### Major

| ID | Severity | Blocker | Defect (combined source) | Impact / evidence |
| --- | --- | --- | --- | --- |
| D-02 | Major | **YES** — critical result goes unseen by ordering doctor/delegate | **New amended critical alerts never start the level-1 notification chain** (`Step 08 DEF-001`). `verify_amendment` creates linked alert but never calls `_notify_critical`/`start_alert_chain`. | New alert left `delivery_state=pending`, empty history, zero notifications in critical→critical, normal→critical and delegation scenarios; next job starts at level 2 and skips L1. `step-08/scenario1,3,4,6`. |
| D-03 | Major | **YES** — sensitive alert can be stopped by unauthorized delegate / audit gap | **Sensitive alert acknowledgement gaps** (`Step 04 DEF-002` + `Step 12 DEF-005`). A delegate without sensitive scope can acknowledge a sensitive alert targeted by `user:` rule and stop escalation (audit `on_behalf_of` set but `delegation_id=null`); a sensitive-scope delegate ack returns sensitive test name with 0 new `lab.sensitive_result_view` audit rows. | Ordering doctor may never see the result; delegate acts on hidden sensitive alert; sensitive response not audited. `step-04/phase1-alert-cases.json`, `step-12/sensitive-view-audit.json`. |
| D-04 | Major | **YES** — sensitive-scope policy bypass; unreviewed sensitive order can be marked reviewed | **Sensitive-scope gates bypassed for unshare, resend-notice and direct review** (`Step 01 DEF-003` + `Step 04 DEF-003`). Admin or no-scope delegate can unshare an active sensitive share, resend the notice, and mark a sensitive order reviewed while values stay masked. | Sensitive report actions allowed outside sensitive scope; review can remove order from awaiting review without a scoped clinician seeing it. `step-04/phase1-sharing-bypass.json`, `step-01` §4. |
| D-05 | Major | **YES** — raw sensitive result exposure | **Admin audit log API/UI exposes raw sensitive result values, test name and analyte** (`Step 04 DEF-005`). `lab.results_released`/`results_submitted` audit `after` includes `1.9`, `E2E SENSITIVE TEST`, `Potassium`; admin audit modal renders raw JSON. | Direct sensitive-value/name disclosure to admin viewers despite masked order/PDF. `step-04/leaksValue`, `admin-audit-sensitive-leak.png`. |
| D-06 | Major | **YES** — sensitive order metadata exposed without sensitive scope | **Sensitive orders remain visible in no-scope delegate's recent-results API and dashboard Lab results widget** (`Step 04 DEF-001`). Awaiting-review/PDF exclude correctly, but `/lab/results/recent` returns `Restricted test` orders and widget renders cards. | Sensitive order/patient/report metadata exposed despite explicit exclusion requirement; no result value/test name in this path. `step-04/locked-dr-b-dashboard.json/png`. |
| D-07 | Major | **YES** — cross-patient sensitive-result-adjacent confidentiality leak | **C3 report-share and payment notifications delivered to unrelated patient C1** (`Step 04 DEF-004`). `lab.report_shared`/`payment.receipt` role-wide `Role.PATIENT` resolution adds unrelated active patients. | C1 sees C3 patient name/order/report existence/payment receipt; no result value/test name; C3 portal report list remains hidden. `step-04/patient-notification-leak.json`. |
| D-08 | Major | **YES** — patient/order amendment metadata broadcast to unrelated doctors | **`lab.report_amended` broadcast to every active doctor, including unrelated Dr C/Dr E** (`Step 08 DEF-003`). `notify_amended` omits explicit recipients and rule is `recipient_roles:[DOCTOR]`. | Five active doctors received C4 amended-notice; value-free but leaks patient name/order reference/amendment existence. `step-08/scenario6-delegation-amendment.json`. |
| D-09 | Major | **YES** — escalation delayed beyond configured timeout | **Delegated-alert reassignment resets `last_notified_at`/level clock, delaying next escalation** (`Step 05 DEF-001`). `reassign_pending_alerts_for_delegation` sets level 1 and `last_notified_at=now`. | Diagnostic `covering_doctor` chain: release 15:00, delegation ends 15:10, original 15:15 deadline does not escalate; L2 fires 15:25 (10-minute delay). Exact Step 5 `ordering_doctor` chain G1 preserved timer. `step-05/scenario-g2`. |
| D-10 | Major | **YES** — covering clinician cannot open covered results/review/share UI | **Covered orders/results/share UI unreachable for covering doctor** (`Step 03 DEF-003`). UI links go to `/doctor/consultations/$visitId`, which requires clinical-visit access and returns 403; covered API works, dashboard/banner/awaiting-review partially work. | Covering doctor cannot open result values/PDF, acknowledgement/released-results panel, or `LabReportReviewDialog`; only API path works. `step-03/consult-route-error.txt`, `during-window-ui.json`. |
| D-11 | Major | **YES** — clinically unreviewed critical result shared to patient | **Doctor review state does not gate patient sharing** (`Step 09 DEF-001`). `share_order`/`unshare_order` and review dialog never check `order.reviewed_at`; share/unshare/reshare all returned 200 while unreviewed. | Unreviewed critical result can be shared with patient before clinician review; release/trends/billing correctly remain ungated. `step-09/scenario7-review-trends-billing.json`. |
| D-12 | Major | **YES** — security/credential/phone exposure | **Provider webhook error stored/returned unredacted; escalation history/audit lacks sanitised failure reason** (`Step 06 DEF-001`). `update_delivery_status` stores raw `last_error`; admin deliveries API returns raw synthetic phone-like/token-like values; `integration.failure` also uses raw error. | Provider token/phone exposure in admin API/DB; history only says “External delivery failed” without sanitised reason. `step-06/defect-provider-error-redaction.json`. |
| D-13 | Major | No | **Duplicate release hook is not idempotent** (`Step 02 DEF-001`). Repeated `_notify_critical`/`start_alert_chain` resets level and treats deduped notification as failure. | Duplicate call escalates immediately to L2/L3 and marks `not_reached`; one `lab.critical_result` notification remains; duplicate escalation/not-reached rows/notices created. `step-02/duplicate-hook.json`. |
| D-14 | Major | No | **Communication UI lacks a “When” field; API accepts omitted `notified_at`** (`Step 02 DEF-002`). UI has Who/role/How/read-back only; backend defaults missing time to server `utcnow()`. | Actual notification time cannot be reliably captured; missing field returns 201 instead of 422. `step-02/communication-and-release.json`, `ui-result-workspace.json`. |
| D-15 | Major | No | **Staff accounts have no WhatsApp/SMS consent representation** (`Step 00 DEF-002`). No staff consent columns/table/API; consent records only for patients; staff external delivery is phone/rule-gated. | Compliance/consent gap; staff external WhatsApp/SMS cannot be preference-checked. `step-00/data-inventory.txt`. |
| D-16 | Major | No | **Upgraded pre-existing databases do not receive new notification rules/templates** (`Step 00 DEF-001`; remains noted in `Step 13`). Upgraded DB had 0 new rules/templates vs fresh 5 rules/20 templates; runtime fallback works but admin cannot list/update these events. | Notification settings management incomplete on upgraded installs; `PATCH /admin/notification-rules/<event>` 404. `step-00/data-inventory.txt`, `step-13` Notes. |
| D-17 | Major | No | **Pre-existing escalated alerts get default level 1/delivered and are re-escalated with duplicate notifications on first job run** (`Step 13 DEF-001`). Migration does not backfill `current_level`/recipient/timer/history from legacy `escalated_at`/`escalated_to`. | Queue shows contradictory `Level 1 Delivered` + old `Escalated`; first new job escalated 2, overwrote escalation time, added history/audit and duplicate `lab.critical_escalated` notifications (2→4). `step-13/pre-alert-job-first-run.json`. |
| D-18 | Major | No | **No architecture/static guard test exists for the single `can_act_for_order` access path** (`Step 01 DEF-001`; `Step 14` gap list). | The spec's grep/architecture-test claim is unfulfilled; direct ownership regression would not fail tests. `step-01/architecture-test-search.txt`, `step-14/spec-gap-analysis.md`. |
| D-19 | Major | No | **Critical and amended notification templates include patient names** (`Step 01 DEF-002`; observed in Steps 2, 5, 8, 12). `lab_critical_result`, `lab_critical_escalated`, `lab_critical_not_reached` and `lab_report_amended` render `{patient_name}`. | Patient identity exposed in staff notifications/console logs; no result value/test name. `step-01/templates-check.txt`, `step-12/log-scan-hits.json` (60 patient-name hit lines). |
| D-20 | Major | No | **Clinical lead/department head cannot review admin closures** (`Step 07 DEF-002` + `Step 12 DEF-006`). Doctor head gets 200 but list omits new admin closures due `_can_access_alert` filtering; UI redirects doctor away from `/lab/worklist` and hides Admin closures. | Dual oversight by clinical leads unavailable; admin/lab-manager review works. `step-07/ui-notes-admin-closures.json`, `step-12/matrix-results.json`. |
| D-21 | Major | No | **Delegate-acknowledged alerts disappear from Critical Alerts UI queue; “on behalf of” not visible in queue** (`Step 07 DEF-005`). Open/not-reached/admin-closures filters omit delegate (non-admin) acknowledgement; API `include_acknowledged=1` has correct identities. | Current queue UI cannot review delegated acknowledgements even though API/audit are correct. `step-07/ui-delegate-ack-queue.json`. |
| D-22 | Major | No | **Awaiting-review API/widget misses 1-second target with 300 unreviewed results** (`Step 10 DEF-001`). API median 3.90 s (2.49–4.45 s); UI 4.0–11.2 s; 688 SQL queries (per-order alert/result/delegation queries). | Functional data correct, but performance acceptance fails badly; no pagination/batching. `step-10/perf-api-list-300.json`, `perf-sql-profile-300.json`. |
| D-23 | Major | No | **Report PDF download audits are `after:null` and omit delegated on-behalf/delegation identity** (`Step 03 DEF-004` + `Step 04` audit note + `Step 12 DEF-003`). All `lab.report_download` rows for delegate/admin/lab roles have null after. | Audit attribution gap for delegated downloads; sensitive downloads do create separate sensitive-view audit but download audit still lacks context. `step-03/phase5-audit-api.json`, `step-12/audit-completeness.json`. |
| D-24 | Major | No | **Admin-on-behalf share/unshare audits omit target doctor identity** (`Step 12 DEF-001`). Admin rows have `on_behalf=true` but `on_behalf_of=null`, `delegation_id=null`. | Audit cannot attribute admin on-behalf actions to ordering doctor; delegate rows are correct. `step-12/audit-completeness.json`. |
| D-25 | Major | No | **Resend-notice audits lack on-behalf/delegation context** (`Step 12 DEF-002`; linked to `Step 04 DEF-003`). Delegate/admin `lab.report_notice_resent` after contains only `report_id`. | On-behalf resend attribution missing in audit. `step-12/audit-completeness.json`. |

### Minor / moderate

| ID | Severity | Blocker | Defect (combined source) | Impact / evidence |
| --- | --- | --- | --- | --- |
| D-26 | Minor | No | **Operational timeout/rate-limit/not-reached recipient policy hardcoded** (`Step 01 DEF-004`). `RESEND_SECONDS=60`, `_TEST_SEND_SECONDS=60`/`_TEST_SEND_LIMIT=5`, lab-manager role/`in_app`/fallback hardcoded. | Less configurable than other escalation settings; no production phone numbers hardcoded. `step-01` §6. |
| D-27 | Minor | No | **Covering delegation not applied to sensitive patient trend observations** (`Step 01 DEF-005`). Trends `_visible_observation` checks direct ordering doctor only. | Fail-closed residual ownership pattern; covered sensitive trends hidden from delegate; outside lab-order access function. `step-01` §4. |
| D-28 | Minor | No | **Out-of-scope doctor status contract mismatch** (`Step 02 DEF-003` + `Step 03 DEF-001` + `Step 07 DEF-001`). Unrelated/out-of-window doctors get 404 or 200 empty instead of specified 403 on lists/ack and before-window order/share paths. | No data leak; status expectation mismatch only (documented non-enumeration policy vs strict 403 prompt). Multiple `phase*.json`. |
| D-29 | Minor | No | **Admin retry requeues an already-SENT delivery, causing duplicate external send** (`Step 02 DEF-004`). `retry_delivery` unconditionally resets status and dispatches. | Duplicate masked WhatsApp send / attempts=2 when admin retries SENT delivery; no dedupe at provider layer. `step-02` quiet-hours/retry evidence. |
| D-30 | Minor | No | **Future scheduled delegation absent from covering doctor dashboard “Covering for” panel/end date** (`Step 03 DEF-002`). Panel uses active-only `covering_for`; scheduled only in delegation history. | Display gap before window starts; access correctly denied before start. `step-03/before-window-ui.json`. |
| D-31 | Minor | No | **Initial lab-manager escalation history row labelled `not_reached` though in-app notification was delivered** (`Step 06 DEF-002`). `_notify_lab_managers` writes `outcome="not_reached"` for repeat_index 0. | History/UI mislabels delivered notification; alert state already `not_reached`. `step-06/scenario3`. |
| D-32 | Minor | No | **Admin closures not distinguished when a clinician level was reached vs not** (`Step 07 DEF-003`). Both closure paths have identical schema/fields/badge. | Compliance triage gap; raw history must be manually interpreted. `step-07/scenario1-notes-admin-closures.json`. |
| D-33 | Minor/moderate | No | **Acknowledgement note length limits inconsistent** (`Step 07 DEF-004`). Doctor `action_taken` silently truncates at 2000 while returning 200; admin `note` unbounded (2501 chars stored). | Silent clinician text loss and unbounded admin audit payload; no UI max/warning. `step-07/scenario1`. |
| D-34 | Minor | No | **Lab manager gets 403 recording critical-result communications** (`Step 07 DEF-006`). `CRITICAL_COMMUNICATE` excludes `LAB_MANAGER`; lab tech/senior return 201. | Policy mismatch if lab managers are expected to record communications; queue view 200. `step-07/scenario2-permissions-errors.json`. |
| D-35 | Minor | No | **Unsharing leaves patient `lab_report_shared` notification active/unresolved** (`Step 09 DEF-002`). Report list/PDF hide correctly; notification remains active and reshare adds another notice. | Stale patient-facing notice after access withdrawal; no data access leak. `step-09/scenario5-main-unshare.json`. |
| D-36 | Minor | No | **Level-1 escalation audit lacks channels/outcome** (`Step 12 DEF-004`). L1 exists in escalation history (`ordering_doctor`, channels, `notified`); audit only has `lab.critical_alert_raised` without channels/outcome. | Audit/log split: L1 audit query cannot show channels/outcome; L2/L3 audit rows include them. `step-12/escalation-audit.json`. |

### Test/tooling findings (Step 14, not product defects)

- Full spec-vs-suite gap analysis (`evidence/step-14/spec-gap-analysis.md`)
  lists **56 untested or only partially tested rules**, including: migration
  append-only escalation triggers and pre-existing-data backfill; architecture
  guard test; delegated management/cancel; delegated PDF/resend/sensitive-view
  audits beyond order detail; `covering_doctor`/`role:doctor`/`user:<uuid>`
  rules; malformed chain fallback; pending-alert reassignment; review
  persistence/audit/non-gating assertions; UI component/route tests; and
  authorization matrix coverage missing from the pytest suite (Step 12 did
  exercise the running app's matrix separately).
- `test_report_exports.py::test_async_mode_falls_back_to_inline_when_the_broker_is_down`
  fails only when the invoking test environment exports `CELERY_BROKER_URL` to
  a running Redis; it passed in isolated rerun with service env unset. The
  test/harness should blind service broker env, or the test should clear it.
- Step 11 has no report/evidence directory; it cannot be assessed in this final
  synthesis.

## 3. Timing results

### 3.1 Escalation levels vs configured timeouts

Step 5 exact chain: L1 `ordering_doctor` timeout 15 min channels
`in_app`+`whatsapp`; L2 `department_head` (Dr D) timeout 15 min `whatsapp`; L3
`role:admin` timeout 15 min `in_app`+`whatsapp`. Order `DEA95971` released
`2026-12-19T11:05:00Z`; jobs run at shifted clock.

| Level / scenario | Configured timeout | Expected firing time | Actual firing time | Result |
| --- | --- | --- | --- | --- |
| L1 at critical release | Immediate at release | `11:05:00Z` | `11:05:00Z` | PASS |
| L2 department head | 15 min from L1 | `11:20:00Z` | `11:20:00Z` (job at `11:19:59Z` → 0; `11:20:00Z` → 1) | PASS |
| L3 admin | 15 min from L2 | `11:35:00Z` | `11:35:00Z` (job at `11:34:59Z` → 0; `11:35:00Z` → 1) | PASS |
| Each level once | — | 1 row/notice per level | 5 further jobs `11:35–11:39Z` each `escalated:0`; exactly 3 history rows, 1 notice/level | PASS |
| Dynamic timeout change (order `FF9B4732`) | L1 changed `15→40 min` at `11:50Z` after `11:45Z` release | old `12:00Z`; new `12:25Z` | `12:00:00Z` → 0, `12:24:59Z` → 0, `12:25:00Z` → 1 (L2) | PASS — current settings read dynamically |
| Unresolvable department head (order `54190229`) | L1 15 min; L2 `department_head` missing | L1 immediate; L2 skipped; L3 admin | Released `12:30Z`; job `12:45:00Z` → `escalated:2` (L2 `skipped` “No department head configured”; L3 notified same run) | PASS |
| Empty chain default (order `4F90E2A6`) | Default L1 30 min → L2 admin | `13:00Z` L1; `13:30Z` L2 | `13:29:59Z` → 0; `13:30:00Z` → 1 (L2 admin) | PASS |
| No phone at L1 (order `FB6F3A7B`) | L1 15 min, channels `in_app`+WhatsApp, Dr E no phone | Immediate escalation on permanent failure | Same fake instant `16:00:00Z` → L2 Dr D; job `16:01:00Z` → 0 | PASS |
| Provider permanent failure (order `013B338D`) | L1 15 min (deadline `16:25Z`) | Immediate on failure | Released `16:10:00Z`; delivery webhook FAILED; job `16:11:00Z` → L2; next `16:11:30Z` → 0 | PASS for timing; FAIL for error sanitisation D-12 |
| All channels outage / not_reached (`AAD658B2`) | L1/L2 15 min; repeat 10 min | Immediate on failure, repeat at +10 min | Released `17:00Z`; `17:01Z` L2; `17:02Z` `not_reached`; `17:11:59Z` no repeat; `17:12:00Z` repeat 1; `repeat=null` at `17:42Z` no repeat; re-enable 10 at `17:43Z` repeat 2 | PASS |
| Ack after L2 (`33E4E816`) | L1 15 min, L2 15 min | L2 `20:15Z`; L3 `20:30Z` if unchanged | L2 `20:15:00Z`; Dr A ack `20:20:00Z`; jobs `20:35/20:36Z` → 0, no L3 | PASS |
| Delegated reassignment (diagnostic `covering_doctor`, G2) | L1 15 min; delegation ends `15:10Z` | Original deadline `15:15Z` | Release `15:00Z`, delegation end/reassign `15:10Z`; `15:15Z` → 0; `15:24:59Z` → 0; `15:25:00Z` → L2 (10-minute delay, timer reset) | **FAIL — D-09** |
| Exact chain delegation expiry (G1) | L1 `ordering_doctor`; Dr A recipient, Dr B co-notified; delegation ends `14:50Z` | Original `14:55Z` | Alert stayed with Dr A; `last_notified_at=14:40Z`; job `14:55Z` → L2; no reassignment/timer reset | PASS |
| Pre-existing migrated alert re-escalation (Step 13) | Default legacy 30 min; old job had escalated a78/E to admin at `15:19:15Z` | No re-escalation | First new job `15:30:00Z` → `escalated:2`, L2 history/audit and duplicate notifications | **FAIL — D-17** |

### 3.2 Release time with provider down vs baseline

Step 6 check 9, live HTTP `POST /lab/items/{id}/verify` across three fresh
critical orders per condition:

| Condition | HTTP result | Release latency | Alerts / in-app | External delivery |
| --- | --- | --- | --- | --- |
| Baseline (all channels console/enabled) | 3/3 HTTP 200 | Median **439.68 ms** (range 298.03–840.74 ms) | Every order L1 `delivered`, 1 in-app critical notification | 1 WhatsApp delivery `QUEUED` per order |
| Provider outage (all 3 external channel configs disabled; provider still console) | 3/3 HTTP 200 | Median **507.22 ms** (range 281.80–551.63 ms); **1.15× baseline** | Every order L1 `delivered`, 1 in-app critical notification | **0** external deliveries while unavailable |

Channels restored to console/enabled/configured; no material release
regression or failure.

### 3.3 Unreviewed list performance

Step 10 check 6, 300 unreviewed ordinary results for one doctor (Dr E),
non-sensitive normal 4.2, 0 errors in seeding:

- API `GET /lab/results/awaiting-review` five runs: **2491.29, 3564.16,
  3899.48, 4271.77, 4449.46 ms**; min 2491.29 ms, median **3899.48 ms**, mean
  **3735.23 ms**; all return 300 items oldest-first; target <1 s missed on every
  run.
- UI: `/doctor` awaiting-review widget **7670 ms response / 8742 ms visible**
  for 300 rows; `/doctor/awaiting-review` **4043 ms response / 6415 ms
  visible**; returning to dashboard **11199 ms visible**.
- SQL profile: **688 queries** for 300 rows (300 per-order `lab_critical_alerts`,
  300 per-item `lab_results`, 80 delegation queries, 5 settings, 3 base
  eager-load); ~1.848 s server Python before HTTP serialization.
- Result: **FAIL — D-22** (functional data correct).

## 4. Authorization matrix and data-leak review

### 4.1 Authorization matrix (Step 12 + supporting steps)

35 endpoints × 15 caller states = **525 calls; 525/525 matched expected status;
0 mismatches** (`step-12/matrix-results.json`, `matrix-summary.json`):

| Endpoint group | Endpoints | Calls | Result |
| --- | ---: | ---: | --- |
| Delegation (`/lab/delegations`, `/doctor` aliases, revoke, candidates, covering) | 10 | 150 | PASS — unauth 401; doctor/admin own-control 2xx; lab/reception/cashier/pharmacist/patient 403; Dr B before/during/after role/ownership expected |
| Chain settings (`/lab` + `/admin` aliases) | 4 | 60 | PASS — admin/lab manager 200; all other roles 403/401 |
| Critical queue (list, acknowledge, admin-closures) | 3 | 45 | PASS statuses — Dr A/B/Dr D/admin/lab-manager/others expected; content gap D-20 |
| Unreviewed (awaiting, overdue, review, review alias) | 4 | 60 | PASS — doctor own/covered review; admin/lab manager overdue; Dr B before/after 404; role gates |
| Share/Report (share, unshare, order/report PDF, metadata, resend) | 6 | 90 | PASS statuses — delegate during 200, before/after 404; lab roles PDF 200; sensitive admin PDF rules observed; audit gaps D-23/24/25 |
| Amendments (list/start/worksheet/results/submit/communications/verify/cancel) | 8 | 120 | PASS — senior/lab tech expected 2xx/403; doctor 403; out-of-scope 404/403 |
| **Total** | **35** | **525** | **PASS (0 status mismatches)** |

Additional authorization checks:

- Extra queue fields/filters: `GET /lab/critical-alerts` returns 32 fields
  including level/recipient/delivery state/ack-on-behalf/history; admin
  `include_acknowledged=1` returned 87 structures; `filter=admin_closures` 15
  before cleanup; `filter=not_reached`/`delivery_state=delivered` empty after
  cleanup; target alert lists empty for Dr C/Dr B out of scope.
- Critical share gate malformed confirmations: 4/4 malformed/confirm variants
  returned 422 `LAB_CRITICAL_CONTACT_CONFIRM_REQUIRED`; valid confirmed
  Dr A/Dr B-during/admin requests returned 200; delegate/admin `on_behalf=true`.
- IDOR: **106/106** (53 cases × Dr C and Dr B outside window; order/result/
  report/alert/delegation/amendment IDs in path/query/body and mass-assignment
  fields) denied/name-scoped as expected; **0 leaks**, target state unchanged,
  **audit delta 0** (`step-12/idor-results.json`).
- Privilege escalation attempts: **31/31** matched expected; 0 unauthorized
  changes; attempts to extend/re-delegate/change sensitive flag/revoke with
  injected fields all 404/403; lab users cannot create delegations/change chain
  (lab manager allowed by policy); only authorized head/admin controls created
  and audited (`step-12/privilege-escalation.json`).
- Audit immutability: 13 HTTP/DB/trigger probes confirmed append-only audit
  rows; POST audit export adds only `audit.export` row and existing row
  byte-identical; 405/404 for mutation routes.
- Audit completeness: 18/18 delegation create/revoke/expire; 6/6 chain settings;
  2/2 admin closures; 12/12 critical communications; 4/4 reviews passed; 15
  directly-related/21 total sensitive-view audits with both identities passed
  except D-03/D-23/D-24/D-25/D-36 and D-20 list content.

### 4.2 Data-leak review

| Surface / check | Result | Evidence |
| --- | --- | --- |
| Delegate without sensitive scope: order detail/PDF/list | PASS values/test names hidden (`Restricted test`, results empty, alert hidden, PDF 403); recent API/dashboard widget **FAIL** (sensitive order cards/metadata exposed — D-06) | `step-04/phase1-locked.json`, `locked-dr-b-dashboard.json/png` |
| Sensitive-inclusive delegate: values/PDF/report/audit | PASS values/PDF available and 15 direct `lab.sensitive_result_view` audits with actor/on-behalf/delegation; acknowledgement response audit gap D-03 | `step-04/phase2a-flag-on.json`, `phase2-flag-on-audits.json`; `step-12/sensitive-view-audit.json` |
| Sensitive sharing/admin/delegate gates | Share gate blocks admin/no-scope delegate correctly; **FAIL** unshare/resend/review bypasses (D-04); share notices were signed/critical-confirmed where tested | `step-04/phase1-sharing-bypass.json`, `step-09/scenario1-2-main-part1.json` |
| Admin audit log/API viewer | **FAIL** raw sensitive values/test name/analyte (`1.9`, `Potassium`, E2ESENS) rendered/stored in `after` (D-05); audit CSV export omits after/value columns (0 exact value/test matches) | `step-04/leaksValue`, `admin-audit-sensitive-leak.png`; `step-12/audit-completeness.json` |
| Patient portal before share and critical alerts to patient | PASS pre-share `/patients/me/lab-reports` empty, PDF 403, direct report/order 403; **0** patient critical notifications/deliveries; sandbox capture shows critical WhatsApp only to Dr A and report-shared to patient; invoice line exposes ordered test name only (no value) | `step-09/patient-visibility-scan.json`, `scenario4`, `sandbox-capture.log` |
| Cross-patient notifications | **FAIL** C1 receives C3 report-shared/payment notifications (D-07); no result value/test name; C1 report list remains empty | `step-04/patient-notification-leak.json` |
| Amendment broadcasts/notifications | PASS value-free scan across 54 C4 notifications (0 values/test names/units); **FAIL** broadcast to all 5 doctors incl unrelated Dr C/E (patient name/order metadata, D-08) | `step-08/value-free-scan.json`, `scenario6-delegation-amendment.json` |
| Unrelated doctor trends/patient record/search/print | PASS Dr B/Dr C trends and patient record 403; print/worksheet lab-role-only; search `/lab/search?q=E2E` catalog metadata only, value query empty; admin worklist masked | `step-04/phase1-locked.json`, `ui-leaks.json` |
| Application log scan (Step 12) | **61 hit lines** across 5 logs: **1 result value** (`backend-step4.log:91` `GET /lab/search?q=1.9` URL query), **60 patient-name** console adapter `params` hits (`C2 Critical` 46, `C3 Sensitive` 11, `C4 Amend` 3; backend 15/worker 45), **0** test names/codes, **0** full phone numbers, **0** token/JWT/secret hits | `step-12/log-scan-hits.json`, `log-scan-summary.txt` |
| Step 14 smoke/sandbox | PASS console providers EMAIL/SMS/WHATSAPP `provider=console`, enabled/configured; no real messages; synthetic smoke data only; state/clock restored | `step-14/smoke-evidence.json`, `final-state.txt`, `smoke-api-log.jsonl` |

## 5. 11-point final delivery check (build spec)

| # | Spec point | Status | Evidence / finding |
| --- | --- | --- | --- |
| 1 | **Single access path** — `can_act_for_order` only delegation gate; all lab ownership call sites covered by grep/architecture tests | **FAIL** | Step 1 audited 119 raw ownership hits and confirmed lab paths route through `can_act_for_order`/helpers, but no architecture/static test exists (D-18/Step 1 DEF-001), and sensitive unshare/resend/review gates bypass scope (D-04). Step 14 confirms architecture test gap. |
| 2 | **Delegation lifecycle** — window, derived status, revocation, no overlaps, no chaining, delegate cannot create/revoke, history retained | **PASS (core) / minor UI gap** | Step 3 creation validation, before/during/after, boundary 20:29:59→200 vs 20:30:00→404, no overlap/chaining, delegate 403 create/revoke, admin/head create, revoke immediate, history retained; Step 12 matrix/IDOR/privilege PASS (525/106/31); minor D-30 scheduled panel absent, D-28 status contract. |
| 3 | **Sensitive handling and audits** — hidden by default; explicit opt-in; every delegated sensitive view audited with actor/on_behalf/delegation id | **FAIL** | Step 4 default hidden/flag-on values/PDF/audit and Step 12 15 sensitive-view audits PASS, but D-03 (targeted ack bypass/audit), D-04 (scope bypass), D-05 (admin audit raw values), D-06 (recent/widget metadata), D-07 (cross-patient notices), D-03 Step 12 no sensitive-view audit on sensitive ack; Step 14 gaps. |
| 4 | **Delegation notifications** — create/revoke/expire notifications and audits for both doctors; expiry/reassignment handled by scheduled escalation job | **FAIL / PARTIAL** | Create/revoke/expire notifications and audits PASS Step 3/Step 12 (18/18); expiry reassignment works Step 3 and G1; but reassignment resets timer/level clock delaying escalation (D-09), and Step 14 lists reassignment/notification content/expiry tests missing; revocation notifications asserted operationally Step 3. |
| 5 | **Escalation chain configuration** — ordered levels, defaults, validation, warnings, malformed fallback, channels in-app/WhatsApp/SMS, recipient rules | **PASS (runtime) / test + minor gaps** | Step 5 validation 7/7 422, no-clinician warning/image, exact chain, empty-chain default, dynamic timeout; Step 5/6/7 channel/quiet-hours flows; Step 4 covering/user rules; Step 12 matrix/settings audit; Step 1 D-26 hardcoded ops; Step 14 untested malformed fallback and covering_doctor/role:doctor/user rules in suite. |
| 6 | **Routing and delivery outcomes** — delegate notified at level 1, unresolved skips with reasons, immediate failure escalation, timeout escalation, ack stops chain | **FAIL** | Step 5 delegate co-notified L1, skip reason, exact timeouts, ack stops; Step 6 no-phone/provider failures immediate, retries/outage; Step 7 ack stops L3; but D-02 amended alert skips L1, D-09 reassignment delay, D-13 duplicate hook, D-12 error redaction/history, D-31 history label. |
| 7 | **Not-reached and repeats** — `not_reached` state, lab-manager notification, optional repeat interval, append-only escalation history | **PASS (functional) / partial audit & test gap** | Step 6 all-channel outage → `not_reached`, in-app lab-manager notification, queue top/filter/columns/history verified, repeat 10 vs null timing PASS, no-phone/no-chain/no-active-admin recorded; but D-12 raw provider error/sanitisation, D-31 history label; Step 14 notes append-only escalation-table triggers untested. |
| 8 | **Closure and amendments** — action-note setting, admin closure review list, audit on-behalf fields, amendment closes/links alerts | **FAIL** | Step 7 notes on/off/XSS/concurrency/admin closure PASS; Step 8 amendment gate/linked alert/trends PASS; but D-01 (critical→normal 500 leaves alert open/escalating), D-02 (new amended alert no L1), D-08 broadcast; D-20 clinical lead closure list/UI; D-23/24/25/36 audit gaps; Step 14 smoke admin ack/amendment tests pass. |
| 9 | **Ordinary-result review** — awaiting/overdue lists, owner/age/covering/sensitive filtering, review action/audit; never gates release/trends/billing | **PASS (functional) / performance FAIL and share-gate mismatch** | Step 10 checks 1–5 PASS (lists, age/clock, covering labels, sensitive exclusion/inclusion, review audit, overdue threshold, no ordinary-result escalation); release/trends/billing ungated PASS Step 10/Step 9; D-22 performance FAIL (300 results), D-11 review state does not gate patient sharing; Step 14 56 gap list includes review fields/audit/non-gating tests. |
| 10 | **UI and authorization** — doctor delegation/review views, lab/admin queue/settings, dept head selector; server role+object auth on every new endpoint with matrix coverage | **FAIL / PARTIAL** | Step 12 matrix 525/525, IDOR 106/106, privilege 31/31 PASS; Step 5 settings UI warning/secrets PASS; Step 10/14 UI dashboard/widgets pass; but D-10 covering UI dead-end, D-21 delegate queue missing, D-20 clinical lead closures, D-30 scheduled panel, Step 14 no React component tests/new routes absent; Step 14 suite matrix only 8 endpoints (runtime Step 12 covers 35). |
| 11 | **Verification** — covering/e2e backend tests, migration round trip, lab regressions, frontend typecheck/lint/Vitest/production build, change note | **PARTIAL** | Step 14: 724 backend tests/65 files (712 passed, 12 skipped, 0 failed with one env-isolated rerun), frontend 17 files/74 tests, 5/5 mutations, smoke; migration round-trip test passes; change note exists (`docs/changes/covering-doctor-escalation.md`). No tsc/ESLint/build run is recorded in Steps 0–14; 56 tests gaps documented; one test needs service-env isolation. |

## 6. Open decisions requiring a human

| Decision | Current behavior / evidence | What a human must decide |
| --- | --- | --- |
| **Department head model** | `departments.head_user_id` is a single nullable FK; Dr D is head of `E2E-CLINIC`; head/admin can create/revoke delegations (Step 3/5/12); head/clinical lead cannot see new admin closures in review list/UI (D-20); Step 14 notes no admin API/UI test for head selector. | One head per department vs multiple/deputy heads/clinical leads; whether heads review admin closures across their department/all alerts; whether heads may create/revoke delegations for any doctor; escalation fallback when head unset (skips to next level). |
| **On-call roster as future extension** | No on-call roster exists; rules supported today are `ordering_doctor`, `covering_doctor`, `department_head`, `role:admin`, `role:doctor`, `user:<uuid>` (Step 4/5/12; Step 14 untested rules). | Whether to add time-based on-call rosters/schedules as a future extension, how rosters map to recipient rules/channels, and whether current head/role rules are sufficient for launch. |
| **Staff SMS availability** | Staff have synthetic E.164 phones and console deliveries; no staff WhatsApp/SMS consent or preference model exists (Step 0 DEF-002/D-15); Step 14 cannot test real delivery/consent; Step 5/6/7 verified console masking only. | Which staff channels are allowed (WhatsApp/SMS/email), how staff consent/opt-in/opt-out is captured and enforced, and whether staff phones are provisioned/real before go-live. |
| **`require_action_note` default** | Default is `false` in Step 5/7/12/14 settings; false allows ack with no action note; true rejects missing/empty/whitespace/note-only with 422 and accepts trimmed action note (Step 7); restored to false after tests. | Whether the production default should remain `false` or become `true` for critical alerts, and whether admins/lab managers can override per hospital/chain level. |
| **Who reviews admin closures** | `GET /lab/critical-alerts/admin-closures` returns closures for admin/lab manager (200, full list); first half of Step 7 showed Dr D doctor/department head gets 200 with only 1 historical item; UI `/lab/worklist` redirects doctors, leaving clinical leads no closure filter (D-20). No flag distinguishing whether a clinician level was reached before admin closure (D-32). | Authorized reviewer roles (admin only, lab manager, clinical/department head, combinations), cross-department visibility scope, required UI access, and whether closure classification must flag “no clinician reached”. |
| **Delegation ends while alert is open** | On expiry/revocation of delegate-assigned alert, system reassigns to delegator with `reassigned` history/audit/notification (Step 3); but reassignment resets `last_notified_at` and level to 1, delaying next escalation by 10 min in G2 (Step 5 D-09/Step 5 DEF-001); exact Step 5 chain G1 alert stayed with Dr A/no reassignment and preserved timer. | Preserve original release/notification deadline (do not reset timer/level) vs start a fresh timer/level; whether both ordering doctor and delegate remain co-notified; how revocation vs natural expiry should differ; whether reassignment should notify both clinicians or only delegator. |

## 7. What could not be tested and why

- **Real WhatsApp/SMS/email to staff (and patients)**: only console/sandbox
  adapters were configured (`MESSAGING_MODE=console`, `EMAIL_PROVIDER=console`,
  all channels `provider=console`); no real provider credentials, approved
  sender numbers or real phone/email destinations were used, and no real
  messages were sent. Provider receipts, carrier failures, rate limits, and
  true delivery latency were therefore not exercised (failure paths used
  simulated webhook statuses and deterministic timeout/429/500 faults).
- **Staff WhatsApp/SMS consent and opt-out**: impossible to fully test because
  no staff consent representation exists (Step 0 DEF-002); only patient
  consent records exist in this environment.
- **Real-time waiting**: escalation timeouts, repeats, no-show grace, quiet
  hours and appointment reminders were driven with the file-controlled clock /
  `run_critical_escalations(now=...)` and manual dispatch (Celery beat was
  observed in Step 0/12 but long real waits were avoided). Real-world clock
  drift, DST, multi-hour repeat scheduling and concurrent production jobs were
  not tested.
- **PostgreSQL-specific database guarantees**: default backend suite uses
  SQLite in-memory; 12 skips include PostgreSQL-gated tests. PostgreSQL audit
  append-only trigger was verified operationally in Steps 3/12, and Step 13
  ran migration/rollback on PostgreSQL clones, but **append-only triggers for
  `lab_critical_alert_escalations`** and other PostgreSQL-specific locking at
  suite level were not tested (Step 14 gap list; `test_billing_postgres_locking`
  is gated/skipped without Postgres env). No large production-sized migration
  was tested; Step 13 used a 29 MB clone.
- **Real external provider outage / production traffic**: outage was simulated
  by disabling channel configs and setting webhook failures; no true network
  partition or provider-side outage, and no load beyond 300 unreviewed results
  for one doctor, was tested. Concurrency was exercised with 20 simultaneous
  acknowledgements only.
- **Full test-suite enforcement of all rules**: Step 14's gap analysis found
  56 untested/partially tested spec rules (see
  `evidence/step-14/spec-gap-analysis.md`), including architecture guard,
  malformed-chain fallback, `covering_doctor`/`role:doctor`/`user:` automated
  tests, reassignment, UI component tests, React route/API wiring, and
  PostgreSQL append-only migration tests. Step 14 also had a harness
  interruption/resume (every collected node executed once) and one test
  isolated from `CELERY_BROKER_URL`.
- **Step 11**: no `step-11.md` or `evidence/step-11/` exists in the repository,
  so Step 11 checks/evidence could not be read or synthesised.
- **Exhaustive browser/device coverage**: Playwright checks were headless
  Chromium only (specific desktop flows/screenshots), not Safari/Firefox,
  mobile viewports, screen readers, or every role/route combination.
- **Patient portal linking flow for existing patients**: Step 9 created/linked
  C2's portal user via direct model/security path with audit because no
  admin/API flow exists to attach portal access to an existing patient
  profile; that product flow could not be tested because it is absent.
- **On-call roster / multi-department head workflows**: no on-call roster model
  exists to test (future extension); department-head admin selector UI is not
  covered by automated tests.

## 8. Go / no-go recommendation

**Recommendation: NO-GO for production release as-is.**

The core happy-path flows work (console-sandbox critical release/escalation,
timeout/failure/repeat handling, delegation lifecycle, patient sharing gate,
and the 525/525 authorization matrix / 106/106 IDOR / 31/31 privilege checks
passed), but the following merged defects are **blockers** because they can
leave a critical result unseen or unacknowledged by the appropriate clinician,
expose a sensitive result, or break the critical-result amendment safety
workflow:

1. **D-01** — Critical→normal amendment returns HTTP 500; old alert remains
   open/escalates and amended result is not recorded.
2. **D-02** — New amended critical alerts never start level-1 notification;
   ordering doctor/covering delegate may never be notified.
3. **D-03** — No-sensitive delegate can acknowledge a targeted sensitive alert
   and stop escalation (`delegation_id=null` audit); sensitive-scope
   acknowledgement returns test name with no new sensitive-view audit.
4. **D-04** — Sensitive-scope gates bypassed for unshare, resend-notice and
   direct review (admin/no-scope delegate can manage sensitive shares/order and
   mark sensitive order reviewed without seeing values).
5. **D-05** — Admin audit log API/UI exposes raw sensitive result values, test
   name and analyte.
6. **D-06** — Sensitive orders remain visible in no-scope delegate recent API
   and dashboard widget (`Restricted test` metadata).
7. **D-07** — Cross-patient notifications: unrelated patient C1 receives C3
   report-share/payment notices (patient/order/report existence leak; no result
   value).
8. **D-08** — `lab.report_amended` broadcast to all active doctors, including
   unrelated doctors (patient/order/amendment metadata leak; value-free).
9. **D-09** — Delegated-alert reassignment resets timer/level clock, delaying
   next escalation beyond configured timeout (10-minute delay in G2).
10. **D-10** — Covering doctor UI dead-end: cannot open covered orders/results,
    review/share dialog or PDFs in the app (API-only workaround).
11. **D-11** — Doctor review state does not gate patient sharing; unreviewed
    critical result can be shared to patient before clinician review.
12. **D-12** — Provider webhook errors stored/returned unredacted
    (phone/token-like synthetic values in admin API/DB) and escalation history
    lacks sanitised failure reason.

**Also address before go-live (major non-blockers):** D-13 duplicate release
hook, D-14 missing communication “When”/optional `notified_at`, D-15 staff
consent model, D-16/D-17 upgraded-DB backfills, D-18 architecture guard test,
D-19 patient names in notification templates/logs, D-20 clinical-lead closure
review, D-21 delegate queue visibility, D-22 awaiting-review performance,
D-23/24/25 audit attribution gaps, plus D-26..D-36 minor items. Resolve the six
open decisions in §6 (especially department-head/closure reviewer model and
what happens to a delegation that ends while an alert is open) before retesting.

## Chat summary

- Final Step 15 report written at `docs/changes/e2e-critical/critical-e2e-report.md`; read all existing `step-*.md` (Step 11 is absent) and synthesised 132 PASS / 36 FAIL / 2 BLOCKED check outcomes across Steps 0–14.
- Merged 36 unique defects sorted by severity (1 critical, 24 major, 11 minor/moderate), combining duplicates and marking 12 blockers that can leave critical results unseen/unacknowledged, expose sensitive results/metadata or credentials, or break the amendment safety workflow (notably Step 8 amendment defects, Step 4 sensitive leaks/bypasses, Step 5 timer reset, Step 3 covering UI dead-end, Step 9 review-share gate, Step 6 raw error exposure).
- Timing results captured: escalation L1/L2/L3 fired exactly at 11:05/11:20/11:35Z against 15-min timeouts (dynamic change fired at 12:25Z, default at 30 min); provider-down release median 507.22 ms vs 439.68 ms baseline (1.15×); 300-result awaiting-review API median 3.90 s (2.49–4.45 s) and UI 4–11 s fail 1 s target.
- Authorization/data-leak results captured: 525/525 matrix, 106/106 IDOR, 31/31 privilege escalation PASS; audit gaps and log scan (61 hits: 1 result value in URL query, 60 patient names, 0 test names/phones/tokens); 11-point delivery check marked FAIL/PARTIAL on sensitive handling, routing, closure/amendments, UI/auth and verification.
- Open human decisions (department head model, on-call roster, staff SMS consent/availability, `require_action_note` default, admin-closure reviewers, alert-open delegation expiry), untestable items (real providers, staff consent, real-time waits, PostgreSQL escalation triggers, Step 11 absence), and **NO-GO** recommendation with 12 blockers listed are in the report; no defects fixed and nothing merged. 
