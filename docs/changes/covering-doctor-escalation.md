# MediFlow — Covering Doctor (Delegation) and Critical-Result Escalation Chain

Branch: `feature/covering-doctor-escalation` (stacked on `feature/lab-catalog-bulk`,
which contains phases 1–5 and the catalog bulk import/export work).

This change adds time-limited covering-doctor delegation, a configurable
critical-result escalation chain with delivery-failure handling and repeat
notifications, and ordinary-result clinician review ownership without gating
release, trends or billing.

## Schema (migration `0022_covering_doctor_escalation`)

- New `doctor_delegations` table: delegator, delegate, start/end, reason,
  `lab_results_and_alerts` scope, `include_sensitive_results` (default false),
  creator, cached status (`scheduled`/`active`/`ended`/`revoked`), and
  revocation audit fields (`revoked_by_id`, `revoked_at`, `revoke_reason`).
  The effective status is always derived from the window dates plus revocation;
  the stored status is only a query cache. History is never deleted.
- New `lab_critical_alert_escalations` append-only table recording every
  level/recipient delivery outcome, skip, failure, reassignment, repeat and
  amendment closure. No updates or deletes are possible (SQLAlchemy events plus
  database triggers).
- `departments.head_user_id` nullable FK to `users.id` (department head for the
  `department_head` escalation recipient rule).
- `lab_critical_alerts` adds `acknowledged_on_behalf_of`, `action_taken`,
  `current_level`, `current_recipient_id`, `delivery_state`, `last_notified_at`,
  and `previous_alert_id` (linked amended alerts).
- `lab_orders` adds review-ownership fields `reviewed_at`, `reviewed_by_id`,
  `reviewed_on_behalf_of_id`, `review_note`.
- Notification templates and default rules added for `lab.delegation_created`,
  `lab.delegation_revoked`, `lab.delegation_expired`,
  `lab.critical_not_reached`, and `lab.critical_alert_closed`; critical
  notifications include the covering-for text placeholder and never include
  result values or test names.

Upgrade/downgrade round trip verified on SQLite in
`tests/test_covering_doctor_migration.py`; the dev PostgreSQL database was
upgraded to `0022_covering_doctor_escalation (head)`; the existing migration
tests that asserted the previous Alembic head were updated to
`0022_covering_doctor_escalation`.

## Single delegation access function

All delegation evaluation for lab orders/results goes through
`backend/app/lab/access.py::can_act_for_order`. No route or service compares a
doctor to `order.doctor.user_id` for authorization.

Call sites using `can_act_for_order` / its helper functions:

- `app/lab/orders.py`:
  - `_is_own` (`manage`: own doctor only; delegates cannot manage orders) used
    by order/item cancellation and other order-management checks.
  - `can_see_sensitive` (`sensitive`) used by serializers and sensitive result
    concealment.
  - `get_order_for` (`view`/`review`/`share`/`unshare`) for order access,
    including delegated sensitive-view auditing.
  - `list_orders` (`view`, then `sensitive` for delegated audit).
  - `_notify_released` includes active eligible delegates for care notifications.
- `app/lab/results.py`:
  - `_can_access_alert` uses `can_act_for_order` (`view` or `sensitive`),
    plus configured chain recipients at the current level.
  - `_order_visible_for_review` uses `view` and `sensitive` for unreviewed lists.
  - `recent_released`, `unreviewed_results`, `list_alerts` use the access helpers
    and audit delegated sensitive views.
  - `review_order` uses `review`; `acknowledge_alert` resolves the acting
    delegation for on-behalf records.
  - `_notify_released` includes eligible active delegates.
- `app/lab/reports.py`:
  - `_can_manage_order` (`share`/`unshare`/notice resend) and
    `report_for_download` (`view`/`sensitive`) use `can_act_for_order`.
  - Share/unshare audit records include `on_behalf_of` and `delegation_id`.
- `app/lab/delegation.py`: `delegation_for_order_access` wraps the access
  function for callers that need the authorising delegation record.
- `app/lab/escalation.py`: recipient resolution uses `active_delegation(s)`
  helpers from `access.py`; escalation is evaluated at the same active window.

`_is_own` now means `can_act_for_order(..., "manage")`, which is intentionally
own-doctor only so a delegate cannot manage/sign/change orders or other
clinical work. Access transitions at the boundary second: `start_at <= now < end_at`
and revoked delegations stop access immediately. Overlapping delegations for
the same delegator and `lab_results_and_alerts` scope are refused with
`DELEGATION_OVERLAP`; delegation is direct only (no A → B → C chaining), and a
delegate cannot create a delegation for their delegator or revoke one.

Sensitive tests remain hidden from a delegate by default
(`include_sensitive_results=false`): the serializer returns `Restricted test`
with no results or critical alert. A delegation explicitly including sensitive
results grants access and every delegated sensitive view records
`lab.sensitive_result_view` with actor, `on_behalf_of` and `delegation_id`
(order/order-list/recent/awaiting-review/alert-list/report PDF). Delegation
create, revoke, expiry, and delegated actions are audit-logged. Create, revoke
and expiry notify both delegator and delegate (in-app/sandbox delivery in
tests).

## Critical-result escalation chain

Settings are stored in `SystemSetting` and read with graceful defaults:

- `lab.critical_escalation_chain`: ordered levels
  `{level, recipient_rule, timeout_minutes, channels}`. Default is level 1
  `ordering_doctor` with the existing `critical_escalation_minutes` timeout and
  `in_app`/`whatsapp`/`sms`, then level 2 `role:admin` with no timeout and
  `in_app`. A malformed stored value falls back to the default with a warning.
- `lab.critical_require_action_note` (bool, default false): when true,
  acknowledgments must include `action_taken`.
- `lab.critical_chain_repeat_minutes` (positive int or null): repeat
  lab-manager notifications while an alert is `not_reached`.
- `lab.unreviewed_overdue_minutes` (positive int or null): optional threshold
  for the admin/lab-manager overdue ordinary-result list.

Recipient rules: `ordering_doctor` (ordering doctor plus eligible active
covering delegates, sensitive-aware), `covering_doctor`, `department_head`
(from the order doctor's department `head_user_id`), `role:admin`,
`role:doctor`, and `user:<uuid>`. Unknown/unsupported rules are rejected at
configuration time; unresolved/inactive recipients are skipped at delivery
time with the reason recorded in history. `role:` is limited to `admin` and
`doctor` so non-clinical/non-authorized roles cannot receive critical alerts.
A chain with no clinician level is accepted with an explicit warning.

Delivery/behavior:

- Level 1 notifies the ordering doctor and eligible active covering delegates.
- Delivery failure (no address for a requested external channel, provider
  permanent failure, or all recipients unresolvable) advances immediately.
- Timeouts advance to the next level; an acknowledged alert stops escalation.
- Exhausting/failing the chain marks `delivery_state=not_reached`, notifies
  lab managers (`lab.critical_not_reached`), audits the outcome, and repeats
  on the configured interval.
- Pending alerts assigned to a delegate are reassigned back to the delegator
  when a delegation is revoked or expires.
- Every transition/outcome is an append-only `LabCriticalAlertEscalation` row;
  the critical alert queue exposes level, current recipient, delivery state,
  history, `covering_for`, and notification timestamps.
- Admin closure on the doctor's behalf requires a note and is flagged for the
  admin-closure review list (`GET /lab/critical-alerts/admin-closures`); all
  acknowledgments are audited with actor/on-behalf/delegation context.
- Amendments that remain critical create a new alert linked through
  `previous_alert_id` (dedupe does not suppress it). Amendments that are no
  longer critical close open alerts with system reason
  `amended, no longer critical`, resolve their notifications, record an
  append-only escalation row/audit, and notify the result recipients.
- The existing release-time `LabCriticalCommunication` gate is unchanged and
  remains separate from automatic escalation.

## Ordinary-result review ownership

`LabOrder` review fields record who reviewed the released order and on whose
behalf (delegation context). Endpoints:

- `GET /lab/results/awaiting-review` (doctor) — own + covered released orders
  awaiting review, with owner, covering label, age, sensitive lock and overdue
  flag. Sensitive-only orders excluded for delegates without sensitive scope.
- `POST /lab/orders/<id>/review` (doctor, `review` access) — marks reviewed and
  audits owner/delegation context.
- `GET /lab/results/overdue-review` (admin/lab-manager) — overdue list using
  the optional threshold.

Review is explicitly non-gating: release, trends and billing do not read the
review fields.

## UI additions

- Doctor dashboard: **Covering for** panel, active covering labels, and
  **Results awaiting review** widget with owner/age counter, covered label,
  overdue/locked badges, review action and a full `/doctor/awaiting-review`
  route.
- `/doctor/delegations` (**Cover my results**): create delegation (delegate,
  window, reason, lab scope, sensitive opt-in off by default), history and
  revocation.
- Lab settings: editable escalation chain card for lab manager/admin (levels,
  recipient rules, channels, optional timeouts, action-note requirement, repeat
  interval, review overdue threshold, warnings/default badge).
- Lab worklist critical queue: filter open/not-reached/admin closures, level,
  recipient, delivery state, history, covering label and acknowledge action;
  admin/lab-manager overdue unreviewed results tab.
- Admin departments: department head selector backed by `head_user_id`.
- Covering labels on lab orders, released results, report review/share dialog
  and the critical alert banner.

## Deviations / notes

- Sensitive result worksheets remain lab-role endpoints; doctors and delegates
  view sensitive order results/reports through order/report endpoints (which
  enforce delegation scope and audit every view).
- Because `role:` chain recipients are restricted to authorized clinical/admin
  roles, lab-manager notification uses the dedicated `lab.critical_not_reached`
  event rather than `role:lab_manager`; the admin/lab manager can still review
  closures and configure/review queues.
- Default chain reuse of the legacy `critical_escalation_minutes` setting means
  no new clinical default value was invented; new optional values default to
  empty (`null`) until configured.
- Tests never send real messages: notification delivery assertions use the
  existing console/sandbox adapter only.

## 11-point final delivery check

1. **Single access path** — `can_act_for_order` is the only delegation gate;
   all lab ownership call sites listed above and covered by grep/architecture
   tests.
2. **Delegation lifecycle** — window, derived status, revocation, no overlaps,
   no chaining, delegate cannot create/revoke, history retained.
3. **Sensitive handling and audits** — hidden by default; explicit opt-in;
   every delegated sensitive view audited with actor/on_behalf_of/delegation id.
4. **Delegation notifications** — create/revoke/expire notifications and audits
   for both doctors; expiry/reassignment handled by the scheduled escalation job.
5. **Escalation chain configuration** — ordered levels, defaults, validation,
   warnings, malformed fallback, channels in-app/WhatsApp/SMS, recipient rules.
6. **Routing and delivery outcomes** — delegate notified at level 1, skips
   unresolved recipients with reasons, immediate escalation on delivery failure,
   timeout escalation, ack stops chain.
7. **Not-reached and repeats** — `not_reached` state, lab-manager notification,
   optional repeat interval, append-only escalation history.
8. **Closure and amendments** — required action note when configured, admin
   closure review list, audit on-behalf fields, amendment closes or links alerts.
9. **Ordinary-result review** — awaiting/overdue lists, owner/age/covering/
   sensitive filtering, review action/audit; never gates release/trends/billing.
10. **UI and authorization** — doctor delegation/review views, lab/admin queue
    and settings views, department head selector; server-side role + object
    authorization on every new endpoint with matrix coverage.
11. **Verification** — covering/e2e backend tests, migration round trip, lab
    regression suites, frontend typecheck, lint, Vitest and production build
    complete; change note documents schema, call sites and deviations.

## Verification run

- `pytest -q tests/test_covering_doctor_escalation.py tests/test_covering_doctor_migration.py`
- `pytest -q tests/test_lab_results.py tests/test_lab_reports.py`
- `pytest -q tests/test_lab_orders.py tests/test_lab_catalog_bulk.py`
- `pytest -q tests/test_notifications_center.py tests/test_trends.py`
- `pytest -q tests/test_lab_reports_migration.py tests/test_lab_round2_migration.py tests/test_trends_migration.py`
- Backend Ruff check/format on changed files.
- Frontend `npx tsc --noEmit`, ESLint on changed files, `npm test`, and
  `npm run build`.
