# Step 14 — spec vs test-suite rule coverage gap analysis

Source spec: `docs/changes/covering-doctor-escalation.md` (including its 11-point
delivery check and verification list). The spec has no literal `## Tests`
section, so every rule in the schema, access, escalation, review, UI and
verification sections was compared against the real backend/frontend suites.

## What the suite does cover (summary)

- Delegation window (scheduled/active/revoked/expired), overlap refusal on the
  same active scope, no chaining, delegate cannot create/revoke for delegator,
  history retained after revocation, delegated share/unshare and acknowledgement.
- Sensitive hidden by default on order detail and alert list; explicit sensitive
  delegation grants order-detail access and writes `lab.sensitive_result_view`
  with actor/`on_behalf_of`/`delegation_id`; sensitive alert not sent to a
  non-sensitive delegate.
- Create/expire notifications to both doctors; delegation create/revoke/expire
  audits; required action-note flag; admin closure requires note and appears in
  admin-closures; non-head doctor refused admin-closures.
- Default chain shape, timeout escalation, department-head skip with recorded
  reason and continuation to admin, ack stops chain, no duplicate per level;
  no-address and provider `FAILED` immediate escalation; exhausted chain
  `not_reached` + lab-manager notification + repeat with interval configured and
  no repeat when `None`; no-clinician warning; invalid settings sample.
- Amendment close (reason `amended, no longer critical`, audit
  `lab.critical_alert_closed_amendment`, closed notification) and amendment
  that stays critical (linked `previous_alert_id`, no dedupe suppression).
- Awaiting-review own + covered ordinary results, covering label, age, overdue
  threshold and flag, sensitive-only exclusion for non-sensitive delegate,
  own-doctor review action and removal from awaiting list, overdue-review admin
  access and doctor 403.
- Existing release-time `LabCriticalCommunication` gate and critical share
  contact-confirmation gate (`test_lab_results.py`, `test_lab_reports.py`).
- Frontend helper unit tests for recipient-rule labels, review age, delivery
  state badges, delegation status tone, alert summary, and escalation-settings
  role permission.
- Migration round trip on a fresh SQLite DB: tables/columns and notification
  rule rows for the five new events.

## Untested rules (exhaustive list)

### Schema and migration

1. **Full `doctor_delegations` shape/constraints** — migration test asserts only
   table existence, not every column (`revoked_by_id`, `revoked_at`,
   `revoke_reason`, `created_by_id`, `lab_results_and_alerts`,
   `include_sensitive_results`, `status`) or the DB check constraints
   (`end_at > start_at`, `delegator_id <> delegate_id`, status enum).
2. **Append-only `lab_critical_alert_escalations` enforcement** — no test raises
   on SQLAlchemy update/delete or DB `UPDATE`/`DELETE`/`TRUNCATE` triggers (SQLite
   or PostgreSQL), nor verifies trigger install on upgrade and removal on
   downgrade. Only table existence is checked.
3. **Upgrade with pre-existing data** — round trip starts from an empty SQLite
   file. No automated test upgrades a DB already containing critical alerts,
   lab orders, observations or notifications (backfill/defaults of new columns).
   The dev/pre-existing PostgreSQL upgrade was only run operationally (Step 13,
   where DEF-001 records 0 newly seeded notification rules/templates on that
   upgraded DB).
4. **`departments.head_user_id` admin workflow** — no API or UI test for the
   admin department-head selector/write endpoint; tests set `head_user_id`
   directly on the model or check the migration column only.
5. **Default values on existing/new alert rows** — `current_level`,
   `delivery_state`, `current_recipient_id`, `last_notified_at` defaults for
   pre-existing rows are not asserted by the migration test.
6. **Notification templates** — migration test checks `notification_rules` for
   the five new events, but not `notification_templates` rows/content.
7. **`lab.delegation_revoked` notification delivery** — create and expiry
   notifications are asserted for both doctors; revocation notifications are
   never asserted.
8. **Covering-for placeholder and no-leak rule on new notifications** — no test
   asserts `covering_for` text placeholder is rendered in a critical/delegated
   notification, nor that covering-delegate/escalated/not-reached/closed/amended
   notifications omit result values and test names. (Only the own-doctor
   `lab.critical_result` notification/payload is checked by the existing test.)

### Delegation access (`can_act_for_order` call sites)

9. **Single access path architecture/grep test** — spec says all ownership call
   sites are covered by grep/architecture tests; no such test exists (nothing
   asserts no route/service compares `order.doctor.user_id` instead of
   `can_act_for_order`).
10. **`manage` action is own-doctor only** — no test that a covering delegate is
    denied order/item cancel, sign, edit, manage, or other `_is_own` operations.
11. **Share/unshare audit context** — delegate share/unshare succeeds, but the
    audit rows' `on_behalf_of` and `delegation_id` are not asserted.
12. **Report notice resend** — delegated/admin `POST /lab/orders/<id>/report/resend`
    access, action and audit are untested.
13. **Delegated report PDF download / sensitive audit** — no test downloads a
    report PDF as a delegate, including a sensitive PDF under sensitive scope,
    or asserts the delegated `lab.sensitive_result_view` audit for PDF download.
14. **Delegated sensitive-view audits on every listed surface** — only order
    detail is asserted. Order list, recent released, awaiting-review, alert list
    and report PDF delegated sensitive-view audits are not asserted.
15. **Release care notification to delegates** — `_notify_released` inclusion of
    eligible active delegates (and sensitive exclusion) is untested.
16. **Delegate review action** — no test has a covering delegate review the
    delegator's order, sets `reviewed_on_behalf_of_id`, or audits owner/delegation
    context.
17. **Exact boundary seconds** — `start_at == now` allowed and `end_at == now`
    denied are not tested (only start in past/future and past end).
18. **Scope flag and overlap edge cases** — `lab_results_and_alerts=false`
    behavior, overlap with scheduled/ended/revoked windows, and overlap with a
    different scope are untested. Only one active same-scope overlap is tested.
19. **Admin/department-head delegation management** — actual creation/revocation
    by admin or department head (allowed roles, validation, creator/audit
    fields), and non-head doctor refusal, are untested; only one doctor's
    create/revoke and a permission `!=403` matrix row are tested.
20. **Delegation listing/candidates/covering aliases** — `/lab/delegations`
    filters (`delegator_id`, `delegate_id`), `/lab/delegation-candidates`
    filtering, empty/history states and `/doctor/*` alias routes are untested.
21. **Default sensitive opt-out when omitted** — helper always sends an explicit
    `include_sensitive_results` bool; model/API default `false` on omission is
    untested.
22. **Cached status vs derived status** — `stored_status` transitions
    (`scheduled -> active`, expiry sets `ended`) and a deliberately stale cache
    yielding correct derived access/status are not asserted; expiry test checks
    audit/notification but not status cache.
23. **Sensitive alert acknowledgement** — delegate with sensitive scope
    acknowledging a sensitive alert, and non-sensitive delegate direct
    acknowledge/access denial on a hidden sensitive alert, are untested.
24. **Configured chain recipient object access** — object-level alert access/ack
    is tested for ordering doctor, delegate and department head; not for
    `role:doctor`, `role:admin`/user-target direct queue access, or
    `covering_doctor` recipients.

### Escalation settings and recipient rules

25. **Default chain timeout/channels** — tests assert default recipient rules
    only, not level 1 timeout from `critical_escalation_minutes`, channels
    (`in_app`/`whatsapp`/`sms`), level 2 `timeout=null`/`in_app`, or default
    flags/warning emptiness.
26. **Malformed stored chain fallback** — no test stores malformed JSON/shape
    and verifies fallback to default plus warning.
27. **`repeat_interval_minutes` validation** — positive/null functional paths
    are tested; invalid values (0/negative/non-int) are not.
28. **`unreviewed_overdue_minutes` validation and null behavior** — threshold
    configured is tested; invalid values and `null` (no overdue threshold) are
    not.
29. **`covering_doctor` recipient rule** — completely untested (resolution of
    active covering doctors, sensitive filtering, skip reasons).
30. **`role:doctor` recipient rule** — completely untested.
31. **`user:<uuid>` recipient rule** — completely untested (valid active user,
    malformed UUID, missing/inactive user).
32. **Unknown/unsupported recipient-rule rejection breadth** — only
    `role:patient` is rejected; unknown literal rule, malformed `user:` rule,
    and other disallowed roles (receptionist, cashier, lab_manager, technician,
    senior) are untested.
33. **Inactive/unresolvable recipients skipped with recorded reason** — only a
    missing department head is tested; inactive doctor/delegate/head and
    inactive `user:` target skips are untested.
34. **Settings audit detail** — only count >= 1 for
    `lab.critical_chain_settings.update` is checked; actor/old/new/warning
    context is not asserted.
35. **GET settings persistence/warnings/default badge source** — update followed
    by GET returning persisted values/warnings is not asserted.

### Escalation behavior / queue

36. **Pending-alert reassignment on revoke or expiry** — completely untested:
    no test asserts delegate-assigned pending alert reverts to delegator,
    resets level/delivery state/recipient, writes `reassigned` escalation row,
    audits `lab.critical_alert_reassigned`, or notifies the delegator.
37. **Scheduled job auto-expiry + reassignment** — no test calls
    `run_critical_escalations` across a delegation expiry boundary to verify
    sync + reassignment happen in the scheduled job.
38. **Not-reached audits and repeat timing details** — `lab.critical_not_reached`
    audit outcome/context, lab-manager escalation row, repeat audit
    `lab.critical_not_reached_repeat`, repeat-index progression, and "does not
    repeat before interval" are not asserted.
39. **Delivery-failure audit** — `lab.critical_delivery_failed` audit (and
    immediate-advance audit detail) is not asserted; only state/notification/count
    are checked.
40. **Critical queue serialization/filter breadth** — queue fields `level`,
    `current_recipient`, `delivery_state`, escalation `history`, `covering_for`,
    and notification timestamps are not asserted; filters other than
    `not_reached` and `admin_closures` are not exercised for the new fields.
41. **All acknowledgments audited with full context** — own-doctor ack audit
    context is not asserted; admin closure asserts only `admin_closure: true`,
    not actor/on_behalf/delegation fields.
42. **Department-head doctor access to admin-closures** — only non-head doctor
    403 is tested; department-head doctor allowed path is untested.
43. **Amendment closure side effects** — append-only escalation row for closure
    is not asserted, resolving existing alert notifications is not asserted, and
    closure notification to result recipients beyond ordering doctor (e.g.
    covering delegate) is not asserted.
44. **Amendment re-escalation behavior** — new linked alert creation is tested,
    but its chain start/current-level/notification behavior is not fully
    asserted.

### Ordinary-result review ownership

45. **Review persistence fields** — only `reviewed_at` response is checked;
    `reviewed_by_id`, `reviewed_on_behalf_of_id` and `review_note` are not
    asserted.
46. **Review audit** — no test asserts the review audit action/actor/owner/
    delegation context.
47. **Delegated review** — equivalent to item 16: no delegate review access,
    on-behalf field or audit test.
48. **Awaiting-review field completeness** — `owner`, sensitive lock field and
    delegate with sensitive scope seeing a sensitive awaiting order are not
    asserted; only overdue/age/covering/exclusion are checked.
49. **Overdue-review lab-manager functional path and null threshold** — admin
    access and doctor 403 are tested; lab-manager response and null-threshold
    behavior are untested.
50. **Review is non-gating** — test comment says release/trends/billing are not
    gated but only `GET /lab/orders/<id>` 200 is asserted; no trends endpoint or
    billing/release assertion after unreviewed release/review exists.
51. **`POST /lab/results/<order_id>/review` alias** — untested.

### UI and authorization

52. **All UI additions untested at component level** — no React/component tests
    for doctor dashboard `CoveringForPanel`/`AwaitingReviewWidget`/covering
    labels, `/doctor/delegations` create/history/revoke/sensitive opt-in,
    `EscalationChainCard` editing/warnings/default badge, worklist critical
    queue filters/history/ack and admin/lab-manager overdue tab, admin
    departments head selector, or covering labels on orders/released results/
    report share dialog/critical banner. Only pure helper functions are tested.
53. **New routes not in route smoke test** — `app-routing.test.tsx` does not
    include `/doctor/awaiting-review` or `/doctor/delegations`.
54. **New frontend API client functions** — request URLs/payload wiring for new
    delegation, escalation-settings, review and queue endpoints are untested.
55. **Incomplete authorization matrix** — the matrix covers only 8 method/URLs
    and checks only `!= 403` for allowed roles (not success semantics/ownership).
    Untested new/alias endpoints: `GET/POST /doctor/delegations`,
    `POST /doctor/delegations/<id>/revoke`, `GET /lab/delegation-candidates`,
    `GET /doctor/delegation-candidates`, `GET /lab/delegations/covering`,
    `GET /doctor/covering`, `GET/PATCH /admin/lab-escalation-settings`,
    `POST /lab/delegations/<id>/revoke`, `GET/POST /lab/critical-alerts` and
    acknowledge object auth beyond existing partial cases, delegated report
    download/resend, `GET /lab/results/recent` delegated sensitive auditing, and
    `POST /lab/results/<order_id>/review`.
56. **Test-runtime confinement assertion** — tests rely on `TestConfig`
    (`MESSAGING_MODE=console`) and sandbox env; no test fails if external
    WhatsApp/SMS/SMTP providers are configured. Step 14 verified this
    operationally (console provider config/delivery assertions and no real
    messages), but it is not an automated rule test.
