# Fix Batch 1 — Plan (D-01, D-02, D-03, D-04, D-05)

Status: **Step A only — no code or migrations changed.** Awaiting approval before
Step B. Branch to be created on approval as `fix/critical-batch-1` from the
current development branch `test/critical-e2e` (`15f82fa`, which includes the
covering-doctor feature commits and the E2E report). Note: local `main` is far
behind and does not contain the covering-doctor/feature code (`git log
main..HEAD` has 184 commits); cutting a fix branch from `main` would not reproduce
these defects. Remote is `origin` (SSH); each fix commit will be pushed after it
is committed, and nothing will be merged.

The batch is grouped as requested: **D-01** (critical→normal amendment migration +
string-length sweep + fail-safe), **D-02** (central alert creation/chain start +
self-healing), **D-03 + D-04** (one sensitive-scope access policy, shared
matrix/architecture commit), **D-05** (audit write sanitiser + read redaction).
D-03/D-04 are tightly coupled because both are fixed by the same action-aware
access policy; they can share one commit naming both IDs, with regression tests
split by defect.

## Test and fixture conventions for every defect

- **Sentinel fixtures**: a dedicated synthetic test fixture (no real names,
  values, phones or secrets) creates `ZZ-SENTINEL-TEST`, analyte
  `ZZ-SENTINEL-ANALYTE` (`ZZ-SENTINEL-ANALYTE` as parameter/display name, opaque
  internal code `zzs`), unit `ZZU`, and sentinel result values `7.7777` (normal)
  / `1.1111` (critical-low) where needed, with a sensitive variant flagged
  `is_sensitive=true`. Existing synthetic E2E fixtures remain untouched.
  Every test scans API responses, stored audit rows, notifications, payloads,
  exception/response bodies and application logs for the sentinel test name,
  analyte and value.
- Tests use only the console/sandbox notification adapter (`TestConfig` defaults
  and test env); no real messages.
- **Reproduce first**: commit/test creation order is (1) failing regression test
  against current code, confirmed failing for the reported error (D-01 must be
  run against disposable **PostgreSQL**, not only SQLite), (2) fix, (3) test
  passing, (4) full backend/frontend suites and sentinel scans.
- Test files proposed (names finalised during implementation):
  - `backend/tests/test_critical_alert_amendments.py` (D-01, D-02)
  - `backend/tests/test_sensitive_scope_policy.py` (D-03, D-04 matrix/actions)
  - `backend/tests/test_audit_sensitive_redaction.py` (D-05, writer + reader + UI
    API)
  - `backend/tests/test_string_length_contract.py` (D-01 sweep + model guard)
  - `backend/tests/test_architecture_guards.py` (D-01/02/03/04 architecture
    tests)
  - Extend `backend/tests/test_covering_doctor_escalation.py`,
    `test_covering_doctor_migration.py`, migration head assertions in
    `test_lab_reports_migration.py`, `test_lab_round2_migration.py`,
    `test_trends_migration.py`, `test_lab_catalog_bulk.py`.
  - Frontend tests under `frontend/src/lib/labDelegation.test.ts` /
    `frontend/src/routes/admin/audit-log` Playwright coverage as applicable.

---

## D-01 — Critical→normal amendment must close the open alert (HTTP 500 root cause and string-length class)

### Root cause (to confirm with the failing test)
- `backend/app/lab/delegation_models.py:116` defines
  `LabCriticalAlertEscalation.outcome = db.Column(db.String(32), nullable=False)`.
- `backend/app/lab/results.py::_close_amended_critical_alerts` (lines ~1437–1473)
  writes the 34-character literal
  `outcome="closed_amended_no_longer_critical"` into
  `LabCriticalAlertEscalation` and sets `action_taken`/`acknowledgment_note =
  "amended, no longer critical"`; `_release` calls `_close_amended_critical_alerts`
  only when an amendment is no longer critical and `verify_amendment` commits the
  whole release. PostgreSQL enforces `VARCHAR(32)` and raises `DataError:
  StringDataRightTruncation`; the transaction rolls back. SQLite default test
  database does not enforce VARCHAR length, so the existing suite misses it.
- After rollback, the old alert stays open, `verify_amendment` returns bare
  `500 INTERNAL_ERROR`, amendment remains `SUBMITTED`, item stays `VERIFIED`,
  trends do not capture the amended normal value, no closure audit/notification/
  closure row exists, and the old alert continues L2/L3 escalation.

### Failing test to write first (must fail before fix)
`test_critical_alert_amendments.py::test_critical_to_normal_amendment_closes_alert_and_captures_trends`
run with `MEDIFLOW_TEST_DATABASE_URL` pointing at a disposable migrated
PostgreSQL schema (also part of normal SQLite run after fix):
1. Create sentinel critical order/result and release it, leaving the alert open
   at L1; have an active A→B delegation so both doctors are result recipients.
2. Start an amendment, save the normal sentinel value `7.7777`, submit, record
   the amendment communication, verify as second senior.
3. **Before fix**: assert request reproduces **HTTP 500 / DataError** from
   `lab_critical_alert_escalations.outcome` > 32; assert rollback leaves
   amendment `SUBMITTED`, old alert open, no closure row/audit/notices, no
   normal observation. After fix the same test asserts:
   - HTTP 200; amendment `VERIFIED`/released, item `AMENDED`, new report
     generated; no duplicate alerts (still 1 alert for item);
   - old alert `acknowledged_at` set, `action_taken` and `acknowledgment_note`
     `"amended, no longer critical"`, closure `LabCriticalAlertEscalation` row
     with the canonical constant outcome, `audit lab.critical_alert_closed_amendment`;
   - escalation job run past L1/L2 timeouts returns `escalated: 0`, no L2/L3
     history/notifications;
   - open-alert API/list and banner data (doctor and active delegate) no longer
     include the alert; `lab.critical_alert_closed` notification to ordering
     doctor/covering delegate is value-free (no sentinel/name/value/test name);
   - trends default show new normal observation `final` and old observation is
     `amended` with `?history=1`; old observation not in default series.
4. Also write `test_critical_to_normal_amendment_is_atomic_fail_safe_and_retryable`:
   force an exception in the closure step (monkeypatch helper/audit writer),
   assert a clear retryable API error (not an opaque 500), rollback leaves
   amendment `SUBMITTED` and alert/history/chain intact, and retrying after
   clearing the fault succeeds with exactly one closure row, one closure audit
   and one notification set (no duplicates). Assert sanitised error logging/
   monitoring hook has no sentinel; amendment remains retryable.

### Planned fix
1. **Constants module** (`backend/app/lab/alert_constants.py`):
   - Define enums/constants for escalation outcomes, alert delivery states,
     closure/acknowledgement reasons and notification event names currently
     scattered in `results.py`, `escalation.py`, `reports.py` (at minimum:
     `NOTIFIED`, `FAILED`, `SKIPPED`, `REASSIGNED`, `NOT_REACHED`,
     `ACKNOWLEDGED`, `CLOSED_AMENDED_NORMAL`, `AMENDED_NO_LONGER_CRITICAL`).
   - Canonical short outcome code `closed_amended_normal` with enum/constant;
     keep a reader alias for legacy SQLite-only `closed_amended_no_longer_critical`
     (never rewrite stored rows). Human reason stays
     `"amended, no longer critical"`. Update all readers/UI labels.
2. **Migration `0023_widen_escalation_outcome.py`** (down_revision
   `0022_covering_doctor_escalation`):
   - Widen `lab_critical_alert_escalations.outcome` from `VARCHAR(32)` to
     `VARCHAR(64)` (headroom; 34-char legacy and new value fit).
   - PostgreSQL: direct `op.alter_column(..., type_=sa.String(64))`; increasing
     varchar length is metadata-only on PostgreSQL 16 (no table rewrite; brief
     table lock — verify lock behaviour/`pg_locks` during implementation). Do
     not use a batch table-copy on PostgreSQL. SQLite: `batch_alter_table` for
     tests/dev.
   - Downgrade: pre-check `MAX(char_length(outcome)) <= 32`; refuse with a clear
     error rather than truncate if any row exceeds 32, otherwise shrink safely.
     Migration round-trip test asserts head `0023`, column length 64, downgrade/
     upgrade both work on SQLite and Postgres copy.
   - Model metadata updated to `db.String(64)`; existing migration head
     assertions updated to `0023_widen_escalation_outcome`.
3. **Readers/UI**:
   - Grep all references to the old/new outcome, alert history serialization,
     queue/UI (`frontend/src/components/lab/ResultQueues.tsx` displays
     `entry.outcome` raw today), filters, reports, admin-closure list and
     exports; add a readable label helper in frontend (`labDelegation.ts` /
     `escalationOutcomeLabel`) showing “Closed — amended result no longer
     critical” for both canonical and legacy codes; add Vitest for labels.
   - Keep API history machine code; serialize readable label if API already
     exposes label fields; test all readers/history/admin-closure/export paths.
4. **Fail-safe on the safety path**:
   - Keep amendment verification/release, report/trends, alert closure, closure
     escalation row, audit and notifications in one transaction (all-or-nothing)
     as currently; ensure `_notify_amended_alert_closed` runs only after commit
     and does not roll back a committed amendment on notify failure.
   - Wrap critical alert closure/chain-start failures in a clear retryable
     `ApiError` (e.g. `503 LAB_CRITICAL_UPDATE_FAILED`,
     `"The critical alert update failed; nothing was changed — retry the amendment"`),
     rollback transaction, sanitised `current_app.logger.exception` with only
     action/error class/entity IDs (no values/test names), using the existing
     error logging/notification hook; no bare 500. Amendment stays `SUBMITTED`
     and retry is idempotent (dedupe keys and locks unchanged).
   - Add test forcing closure failure and retry (above).
5. **String-length sweep + honest test environment**:
   - Add `backend/app/common/string_limits.py`: SQLAlchemy `before_insert` /
     `before_update` listeners (propagated for all `String(length)` columns)
     that raise a clear length error in SQLite too, mirroring PostgreSQL.
   - Add `backend/tests/test_string_length_contract.py` that enumerates:
     - every model `String(length)` column (alert states, delivery states,
       outcomes, reasons, event types, channels, audit actions/entity types,
       learner/status enums, delegation statuses, notification fields);
     - every relevant constant/enum/literal written by code (`alert_constants`,
       `common/enums.py`, notification catalog event types/channels, audit action
       literals, delegation statuses) and fails if any value exceeds the column
       that stores it.
     - Run it against PostgreSQL as well as SQLite; fix every violation found and
       list all in the PR. Known violation: D-01 `closed_amended_no_longer_critical`
       (34 > 32). Sweep will check for any other hidden violations before
       declaring done.
   - **Test database/CI**: existing `TestConfig` defaults to SQLite in-memory;
     `MEDIFLOW_TEST_DATABASE_URL` switches `conftest` to PostgreSQL. Add a
     PostgreSQL CI job/workflow (no `.github/workflows` exists in repo today;
     add `.github/workflows/backend-postgres.yml` or documented CI equivalent)
     that runs migration upgrade + the critical-flow/amendment, sensitive-scope,
     audit-redaction and string-length modules against a disposable PostgreSQL
     service, plus the existing full backend/frontend suites on SQLite.
6. **Read-only data repair command** (`D-01 step 7`):
   - Add CLI command e.g. `flask report-stuck-critical-amendments` (read-only;
     no verify/release). Finds amendments currently `SUBMITTED` whose item has
     an open critical alert, reports count and rows (amendment ID, order ref,
     item ID, submitted_at, open alert ID/level; no values/test names); exit 0;
     no writes/audits/messages. Run on the Step 13/labelled DB copy and put
     output in the PR. Add fixture test that it reports a simulated stuck row
     without mutating it.

### Risks to existing behaviour
- Widening column is low-lock on PostgreSQL 16 but must be confirmed; downgrade
  refuses non-shrinkable data; old SQLite rows with old outcome remain readable.
- New canonical outcome string changes history API value; legacy alias + UI
  labels preserve readability; tests/consumers must be swept.
- Fail-safe may return 503 instead of 500 for critical code failures; only
  failures on critical-alert path change.
- Model length guard could expose other existing literal violations; fixes must
  be minimal and listed. Postgres CI adds test time but no product runtime.

---

## D-02 — Every alert creation path starts the chain

### Root cause (to confirm)
- `backend/app/lab/results.py::_release` (~line 1407) is the only direct
  `LabCriticalAlert(...)` constructor; `_release` flushes/audits the alert but
  never notifies. `verify_items` (~lines 1553–1555) calls `_notify_released` and
  `_notify_critical(alert)` only after `db.session.commit()`.
- `verify_amendment` (~lines 1559–1581) calls `_release` and commits the amended
  release/report but never calls `_notify_critical`/`start_alert_chain`; it only
  calls `_notify_amended_alert_closed`, which updates alerts already marked
  closed. So newly created amended alerts remain `delivery_state="pending"`,
  empty escalation history, zero notifications; the next escalation job starts
  from level 2. `start_alert_chain` (`app/lab/escalation.py:695`) is a separate
  function with its own `db.session.commit()`.

### Failing tests to write first
`test_critical_alert_amendments.py` (new) using sentinel critical values and
console adapter:
1. `test_critical_to_critical_amendment_links_alert_and_notifies_level1`:
   critical→still-critical amendment creates linked alert with
   `previous_alert_id`, immediately has L1 history + `lab.critical_result`
   notification to ordering doctor/delegate; no L1 skip; notification value-free.
   **Before fix fails** (`pending`, empty history, zero notifications; job
   creates only L2).
2. `test_normal_to_critical_amendment_creates_and_starts_alert`: normal→critical
   amendment starts new alert (no previous link) at L1 with notification/history.
3. `test_critical_to_normal_amendment_closes_old_alert_without_new_alert`:
   covered by D-01 test; assert no new alert and old alert closes/reason/trends.
4. `test_amended_alert_under_active_delegation_notifies_both_and_first_ack_wins`:
   active A→B delegation, amended critical alert notifies both (L1 rows), first
   ack (Dr A or Dr B in-scope) returns 200, second 409
   `LAB_ALREADY_ACKNOWLEDGED`; one ack audit/history; no duplicate alerts.
5. `test_double_submit_amendment_creates_one_alert_and_one_notice_set`: parallel
   verify of same amendment gives one 200/one 409 `LAB_AMENDMENT_LOCKED`, only
   one linked alert/one L1 notification set.
6. `test_self_healing_job_starts_level1_once_for_old_pending_empty_alert`:
   fixture creates open amended alert with empty history/pending and old
   released_at; job after grace starts L1 once, records recovery audit/row,
   does not advance L2 in same run; next job after L1 timeout advances L2; second
   run does not send duplicate L1.
7. `test_architecture_claim_alert_constructed_only_in_open_critical_alert`:
   static AST/grep test fails before refactor because `LabCriticalAlert(` is in
   `_release`; after fix only inside `open_critical_alert`; asserts release,
   amendment and any other creation site call `open_critical_alert`.

### Planned fix
- Add `backend/app/lab/alert_lifecycle.py` with one entry point
  `open_critical_alert(order_item, source, linked_alert=None, actor=None, when=None, ...)`
  that:
  - creates the `LabCriticalAlert` row (only constructor site), links
    `previous_alert_id` when requested, writes sanitized `lab.critical_alert_raised`
    audit, and starts the chain at level 1 using the same existing `_notify_level`
    rules (ordering doctor + active eligible delegates, sensitive-aware);
  - refactor `start_alert_chain` to work within the caller's transaction (e.g.
    `commit=False` parameter / caller commits once) so alert creation + chain
    start + release/amendment stay all-or-nothing;
  - has release path (`_release`/`verify_items`) and amendment path
    (`verify_amendment`) both call only this function; no `_notify_critical`
    ad-hoc path remains for creation; any test/helper creation must use it.
  - Verify no duplicate notifications on retry (deterministic dedupe keys and
    existing notification dedupe; retry after committed failure does not create
    another alert due unique `(item_id, amendment_id)` constraint and lock).
- Escalation job (`run_critical_escalations`/`_advance_chain`):
  - Invariant: never advance to L2 unless a level-1 `LabCriticalAlertEscalation`
    row exists for the alert. Before advancing, if an open alert has no history
    or `delivery_state=="pending"` past a short grace period (constant, e.g.
    2 minutes; tests inject `now`), call the same shared L1 start path once,
    record an audit/row `lab.critical_alert_chain_recovered` (sanitized), set
    `last_notified_at` to now and return without skipping to L2. Subsequent
    job after L1 timeout advances normally. If history already has L1, never
    re-send L1.
- **Data repair command** (`D-02 step 4`): CLI command
  `flask backfill-amended-alert-chains [--dry-run]` (idempotent; default
  dry-run or explicit `--apply`; count report) finds open alerts with
  `amendment_id IS NOT NULL`, empty escalation history and starts level 1 via
  the same helper; skips alerts that already have history (no duplicates);
  sanitized output; add dry-run/apply tests. Run on DB copy with pre-existing
  data and record counts in PR.
- Sensitive amended alerts: creation/L1 uses sensitive-aware recipient rules and
  value-free notification/templates; assert sentinel never appears in
  notifications/deliveries/audit/logs. D-03/D-04 gates apply to subsequent
  acknowledge/review/share actions.

### Risks
- Moving chain start into the release/amendment transaction changes commit
  boundaries; must preserve all-or-nothing release/amendment and report/trends
  behavior, and ensure notification DB writes roll back with failed release.
- Removing `_notify_critical` post-commit call must not double-send or drop
  existing release notifications; full existing suite/mutations guard.
- Self-healing gives old pending empty alerts a fresh L1 notice once (desired
  repair) and may alter escalation timing for those stale alerts; audit/log it
  and never duplicate alerts with existing history.
- Data repair applies only amended open alerts with no history; no modifications
  to already-notified alerts.

---

## D-03 + D-04 — Enforce sensitive scope in the single access function

### Root causes (to confirm)
- `backend/app/lab/access.py::can_act_for_order`:
  - checks `action == "sensitive"` only for the sensitivity-capability query;
    every other action (`view`, `review`, `acknowledge`, `share`, `unshare`,
    `manage`) has separate branches. Admin returns True before sensitivity
    checks; lab roles True; doctor delegate allowed for
    `("view","acknowledge","review","share","unshare")` based only on active
    delegation, never checking `include_sensitive_results` for actions on
    sensitive orders.
  - `delegation_acting_for` only filters sensitive when action string is
    `"sensitive"`.
- D-03 acknowledgement:
  - `results.py::get_alert_for`/`_can_access_alert` allows configured chain
    recipients (`user:` rule) in addition to `can_act_for_order`; route
    `acknowledge_alert` calls `get_alert_for` and `acknowledge_alert` has no
    sensitive-scope refusal (only computes `delegation_acting_for(..., action =
    "sensitive" if item.is_sensitive else "view")`, which is None for a
    no-scope delegate). It accepts acknowledgement, sets `on_behalf_of` but
    `delegation_id=null`, records `acknowledged` history and resolves
    notifications, stopping escalation.
  - `serialize_alert` returns `test_name` when `can_see_sensitive` true; an
    in-scope delegate's `acknowledge` response exposes the test name without
    writing a new `lab.sensitive_result_view` audit row.
- D-04 direct actions:
  - `reports.py::unshare_order` calls `_can_manage_order(order, actor,
    "unshare")` → `can_act_for_order` no sensitive check; admin/no-scope
    delegate can revoke sensitive shares.
  - `reports.py::resend_notice` calls `_can_manage_order(order, actor)` with
    default `"share"` (no sensitive check); admin/no-scope delegate can resend
    sensitive notice.
  - `results.py::review_order` calls `get_order_for(..., "review")`; no
    sensitive check; no-scope delegate can mark a sensitive order reviewed.
  - `share_order`/`report_for_download` already enforce sensitive manually
    (these PASS behaviors must stay).

### Failing tests to write first
1. `tests/test_sensitive_scope_policy.py::test_acknowledge_sensitive_alert_requires_sensitive_scope_and_keeps_escalation`:
   - Active A→B delegation with `include_sensitive_results=false`; configure
     chain L1 `user:<Dr B>` and release sentinel sensitive critical alert; Dr B
     receives value-free notification and masked alert list (`Restricted test`,
     no sentinel). **Before fix** Dr B ack returns 200 and stops chain.
   - After fix: Dr B ack returns **403** (no state change: alert remains open,
     `acknowledged_at` null, no ack audit/history, notifications unresolved,
     no `delegation_id:null` on_behalf audit); job past timeout continues L2 to
     admin/department head and notification is value-free. Same for admin on
     sensitive clinical acknowledge (403) with ordering doctor/in-scope
     delegate positive control (200).
   - In-scope delegate (separate sensitive delegation) ack 200; response contains
     no sensitive test name/sentinel/values; DB gets correct
     `lab.sensitive_result_view` audit (if view path is invoked/audited), ack
     audit has actor + on_behalf + delegation_id.
2. `test_delegated_on_behalf_requires_delegation_id` / audit scan:
   - Scan every `AuditLog` row after exercise; assert no doctor-delegated
     on-behalf audit row has `on_behalf_of` set with `delegation_id=null`.
   - **Conflict to resolve while preserving PASS**: Step 7 PASS requires admin
     closure audit to have `on_behalf_of=Dr A`, `delegation_id=null`,
     `admin_closure=true`; chain recipient/department-head actions can also be
     on-behalf without a delegation. Proposed invariant: enforce
     `on_behalf_of ⇒ delegation_id` in the audit writer for **delegated doctor
     actions** (`actor.role == DOCTOR` and actor != ordering doctor acting via
     delegation); admin closure and explicitly authorized chain-recipient
     on-behalf retain `delegation_id=null` (labelled `admin_closure`/chain
     recipient) as reported PASS. The scan test explicitly allowlists those
     documented non-delegated on-behalf cases and fails on any undelegated
     doctor delegate on-behalf. Flagged below for human confirmation.
3. `test_sensitive_direct_review_requires_scope_and_stays_awaiting`:
   - Active no-sensitivity A→B delegation; release sensitive order; **before
     fix** Dr B `POST /lab/orders/{id}/review` returns 200 and sets
     `reviewed_at`; after fix 403/404 (consistent with view denial) with no
     `reviewed_at`/audit change; sensitive order remains in ordering doctor's
     awaiting-review list; in-scope delegate can review with on-behalf audit;
     unrelated doctor/admin/receptionist/cashier/pharmacist/patient denied.
4. `test_sensitive_unshare_and_resend_require_same_scope_as_share`:
   - Active sensitive share as ordering doctor; **before fix** no-scope delegate
     and admin unshare/resend return 200 (and alter share/notification/audit);
     after fix both return 403 (no revoked share, no resend, no audit state
     change) while ordering doctor and in-scope sensitive delegate succeed
     (delegate audit on_behalf/delegation id; value-free notice). Non-sensitive
     admin/delegate behavior stays as existing PASS.
5. `test_sensitive_scope_matrix_actions_x_roles_x_item_type` parametrised:
   - Roles: ordering doctor, in-scope delegate, no-scope delegate, unrelated
     doctor, admin, lab technician, senior lab tech, lab manager, receptionist,
     cashier, pharmacist, patient, unauthenticated.
   - Actions/endpoints: view order/results/report/PDF, review, acknowledge alert,
     share, unshare, resend notice, print/export (lab worklist/PDF/CSV where
     applicable), add-note (communication/review/ack note action as applicable).
   - Item types: ordinary vs sensitive sentinel test. Assert expected HTTP
     status (401 unauth, 403/404 masked per existing contract, 2xx allowed) and
     no state change on denial (DB rows/audit/share/review/alert unchanged).
   - Before fix matrix fails on D-03/D-04 cells; after fix all pass. Verify
     existing Step 4 leak surfaces still pass: trends/patient record/search/
     PDF/print/exports/widgets/notification content contain no sentinel for
     non-authorized roles; in-scope audit rows carry both identities.
6. `tests/test_architecture_guards.py::test_lab_route_access_function_action_map`:
   - Static route inspection/AST over lab order/result/report/alert routes:
     fail if any route does not call/route through `can_act_for_order` (or
     approved helper `get_order_for`, `_can_manage_order`, `_can_access_alert`)
     with a named action; fail on direct `order.doctor.user_id` comparisons
     outside `access.py`/documented allowlist; test fails before fix if new
     action map/route coverage missing (existing missing access calls in new
     actions will be updated).
   - Ensure action constants/enums centralised (no string drift).

### Planned fix (one central access policy)
- `app/lab/access.py`:
  - Introduce action constants/enums:
    `view`, `review`, `acknowledge`, `share`, `unshare`, `resend`, `print`,
    `export`, `add_note`, `manage`, plus `sensitive` capability query kept for
    backward compatibility/serializer masking.
  - Central `can_act_for_order(user, order, action, now=None)` policy table:
    - Resolve item/order sensitivity (`order_has_sensitive_items(order)` for
      actions requiring sensitive scope; keep `sensitive` query semantics as-is
      for serializers). For any action on an order containing sensitive items:
      allowed clinical actions only for ordering doctor or active direct
      delegate with `include_sensitive_results=True`; lab roles keep their
      existing lab-side actions (view/worksheet/print/export per existing
      routes; no new permissions); admin/no-scope delegate/unrelated
      doctor/other roles denied **403/404 as per endpoint contract** for
      clinical actions; specifically admin on-behalf share/unshare/resend/
      review/acknowledge sensitive denied; existing admin non-sensitive
      share/unshare/list/closure behavior preserved; document existing admin
      rule list in PR/plan as requested.
    - Non-sensitive behavior unchanged for all currently PASS paths (ordering
      doctor, active delegate `view/review/acknowledge/share/unshare` + existing
      resend default, admin share/unshare/closure, lab roles, unrelated denied).
    - `delegation_acting_for(user, order, action)` must return only the
      delegation authorizing the action (filter sensitive on in-scope actions);
      `can_act_for_order` returns False for inactive/out-of-window/revoked and
      unchanged window boundary.
  - Add helper `require_sensitive_scope`/`can_view_sensitive` used by
    acknowledge/review/serializers/audit; keep existing `can_see_sensitive`
    callers.
- D-03 acknowledge:
  - `get_alert_for`/`_can_access_alert`: retain masked read/list access for
    chain recipients as appropriate, but `acknowledge_alert` first checks
    `can_act_for_order(actor, order, "acknowledge", now)` and if item sensitive
    requires ordering doctor or in-scope delegate; everyone else (including
    admin/chain-recipient doctor without scope) → 403 `FORBIDDEN`, before any
    mutation/history/resolution/audit; timers untouched and next job escalates.
  - For successful delegated ack, require non-null `delegation_acting_for(...,
    "sensitive")` and pass `delegation_id`; enforce audit helper invariant (with
    the admin/chain-recipient exception above); response serializer masks
    sensitive test name/values unconditionally for sensitive alerts (or uses
    scope-masked serializer; no sentinel); write `lab.sensitive_result_view`
    audit whenever a delegated/in-scope sensitive view path exposes/returns
    sensitive data (including normal alert/detail/list/report/PDF views; add
    audit call in acknowledge only if response exposes sensitive data; test
    counts before/after and asserts no audit gap).
- D-04 direct actions:
  - `reports.py::unshare_order`/`resend_notice` require explicit
    `"unshare"`/`"resend"` access via central policy (share-like sensitive
    requirement); preserve reason validation/audit fields; no-scope delegate and
    admin sensitive get 403; ordering doctor/in-scope delegate allowed.
  - `results.py::review_order`: use `"review"` action requiring same scope as
    view; no-scope delegate rejected; in-scope delegate succeeds with
    on_behalf/delegation audit; ensure order remains awaiting for scoped
    clinician until reviewed.
  - Update all route/helper call sites to named actions; maintain existing
    share/report-download sensitive checks but route through shared policy
    (no duplicate endpoint-specific bypass).
- Matrix and architecture tests added permanently; run Step 04/12 re-verification
  and all other sensitive surfaces (trends, PDF/print, search, exports, widgets,
  notification content) for sentinel absence.

### Risks
- Behavior changes are intentional for sensitive actions: admin/no-scope
  delegate currently getting 200 on sensitive unshare/resend/review/ack now
  403; sensitive alert admin closure 403; check existing tests and update only
  tests that encoded the bypass (do not weaken PASS assertions). Non-sensitive
  paths must remain unchanged; run full suites and Step 12 matrix/IDOR/privilege
  reverify.
- Audit invariant vs admin closure/head PASS nuance above needs confirmation;
  safest implemented behavior preserves documented admin closure/head audit
  shape and rejects delegate on_behalf without delegation.
- Added read audits must not duplicate rows/break existing audit counts; serializer
  response masking must not break UI that expects test name; UI fetches through
  audited normal view as specified.
- Access function centralization could miss a route; architecture guard +
  full API matrix cover.

---

## D-05 — Audit entries must not carry sensitive result data

### Root cause (to confirm)
- `backend/app/common/audit.py::record_audit` stores caller `before`/`after`
  JSON verbatim. Lab result call sites in `backend/app/lab/results.py` pass
  `_entry_snapshot(row)` / `row.snapshot` / results dicts containing
  `value_numeric`, `value_text`, `entered_value`, `flag`, `parameter`/analyte
  names, units, test names and comments (`lab.result_draft_saved`,
  `lab.amendment_draft_saved`, `lab.results_submitted`,
  `lab.results_verified`, `lab.results_released`, `lab.amendment_submitted`,
  `lab.amendment_verified`, `lab.result_plausibility_override`,
  `lab.result_delta_acknowledged`, `lab.result_draft_discarded`, etc.).
- `app/audit/service.py::serialize_audit` returns raw `before`/`after` to
  `/admin/audit-events` (`app/audit/routes.py`, admin role) and admin dashboard
  `app/admin/service._recent_audit`; frontend
  `frontend/src/routes/admin/audit-log.tsx` renders
  `JSON.stringify(selected.before/after, null, 2)` in the audit modal. Admin
  can thus see raw sensitive values/test name/analyte despite masked order/PDF.

### Failing tests to write first
`tests/test_audit_sensitive_redaction.py` using sentinel sensitive fixture:
1. `test_new_sensitive_result_audits_contain_no_sentinel_but_keep_traceability`:
   - Save draft, submit, verify/release, start/save/submit/verify critical
     sensitive amendment; scan every `AuditLog` row (new after fix) for
     sentinel value `7.7777`/`1.1111`, sentinel test name `ZZ-SENTINEL-TEST`,
     analyte `ZZ-SENTINEL-ANALYTE`, unit/test name; assert 0. Assert audit rows
     still contain action, actor, entity IDs, parameter code/result ID, status
     transitions, `value_changed`/field names needed for traceability.
   - **Before fix** fails because `lab.results_released`,
     `lab.results_submitted`, `lab.results_verified`, draft/amendment events
     contain sentinel values/names.
2. `test_audit_api_redacts_sensitive_payloads_for_all_roles`:
   - Admin `GET /admin/audit-events` response has no sentinel test/value/analyte
     anywhere; doctor/lab role requests (403 or authorized serializer if exposed)
     contain no sentinel; scan notification/delivery payload/body and logs too.
   - Filter/action/entity queries still return identifiers/state; API does not
     leak via `q`/filters/export CSV (CSV metadata only).
3. `test_legacy_sensitive_audit_row_is_redacted_on_read_without_mutation`:
   - Insert an old-format AuditLog row labelled legacy with sentinel values/test
     name/analyte via fixture; read admin API and UI; response/UI hidden; raw DB
     row remains byte-identical/unchanged (append-only, no rewrite); evaluate
     redaction works for `lab_order_item`/`lab_result`/amendment entity types.
4. `test_audit_modal_hides_sensitive_sentinels` (Playwright against running
   frontend/backend or model/serializer + UI test): admin audit log filter/view
   modal selects legacy/new row; modal text does not contain sentinel; shows
   redaction label; before/after safe fields render (IDs/state).
5. `test_non_sensitive_prd_before_after_values_remain` (only if PRD decision
   retains non-sensitive values): non-sensitive sentinel audit before/after
   still contains required values for AUD-1; if product chooses no values
   generally, adjust policy and note in PR; no sensitive leak either way.
6. Log scan test/script: run application log scan for sentinels and report
   categories behind previous 61 hits (test value/draft/notify patient names);
   assert newly generated logs/captured console outputs contain no sentinel
   test name/analyte/value; note existing console adapter patient names are a
   separate known template issue (Step 14 D-19, not this batch).

### Planned fix
1. **One audit payload sanitiser** `backend/app/audit/redaction.py`:
   - `sanitize_audit_payload(action, entity_type, entity_id, payload)` used by
     `record_audit` before constructing `AuditLog` for all lab result/order/
     amendment events.
   - Sensitive order/result events: allowlist/project only identifiers and
     state/field metadata: `item_id`, `order_id`, `result_id`,
     `amendment_id`, `parameter_code` (opaque internal code, not display name),
     `version_number`, `status`/transition fields, `value_changed` boolean,
     `field_names`, `flag_changed`/reason codes, actor/delegation context,
     timestamps, communication metadata excluding free-text/result values.
     Never write results snapshots, `value_numeric/value_text/entered_value`,
     `unit`, `test_name`, `catalog`/`parameter.name`/analyte, flags derived from
     value, interpretation/comment text or any raw result-bearing key. Free-text
     notes that may contain values are reduced to presence/reason code for
     sensitive events.
   - For non-sensitive orders: PRD AUD-1 explicitly requires before and after
     values, so retain sanitised non-sensitive before/after values (documented
     in plan/PR; no sensitive values); optional open decision whether to remove
     values from all release/submitted audits as product policy.
   - Use the same function from all lab result/amendment call sites; audit
     helper also accepts `viewer` only for serialization.
2. **Read-time redaction**:
   - `app/audit/service.py::serialize_audit(item, viewer=None)` and readers
     (`app/audit/routes.list_audit_events`, `app/admin/service._recent_audit`)
     call `redact_audit_payload(item, viewer)` before response.
   - Determine sensitivity from entity (`LabOrderItem.is_sensitive`, linked
     `LabResult`/amendment/order) and apply role+sensitive-scope rule equal to
     normal clinical endpoints: admin/out-of-scope gets sensitive fields
     replaced with `{"redacted": true, "reason": "sensitive_result"}`/safe
     metadata; ordering doctor/in-scope delegate/lab roles according to policy
     (safest default per task: no sensitive value response in admin audit API;
     all viewers get redacted legacy/new sensitive values unless explicitly in
     scope). Existing `export_csv` already excludes before/after; preserve and
     test no sentinel.
   - Keep `AuditLog` immutable; do **not** edit/delete/rewrite stored rows.
   - Frontend `audit-log.tsx`: server returns redacted data; add explicit
     redaction rendering (e.g., label `Sensitive result details redacted` instead
     of raw JSON for redacted nodes) and test modal/Playwright never shows
     sentinel; avoid any client fallback that prints raw unredacted values.
3. **Legacy rows / open decision**: read-time redaction covers old stored rows.
   Add clearly labelled PR **open decision**: whether to run a controlled scrub
   migration for already-stored sensitive audit values (conflicts with AUD-4
   immutability); no migration/scrub in this batch pending human decision.
4. **Log scan**: add/extend scan script/evidence to search sentinel values/test
   names/analytes and prior 61-hit categories across backend/worker/beat/frontend
   logs; sanitize new error logs; list count/results in PR and re-verification.

### Risks
- PRD AUD-1 wants before/after values; retaining non-sensitive values while
  stripping sensitive is the compatibility choice; if product decides all lab
  result audit values must be stripped, only audit payloads change, not result
  data/trends/reports. Flag as decision.
- Audit API/serializer performance: resolving entity sensitivity per row could
  add queries; batch/preload or cache in request; test with existing pagination.
- Legacy rows remain raw in DB by design (immutability); read redaction must be
  comprehensive across API, dashboard recent audit and UI modal; add tests for
  all read surfaces.
- UI redaction must not hide unrelated safe audit info; tests check identifiers/
  transitions remain visible.
- Log scan may find patient names in notification console logs (separate
  Step14 D-19 issue); report separately, do not weaken this batch.

---

## Step C re-verification plan (after fixes)

1. Re-run original verification steps covering D-01..D-05: Step 01 §4 sensitive
   checks/ownership; Step 04 sensitive result flows/leaks; Step 08 amendment
   flows; Step 12 matrix/IDOR/privilege/audit/log scan; plus Step 05 timeout/
   reassignment and Step 06 failure flows, on (a) fresh throwaway DB and (b)
   existing-data PostgreSQL copy (e.g. Step 13 `step13_rollback`/pre clone).
   Record results in `docs/changes/e2e-critical/fix-batch-1-reverify.md`.
2. Test-the-tests mutations (temporarily, then revert):
   - (a) remove chain start from amendment path → D-02 test fails;
   - (b) remove sensitive-scope check for unshare → D-04 matrix/regression test
     fails;
   - (c) put result values back into audit payload → D-05 sentinel/DB/API/UI
     test fails.
3. Run full backend suite (SQLite default + Postgres-targeted modules), full
   frontend suite (Vitest + Playwright audit modal if added), string-length
   sweep, architecture tests; confirm no real messages (console providers only)
   and no sentinel in API/DB audit rows/logs/notifications.
4. Run data repair dry-run/report commands on the DB copy and include output in
   PR description; no automatic verify/release.

## Open decisions to carry into PR (implement safest meanwhile)
- Who may acknowledge a sensitive alert besides ordering doctor/in-scope
  delegate (implemented default: nobody else; escalation continues).
- Whether a chain ending with nobody able to acknowledge sensitive alert should
  notify lab manager (recommended yes, keep alert `not_reached`).
- Whether to scrub already-stored sensitive values from legacy audit rows
  (immutability conflict; default read-time redaction, no rewrite).
- Whether admins should ever see result values in the audit log (default: same
  sensitive/role rules as elsewhere; admin cannot see sensitive values).
- **D-03 invariant nuance**: `on_behalf_of ⇒ delegation_id` for delegated doctor
  actions vs preserving admin-closure/authorized-chain-recipient `on_behalf_of`
  with `delegation_id=null` as reported PASS (Step 7). Confirm/clarify before
  enforcing globally.
- **D-05 PRD AUD-1 nuance**: retaining non-sensitive before/after values while
  redacting sensitive events vs stripping values from all lab result audits.
- **Branch base**: `test/critical-e2e` recommended/required to contain feature
  code; confirm if a different dev branch should be used instead of local
  `main`.

## Proposed commit grouping (for approval)
1. `fix(lab): close critical alerts when amendment becomes normal (D-01)` —
   constants, migration 0023, fail-safe error handling, UI outcome label,
   string-length model guard/sweep test, Postgres CI job, read-only stuck-
   amendment report command, D-01 tests.
2. `fix(lab): start alert chain for every critical alert creation (D-02)` —
   `open_critical_alert` central creation/chain, transaction refactor, escalation
   invariant/self-heal, backfill command, D-02 tests/architecture guard.
3. `fix(lab): enforce sensitive scope for alerts and reports (D-03, D-04)` —
   central action-aware access policy, acknowledge/review/unshare/resend fixes,
   audit helper invariant, matrix/architecture tests.
4. `fix(audit): prevent sensitive result data in audit logs (D-05)` — write
   sanitiser, read-time redaction, UI rendering, sentinel/log-scan tests.
5. `docs(e2e): record fix batch 1 re-verification` — Step C report/evidence and
   PR description with decisions/repair outputs/behaviour changes.

Stop here — no code, tests, migrations, branch or commits changed.
