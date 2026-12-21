# Step 14 — Regression and test quality

Branch: `test/critical-e2e`. All work used throwaway test databases (SQLite
in-memory `TestConfig` for pytest; isolated PostgreSQL
`mediflow_critical_e2e` for manual smoke), console notification providers, and
synthetic accounts. No real messages were sent. No product or test source was
changed; only Step 14 report/evidence files were added. Evidence is in
`docs/changes/e2e-critical/evidence/step-14/`.

## Checks

| Check | Result | Evidence |
| --- | --- | --- |
| 1. Full backend suite | **PASS (combined execution: 712 passed, 12 skipped, 0 failed = 724 tests/65 files)** | `backend-pytest-summary.txt`, `backend-pytest-bucket0..3.txt`, `backend-pytest-remaining0..4.txt`, `backend-pytest-isolated-rerun.txt`, `backend-pytest-remaining-chunks.txt`. Collection: 724 tests across 65 files; `TestConfig` uses SQLite in-memory, console messaging, simulated MPESA/SHA, deterministic LLM, local storage. Execution was run in parallel buckets; harness restarts interrupted bucket processes (no failures in completed tests), so completed outcomes were mapped to collected node IDs and all remaining node IDs were run in 5 chunks (every node ID exactly once; 436 passed/5 skipped prefix + 276 passed/7 skipped remaining). For speed only, a temporary `/tmp` `sitecustomize.py` lowered Argon2 KDF cost for test logins (~0.6s → ~0.005s per hash/verify); no test/product file changed and argon2id format/behavior assertions still ran. One test (`test_report_exports.py::test_async_mode_falls_back_to_inline_when_the_broker_is_down`) initially failed in a chunk only because the shared service env exported `CELERY_BROKER_URL` to running Redis; with service env unset, the isolated rerun passed (`EXIT=0`, 2.46s) and it is counted in the final 0-failed total. No other failure/skip reason unusual; 12 skips are existing migration/Postgres-gated skips. |
| 2. Full frontend suite | **PASS — 17 files / 74 tests** | `frontend-vitest.txt`: `npm test` (`vitest run`) passed 17 files/74 tests in 83.70s on `frontend/` (includes new `labDelegation.test.ts` and `labAccess.test.ts`). |
| 3. Manual smoke — non-critical lab order → release | **PASS** | `smoke-evidence.json` (`lab_flow`, `lab_flow_release_counts`, `smoke-api-log.jsonl`): order `D0C82A7F` (`d0c82a7f-…`) item `d523e790-…` released from verified 4.6 result; item status `verified`, report `LAB-RPT-2026-000405` (id `6a79a4c1-…`); 1 lab result and 1 trend observation created, 0 alerts. |
| 4. Manual smoke — result sharing / patient visibility | **PASS** | `smoke-evidence.json` (`share_response`, `patient_reports_after_share`, `patient_pdf`, `patient_reports_after_unshare`): share `200` (`on_behalf=false`, report `LAB-RPT-2026-000405`); patient C2 `GET /patients/me/lab-reports` showed the order/report and comment; patient PDF download `200 application/pdf`, 7,396 bytes, starts with `%PDF-` (`pdf_header_ok=true`, sha256 prefix `e97a02fac8ad76c6`); unshare `200` removed `D0C82A7F` from the patient's report list (3 earlier synthetic shares remained). |
| 5. Manual smoke — appointment notifications | **PASS** | `smoke-evidence.json` (`appointment_book`, `appointment_notifications_after_book/cancel`, `partial_appointment_cancel`): new appointment `cdc63fe3-…` booked for `2027-01-07T09:00:00Z` (`201`), produced `appointment.booked` notification `SENT` to Dr A; reception cancel `200` produced `appointment.cancelled` notification `SENT`. Earlier partial-smoke appointment `7903daf6-…` was also canceled during cleanup with its booked/cancelled notifications recorded. |
| 6. Manual smoke — admin acknowledgement | **PASS** | `smoke-evidence.json` (`critical_admin_ack`, `alerts_count_after_admin_ack`, `admin_closures_after_ack`, `ack_audits`): critical order `25A3064B` item `5e1bd7ef-…` created alert `a7f238c3-…` at level 1 / delivered; admin acknowledge with note `200`, `acknowledged_on_behalf=true`, `acknowledged_on_behalf_of` Dr A (`d4a4cb48-…`), `action_taken`/note set, audit `lab.critical_acknowledged_on_behalf` actor admin (role ADMIN) with `on_behalf_of` and `admin_closure=true`; `GET /lab/critical-alerts/admin-closures` contained the alert (16 items total); open alerts stayed 0. |
| 7. Manual smoke — specimen rejection/recollection | **PASS** | `smoke-evidence.json` (`rejection`, `counts_after_rejection_before_recollect`, `item_after_rejection`, `recollection_steps`, `item_after_recollection_release`, `counts_after_recollection_release`, `observations_for_recollection_item`): order `4309E1A8` item `a71d2628-…` draft 4.2 saved on first specimen `483a9fba-…`; reject reason `hemolyzed` `200` → recollection specimen `d57e5239-…`; before recollect item `cleared_for_lab`, **0 lab results, 0 observations, 0 alerts** for the item (draft discarded); recollection collect/receive/process/results 4.4/submit/verify all `200`; item released `verified` with 1 result, 1 trend observation (value 4.4, status `final`), **0 alerts**. |
| 8. Manual smoke — doctor dashboard UI | **PASS** | `smoke-doctor-dashboard.json`, `smoke-doctor-dashboard.png`, `ui-smoke-out.txt`: Playwright logged in as `dra@e2e.test`, loaded `/doctor`; dashboard loaded, `Results awaiting review` widget present (`ul[aria-label="Results awaiting review"]`, 11 rows) with owner/age/order/test/normal badges and review actions; smoke order `D0C82A7F` visible in awaiting rows; screenshot captured. |
| 9. Mutation checks (5 implementation breaks in scratch copy) | **PASS — all 5 breaks failed ≥1 test; all reverts passed** | `mutation-baseline.txt` (10 passed baseline); `mutation-{a..e}-break.txt` all `EXIT=1` failed targeted test; `mutation-{a..e}-restore.txt` all `EXIT=0` passed after restoring originals. Scratch copy extracted from HEAD under `/tmp/opencode/mediflow-critical-e2e/step14-scratch`; originals restored after each mutation. Table below. |
| 10. Spec-vs-suite rule coverage gap analysis | **COMPLETED — 56 untested/partially untested rules listed** | `spec-gap-analysis.md`: compared `docs/changes/covering-doctor-escalation.md` (schema, access call sites, sensitive handling, escalation settings/recipient rules/delivery/queue, review ownership, UI additions, 11-point check, verification) with backend/frontend suites and grep evidence. Major gaps listed below. |
| 11. State/cleanup | **PASS** | `final-state.txt`, `smoke-evidence.json`: primary `mediflow_critical_e2e` has 0 open alerts; escalation settings unchanged (`lab.critical_escalation_chain` exactly as captured before smoke; repeat minutes null, require action note false, overdue threshold null); clock file restored to real UTC; backend `:5050` healthy and frontend `:8085` HTTP 200; all notification channel configs console/enabled; no real messages. Synthetic smoke orders/reports remain as test records; partial appointment canceled. |

## Mutation results

| Mutation | File / break applied | Targeted test | Break result | Restore result |
| --- | --- | --- | --- | --- |
| (a) Access ignores delegation end time | `app/lab/access.py`: remove `DoctorDelegation.end_at > moment` from `active_delegation` | `test_delegation_access_window_scope_overlap_and_no_chain` | FAILED (`EXIT=1`, 4.10s) `mutation-a-break.txt` | PASSED (`EXIT=0`, 3.26s) `mutation-a-restore.txt` |
| (b) Delegate sees sensitive without flag | `app/lab/access.py`: sensitive branch `include_sensitive=True` → `None` | `test_delegation_notifications_cover_ack_share_and_sensitive_scope` | FAILED (`EXIT=1`, 4.26s) `mutation-b-break.txt` | PASSED (`EXIT=0`, 3.93s) `mutation-b-restore.txt` |
| (c) Each escalation level fires every job run | `app/lab/escalation.py`: remove `current_level`/`last_notified_at` updates in `_notify_level` | `test_escalation_chain_levels_skip_unresolvable_and_ack_stops` | FAILED (`EXIT=1`, 3.26s) `mutation-c-break.txt` | PASSED (`EXIT=0`, 3.66s) `mutation-c-restore.txt` |
| (d) Skip share critical-contact gate | `app/lab/reports.py`: bypass `critical_contact_confirmed` check | `test_critical_report_sharing_requires_contact_confirmation` | FAILED (`EXIT=1`, 3.59s) `mutation-d-break.txt` | PASSED (`EXIT=0`, 3.20s) `mutation-d-restore.txt` |
| (e) Drop audit `on_behalf_of` | `app/lab/results.py`: remove `on_behalf_of` from acknowledge audit `after` | `test_delegation_notifications_cover_ack_share_and_sensitive_scope` | FAILED (`EXIT=1`, 3.40s) `mutation-e-break.txt` | PASSED (`EXIT=0`, 3.93s) `mutation-e-restore.txt` |

## Spec-vs-suite gaps (full list in `spec-gap-analysis.md`)

The suite covers the core delegation window/revocation/sensitive opt-in/ack,
basic escalation timeout/failure/not-reached/repeat, closures/amendments,
awaiting/overdue review basics, migration round trip, and helper unit tests.
Untested or only partially asserted rules include:

- **Schema/migration:** full `doctor_delegations` columns/check constraints;
  append-only escalation table events/triggers (SQLite and PostgreSQL) and
  trigger downgrade; upgrade with pre-existing alert/order data; default
  backfill values; notification template rows/content; `lab.delegation_revoked`
  notification; covering-for placeholder and no-leak on delegate/escalation/
  closure notifications.
- **Delegation access:** no architecture/grep test for single `can_act_for_order`
  path; delegate cannot `manage`/cancel/sign/edit; share/unshare audit context;
  notice resend; delegated PDF/sensitive PDF audit; delegated sensitive-view
  audits on order-list/recent/awaiting-review/alert-list/PDF (only order detail
  asserted); release notification to delegates; delegated review and
  on-behalf field/audit; exact `start_at==now`/`end_at==now` boundaries;
  `lab_results_and_alerts=false`/overlap edge cases; admin/department-head
  delegation creation/revocation; listing/candidates/covering aliases; default
  sensitive opt-out; cached-vs-derived status; sensitive delegate ack;
  configured-recipient object access.
- **Settings/recipient rules:** default chain timeout/channels; malformed stored
  chain fallback+warning; validation of repeat/overdue values; completely
  untested `covering_doctor`, `role:doctor`, `user:<uuid>` rules; broader
  unknown-role/user-rule rejection; inactive recipient skips; settings audit
  details/persistence.
- **Escalation behavior:** **pending-alert reassignment to delegator on
  revoke/expiry completely untested**; scheduled-job expiry+reassignment;
  not-reached/repeat/failure audit details and early-repeat timing; queue
  serialization fields/filters; full acknowledgment audit context;
  department-head access to admin-closures; amendment-closure escalation row/
  notification resolution/covering recipients; re-escalation details of new
  amended alerts.
- **Review:** review persistence fields (`reviewed_by_id`,
  `reviewed_on_behalf_of_id`, `review_note`); review audit; delegated review;
  awaiting owner/sensitive-lock/sensitive-scope visibility; lab-manager
  overdue response/null threshold; non-gating check only asserts order GET (no
  trends/billing/release assertions); `/lab/results/<id>/review` alias.
- **UI/authorization:** no React component tests for any new doctor/lab/admin
  UI additions; new routes absent from route smoke test; new frontend API
  client wiring untested; authorization matrix covers only 8 method/URLs and
  omits new aliases (`/doctor/delegations*`, delegation-candidates, covering
  aliases, `/admin/lab-escalation-settings`, revoke, alert/ack object auth,
  report download/resend, `/lab/results/<id>/review`, recent released); no
  automated assertion that providers remain console-only.

## Test-quality notes / defects

- No new product defect was fixed (per Step 14 scope). Existing Step 13
  DEF-001 and earlier Step 12 findings remain open in their reports.
- **Test isolation observation:** `test_async_mode_falls_back_to_inline_when_the_broker_is_down`
  fails when the invoking environment exports `CELERY_BROKER_URL` pointing to a
  running Redis, because `Celery(broker=...)` can publish to the environment
  broker instead of the intentionally unreachable URL the test sets. It passed
  when run with service env unset; the test suite harness should unset/blind
  broker env for isolation, or the test should clear `CELERY_BROKER_URL` in
  its own environment/config. Not a product behavior defect.
- Harness restarts interrupted long-running parallel test commands and wiped
  `/tmp` state twice; no test/product source was lost (only temporary scratch
  scripts), and all evidence was written directly under `docs/.../evidence/step-14/`.

## Chat summary

- Step 14 regression/test-quality completed on `test/critical-e2e`: backend suite all 724 tests/65 files executed (712 passed, 12 skipped, 0 failed; one env-isolated test rerun passed) and frontend Vitest passed 17 files/74 tests; console sandbox active, no real messages.
- Manual smoke passed end-to-end: order `D0C82A7F` released and PDF-shared/unshared with patient, appointment booked/cancelled notifications SENT, partial appointment canceled, critical `25A3064B` admin-acknowledged on behalf with audit/closures list and 0 open alerts, rejected specimen `4309E1A8` created 0 alerts/observations then recollected/released 4.4 with 1 observation, and `/doctor` awaiting-review widget visible with 11 rows/screenshot.
- All 5 scratch mutations broke a targeted test and reverted to passing (a end-time ignored, b sensitive without flag, c per-run re-escalation, d critical-contact share gate skipped, e acknowledge audit `on_behalf_of` dropped).
- Spec-vs-suite gap analysis listed 56 untested/partially tested rules in `spec-gap-analysis.md` (notably audit/reassignment surfaces, recipient rules, UI component coverage, authorization matrix aliases, append-only/trigger and pre-existing migration data).
- State restored: 0 open alerts, escalation settings unchanged, clock real UTC, backend/frontend healthy; evidence in `docs/changes/e2e-critical/evidence/step-14/`; no product/test code changed.
