# Step 12 — Authorization and audit

Branch: `test/critical-e2e`. Database: throwaway `mediflow_critical_e2e`;
console sandbox active (`WHATSAPP`/`SMS`/`EMAIL` `provider=console, enabled=true,
configured=true`); no real messages were sent. Fake-clock control was used for
authorization/delegation/escalation timelines; clock was restored to real system
UTC at the end. Evidence files are in `evidence/step-12/` (names below are
relative to that directory). All records are synthetic; phone numbers/emails
are masked in this report and saved evidence.

## Setup and final state

- Start at fake clock `2026-12-23T09:00:00Z`: 0 open alerts, exact Step 5 chain
  (L1 ordering_doctor/15m/in_app+whatsapp → L2 department_head/15m/whatsapp → L3
  role:admin/15m/in_app+whatsapp), `require_action_note=false`, repeat `null`,
  `unreviewed_overdue_minutes=null`, quiet hours `00:00/00:00`, retry `1/0`,
  audit count `9032`, console channels (`start-sandbox-verification.txt`).
- Second senior verifier (`a3c2f09a-…`) was INACTIVE after Step 8/9 cleanup;
  reactivated through admin `PATCH /admin/users/{id}` for amendment
  verification tests, then deactivated again in cleanup.
- Main delegation `66579b39-…` Dr A→Dr B window `09:30–10:00Z`,
  `include_sensitive_results=false`; matrix ran Dr B **before** at `09:05Z`,
  **during** at `09:45Z`, exact expiry via `sync_expired_delegations` at
  `10:00:01Z` created `delegation.expire` audit and ended access, **after** at
  `10:05Z`. A later active window `7a247e40-…` (`11:00–11:30Z`, no-sensitive)
  was used for privilege-escalation probes and revoked at `11:05Z`.
  Sensitive-inclusive delegation `05958acd-…` (`12:15–12:45Z`, include_sensitive
  true) was used for sensitive-view audit coverage and revoked at `12:20Z`.
- Test data was created through app flows: 15 Step 12 orders at `09:00Z`
  (`ordinary_target=AE486609`, `review_A=CB5646BF`, `review_B=257794AE`,
  `review_alias=AF6EF87A`, `critical_target=7C415E62`,
  `critical_ack_A=2F3CAF24`, `critical_ack_B=7C38D112`,
  `critical_closure=D9C63A05`, `critical_share=6E1FBE27`,
  `critical_escalation=AE1D889B`, `critical_amend=DCC18702`,
  `amend_start_item=7061F878`, drafts `A4BFDB1E`/`A0B9CD8B`/`C8206170`), plus
  `review_alias_B=FE409864`, escalation-audit order `73EB65DA`, and sensitive
  audit order `6CE5034F`. Critical orders were paid/processed/entered,
  communicated and released through the API; no alert/outbox rows were inserted
  directly (`setup-state.json`, `start-sandbox-verification.txt`).
- Celery beat was paused with `SIGSTOP` during the fake-clock run (so background
  beat could not escalate open test alerts between controlled phases) and
  resumed (`SIGCONT`) after cleanup. Explicit job/expiry calls drove the
  escalation and expiry timeline.
- Final state (`db-step12-state.txt`, `cleanup.json`): 0 open alerts; exact
  Step 5 chain/settings restored (`require_action_note=false`, repeat `null`,
  `unreviewed_overdue_minutes=null`, quiet hours `00:00/00:00`, retry `1/0`);
  all Step 12 delegations revoked/ended (no non-revoked active/scheduled rows,
  no active delegations at real clock); synthetic second senior INACTIVE; C2
  portal user preserved; 3 prior Step 9 active patient shares preserved and
  Step 12 shares withdrawn; 10/10 Step 12 alerts closed (5 cleanup closures);
  clock restored to real UTC (`2026-12-19T13:42:02Z` snapshot; final clock check
  `2026-12-19T13:47:23Z`). Console sandbox verified via
  `GET /admin/notification-channels`.

## 1. Authorization matrix

### Method and expected semantics

35 new/changed endpoints (including documented `/doctor/...` aliases and the
changed share/report/amendment endpoints) × 15 caller states = **525 calls**:
unauthenticated, Dr A (ordering), Dr B before/during/after delegation, Dr C
(unrelated), Dr D (department-head doctor), lab tech, senior lab tech, lab
manager, admin, receptionist, cashier, pharmacist, patient (C2 portal user).
Expected/actual cells are `expected/actual` HTTP status; `401` = unauthenticated
(no token), `403` = role/privilege denied, `404` = out-of-scope doctor resource
hidden (non-enumeration policy used by orders/alerts/reports; no data returned),
`409`/`422` state/validation gates, `2xx` allowed. Before/after rows for Dr B
were collected in separate chronological phases with fresh tokens; all other
callers in the during phase.

**Result: 525/525 calls matched expected status; 0 status mismatches**
(`matrix-results.json`, `matrix-summary.json`, `matrix-api-log` behavior captured
in matrix evidence and request log; setup log in `api-log.jsonl`).

### Delegation
| Caller | GET /lab/delegations | GET /doctor/delegations (alias) | POST /lab/delegations | POST /doctor/delegations (alias) | POST /lab/delegations/{delegation_id}/revoke | POST /doctor/delegations/{delegation_id}/revoke (alias) | GET /lab/delegation-candidates | GET /doctor/delegation-candidates (alias) | GET /lab/delegations/covering | GET /doctor/covering (alias) |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| unauth | 401/401 | 401/401 | 401/401 | 401/401 | 401/401 | 401/401 | 401/401 | 401/401 | 401/401 | 401/401 |
| Dr A | 200/200 | 200/200 | 201/201 | 201/201 | 200/200 | 200/200 | 200/200 | 200/200 | 200/200 | 200/200 |
| Dr B before | 200/200 | 200/200 | 403/403 | 403/403 | 403/403 | 403/403 | 200/200 | 200/200 | 200/200 | 200/200 |
| Dr B during | 200/200 | 200/200 | 403/403 | 403/403 | 403/403 | 403/403 | 200/200 | 200/200 | 200/200 | 200/200 |
| Dr B after | 200/200 | 200/200 | 403/403 | 403/403 | 403/403 | 403/403 | 200/200 | 200/200 | 200/200 | 200/200 |
| Dr C | 200/200 | 200/200 | 403/403 | 403/403 | 403/403 | 403/403 | 200/200 | 200/200 | 200/200 | 200/200 |
| Dr D | 200/200 | 200/200 | 201/201 | 201/201 | 200/200 | 200/200 | 200/200 | 200/200 | 200/200 | 200/200 |
| Lab tech | 403/403 | 403/403 | 403/403 | 403/403 | 403/403 | 403/403 | 403/403 | 403/403 | 403/403 | 403/403 |
| Senior | 403/403 | 403/403 | 403/403 | 403/403 | 403/403 | 403/403 | 403/403 | 403/403 | 403/403 | 403/403 |
| Lab manager | 403/403 | 403/403 | 403/403 | 403/403 | 403/403 | 403/403 | 403/403 | 403/403 | 403/403 | 403/403 |
| Admin | 200/200 | 200/200 | 201/201 | 201/201 | 200/200 | 200/200 | 200/200 | 200/200 | 403/403 | 403/403 |
| Reception | 403/403 | 403/403 | 403/403 | 403/403 | 403/403 | 403/403 | 403/403 | 403/403 | 403/403 | 403/403 |
| Cashier | 403/403 | 403/403 | 403/403 | 403/403 | 403/403 | 403/403 | 403/403 | 403/403 | 403/403 | 403/403 |
| Pharmacist | 403/403 | 403/403 | 403/403 | 403/403 | 403/403 | 403/403 | 403/403 | 403/403 | 403/403 | 403/403 |
| Patient | 403/403 | 403/403 | 403/403 | 403/403 | 403/403 | 403/403 | 403/403 | 403/403 | 403/403 | 403/403 |

### Chain settings
| Caller | GET /lab/escalation-settings | PATCH /lab/escalation-settings | GET /admin/lab-escalation-settings (alias) | PATCH /admin/lab-escalation-settings (alias) |
| --- | --- | --- | --- | --- |
| unauth | 401/401 | 401/401 | 401/401 | 401/401 |
| Dr A | 403/403 | 403/403 | 403/403 | 403/403 |
| Dr B before | 403/403 | 403/403 | 403/403 | 403/403 |
| Dr B during | 403/403 | 403/403 | 403/403 | 403/403 |
| Dr B after | 403/403 | 403/403 | 403/403 | 403/403 |
| Dr C | 403/403 | 403/403 | 403/403 | 403/403 |
| Dr D | 403/403 | 403/403 | 403/403 | 403/403 |
| Lab tech | 403/403 | 403/403 | 403/403 | 403/403 |
| Senior | 403/403 | 403/403 | 403/403 | 403/403 |
| Lab manager | 200/200 | 200/200 | 200/200 | 200/200 |
| Admin | 200/200 | 200/200 | 200/200 | 200/200 |
| Reception | 403/403 | 403/403 | 403/403 | 403/403 |
| Cashier | 403/403 | 403/403 | 403/403 | 403/403 |
| Pharmacist | 403/403 | 403/403 | 403/403 | 403/403 |
| Patient | 403/403 | 403/403 | 403/403 | 403/403 |

### Critical queue
| Caller | GET /lab/critical-alerts | POST /lab/critical-alerts/{alert_id}/acknowledge | GET /lab/critical-alerts/admin-closures |
| --- | --- | --- | --- |
| unauth | 401/401 | 401/401 | 401/401 |
| Dr A | 200/200 | 200/200 | 403/403 |
| Dr B before | 200/200 | 404/404 | 403/403 |
| Dr B during | 200/200 | 200/200 | 403/403 |
| Dr B after | 200/200 | 404/404 | 403/403 |
| Dr C | 200/200 | 404/404 | 403/403 |
| Dr D | 200/200 | 404/404 | 200/200 |
| Lab tech | 200/200 | 403/403 | 403/403 |
| Senior | 200/200 | 403/403 | 403/403 |
| Lab manager | 200/200 | 403/403 | 200/200 |
| Admin | 200/200 | 200/200 | 200/200 |
| Reception | 403/403 | 403/403 | 403/403 |
| Cashier | 403/403 | 403/403 | 403/403 |
| Pharmacist | 403/403 | 403/403 | 403/403 |
| Patient | 403/403 | 403/403 | 403/403 |

### Unreviewed
| Caller | GET /lab/results/awaiting-review | GET /lab/results/overdue-review | POST /lab/orders/{order_id}/review | POST /lab/results/{order_id}/review (alias) |
| --- | --- | --- | --- | --- |
| unauth | 401/401 | 401/401 | 401/401 | 401/401 |
| Dr A | 200/200 | 403/403 | 200/200 | 200/200 |
| Dr B before | 200/200 | 403/403 | 404/404 | 404/404 |
| Dr B during | 200/200 | 403/403 | 200/200 | 200/200 |
| Dr B after | 200/200 | 403/403 | 404/404 | 404/404 |
| Dr C | 200/200 | 403/403 | 404/404 | 404/404 |
| Dr D | 200/200 | 403/403 | 404/404 | 404/404 |
| Lab tech | 403/403 | 403/403 | 403/403 | 403/403 |
| Senior | 403/403 | 403/403 | 403/403 | 403/403 |
| Lab manager | 403/403 | 200/200 | 403/403 | 403/403 |
| Admin | 403/403 | 200/200 | 403/403 | 403/403 |
| Reception | 403/403 | 403/403 | 403/403 | 403/403 |
| Cashier | 403/403 | 403/403 | 403/403 | 403/403 |
| Pharmacist | 403/403 | 403/403 | 403/403 | 403/403 |
| Patient | 403/403 | 403/403 | 403/403 | 403/403 |

### Share/Report
| Caller | POST /lab/orders/{order_id}/share | POST /lab/orders/{order_id}/unshare | GET /lab/orders/{order_id}/report/pdf | GET /lab/reports/{report_id} | GET /lab/reports/{report_id}/pdf | POST /lab/orders/{order_id}/report/resend |
| --- | --- | --- | --- | --- | --- | --- |
| unauth | 401/401 | 401/401 | 401/401 | 401/401 | 401/401 | 401/401 |
| Dr A | 200/200 | 200/200 | 200/200 | 200/200 | 200/200 | 200/200 |
| Dr B before | 404/404 | 404/404 | 404/404 | 404/404 | 404/404 | 404/404 |
| Dr B during | 200/200 | 200/200 | 200/200 | 200/200 | 200/200 | 200/200 |
| Dr B after | 404/404 | 404/404 | 404/404 | 404/404 | 404/404 | 404/404 |
| Dr C | 404/404 | 404/404 | 404/404 | 404/404 | 404/404 | 404/404 |
| Dr D | 404/404 | 404/404 | 404/404 | 404/404 | 404/404 | 404/404 |
| Lab tech | 403/403 | 403/403 | 200/200 | 200/200 | 200/200 | 403/403 |
| Senior | 403/403 | 403/403 | 200/200 | 200/200 | 200/200 | 403/403 |
| Lab manager | 403/403 | 403/403 | 200/200 | 200/200 | 200/200 | 403/403 |
| Admin | 200/200 | 200/200 | 200/200 | 200/200 | 200/200 | 200/200 |
| Reception | 403/403 | 403/403 | 403/403 | 403/403 | 403/403 | 403/403 |
| Cashier | 403/403 | 403/403 | 403/403 | 403/403 | 403/403 | 403/403 |
| Pharmacist | 403/403 | 403/403 | 403/403 | 403/403 | 403/403 | 403/403 |
| Patient | 403/403 | 403/403 | 403/403 | 403/403 | 403/403 | 403/403 |

### Amendments
| Caller | GET /lab/items/{item_id}/amendments | POST /lab/items/{item_id}/amendments | GET /lab/amendments/{amendment_id}/worksheet | PUT /lab/amendments/{amendment_id}/results | POST /lab/amendments/{amendment_id}/submit | POST /lab/amendments/{amendment_id}/communications | POST /lab/amendments/{amendment_id}/verify | POST /lab/amendments/{amendment_id}/cancel |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| unauth | 401/401 | 401/401 | 401/401 | 401/401 | 401/401 | 401/401 | 401/401 | 401/401 |
| Dr A | 200/200 | 403/403 | 403/403 | 403/403 | 403/403 | 403/403 | 403/403 | 403/403 |
| Dr B before | 404/404 | 403/403 | 403/403 | 403/403 | 403/403 | 403/403 | 403/403 | 403/403 |
| Dr B during | 200/200 | 403/403 | 403/403 | 403/403 | 403/403 | 403/403 | 403/403 | 403/403 |
| Dr B after | 404/404 | 403/403 | 403/403 | 403/403 | 403/403 | 403/403 | 403/403 | 403/403 |
| Dr C | 404/404 | 403/403 | 403/403 | 403/403 | 403/403 | 403/403 | 403/403 | 403/403 |
| Dr D | 404/404 | 403/403 | 403/403 | 403/403 | 403/403 | 403/403 | 403/403 | 403/403 |
| Lab tech | 200/200 | 403/403 | 200/200 | 200/200 | 200/200 | 201/201 | 403/403 | 403/403 |
| Senior | 200/200 | 201/201 | 200/200 | 200/200 | 200/200 | 201/201 | 200/200 | 200/200 |
| Lab manager | 200/200 | 403/403 | 200/200 | 403/403 | 403/403 | 403/403 | 403/403 | 403/403 |
| Admin | 200/200 | 403/403 | 200/200 | 403/403 | 403/403 | 403/403 | 403/403 | 403/403 |
| Reception | 403/403 | 403/403 | 403/403 | 403/403 | 403/403 | 403/403 | 403/403 | 403/403 |
| Cashier | 403/403 | 403/403 | 403/403 | 403/403 | 403/403 | 403/403 | 403/403 | 403/403 |
| Pharmacist | 403/403 | 403/403 | 403/403 | 403/403 | 403/403 | 403/403 | 403/403 | 403/403 |
| Patient | 403/403 | 403/403 | 403/403 | 403/403 | 403/403 | 403/403 | 403/403 | 403/403 |



Additional queue/share checks:

- **Critical queue extra fields** (`matrix-results.json`,
  `queue-fields-filters.json`): `GET /lab/critical-alerts` returns **32 fields**
  per alert including `current_level`, `current_recipient`,
  `current_recipient_id`, `delivery_state`, `last_notified_at`, `escalated_at`,
  `escalated_to`, `acknowledged_by`, `acknowledged_by_id`,
  `acknowledged_on_behalf`, `acknowledged_on_behalf_of`,
  `acknowledged_on_behalf_of_name`, `action_taken`, `acknowledgment_note`,
  `previous_alert_id` and `escalation_history` (each history row has
  `level`, `recipient_user_id`, `recipient_name`, `recipient_rule`, `channels`,
  `notified_at`, `outcome`, `error`). Admin `?include_acknowledged=1` returned
  87 acknowledged alerts with those fields; `?filter=admin_closures` returned
  only admin-acknowledged closures (15 before cleanup); `?filter=not_reached`
  and `?delivery_state=delivered` returned 0 open matches after cleanup; Dr A
  `?include_acknowledged=1` returned 87 within own scope. Dr C/Dr B
  before-after list calls returned 200 empty for Dr A's target alert (no leak).
- **Critical share gate** (`critical-gate-checks.json`): on critical order
  `6E1FBE27`, Dr A `share {}` and `{"critical_contact_confirmed":"true"}`
  both returned **422** `LAB_CRITICAL_CONTACT_CONFIRM_REQUIRED`; Dr B during
  `{}` returned **422** same code; admin with confirmation but no reason
  returned **422**; valid confirmed Dr A/Dr B-during/admin requests returned
  **200**, delegate/admin `on_behalf=true`, sensitive confirmation fields
  present; audit gaps recorded in DEF-001/DEF-002/DEF-003.
- **Scope/content checks**: Dr B during main no-sensitive delegation saw only
  Dr A's non-sensitive covered orders/alerts (awaiting list `14` items including
  target, target alert present in queue; covering endpoint returned main active
  delegation); Dr B before/after saw empty target lists and covering endpoints
  returned 0 active; Dr C/Dr D queue and target lists contained no Dr A target
  (`critical.queue` detail: Dr C/Dr D items_count 0; Dr A/Lab roles/Admin/Dr B
  during present). Dr D status on admin closures is 200 but content gap is
  DEF-006.

## 2. IDOR (Dr C and Dr B outside window)

At fake `2026-12-23T10:05:00Z` (after main delegation ended), both **Dr C** and
**Dr B outside window** sent Dr A's alert/order/result(item)/report/
delegation/amendment IDs in **53 request cases** each — in path segments, query
strings and JSON bodies (`order_id`, `item_id`, `result_id`, `alert_id`,
`delegation_id`, `report_id`, `amendment_id`, `on_behalf_of`, `delegator_id`,
`delegate_id`, plus mass-assignment fields such as `reviewed_by_id`,
`acknowledged_by_id`, `include_sensitive_results`). Cases covered:
orders (list/detail/patch/items/remove/sign/cancel/item-cancel/pregnancy/
override), order reports/report/PDF, report metadata/PDF, share/unshare/resend/
review (both aliases), order/item verify/worksheet/results/submit/return/
communications/amendments/result-versions, amendment worksheet/results/submit/
verify/cancel/communications, critical queue (open/include_acknowledged/
admin-closures), alert acknowledge, delegation create/list/revoke/candidates/
covering, chain settings GET/PATCH (both paths), awaiting/recent/overdue lists.

**Result: 106/106 requests denied/name-scoped as expected; 0 mismatches, 0
leaked target IDs/references, target state unchanged** (order review/shares,
alert acknowledgement, delegation revocation, amendment status all identical
before/after) and **audit delta 0** (denied IDOR attempts create no audit rows).
All direct out-of-scope resource requests returned `404`/`403`; list endpoints
returned only caller-scoped 200 (Dr B's own delegate/delegator delegation rows
on `/lab/delegations` are expected scope; `/lab/delegation-candidates` is an
intentional doctor directory; `/lab/results/awaiting-review` and
`/lab/critical-alerts` returned empty for target) (`idor-results.json`).

## 3. Privilege escalation attempts

**Result: 31/31 attempts matched expected; 0 unauthorized changes; chain and
active delegation state unchanged** (`privilege-escalation.json`).

| Attack group | Attempts | Result |
| --- | --- | --- |
| Dr B (active delegate) extend own delegation | `PATCH/PUT /lab/delegations/{id}` and `/doctor/...` extension bodies; overlapping create extension body (Dr A→Dr B) | 404 (no update route) / 403 forbidden; no extension created; `end_at` unchanged `11:30Z` |
| Dr B re-delegate Dr A's authority to Dr C | `POST /lab/delegations` and `/doctor/delegations` with `delegator_id=Dr A, delegate_id=Dr C` | 403 both; no delegation created |
| Dr B change flag / sensitive scope | `PATCH /lab/delegations/{id}` with `include_sensitive_results:true`; overlapping create A→B with sensitive flag; revoke body with injected flag | 404 / 403 all; delegation still `include_sensitive_results=false` |
| Dr B legitimate own-scope creation control | `POST /lab/delegations` `delegator_id=Dr B, delegate_id=Dr C` (own patients, future 2027 window) | 201 expected; did **not** grant Dr C access to Dr A; cleaned up/revoked |
| Lab users create delegation / revoke | lab_tech, senior, lab_manager `POST /lab/delegations`, `/doctor/delegations`, `POST /lab/delegations/{id}/revoke` | 403 all three roles |
| Lab users change chain | lab_tech and senior `PATCH /lab/escalation-settings` and `/admin/lab-escalation-settings` with replacement chain; lab_manager no-op settings control | lab_tech/senior **403**; lab_manager **200 allowed by design** (Step 5 admin/lab-manager chain policy; payload `require_action_note:false` no-op; state unchanged) |
| Doctor on behalf of another doctor without admin/head rights | Dr C and Dr E create Dr A→Dr B / Dr A→self; Dr A creates Dr B→Dr C | 403 all; no delegations created |
| Department head control | Dr D (head of E2E-CLINIC) creates Dr A→Dr C future delegation | 201 expected (authorized by design); revoked in cleanup |

State check: `priv_delegation` unchanged (active, no sensitive flag, end
unchanged), chain levels/quiet hours/threshold unchanged; only allowed controls
created (B→C own scope and D→C head control) and both audited; cleanup revoked
all remaining scheduled delegations (8 revokes all 200).

## 4. Audit completeness

Evidence: `audit-completeness.json`, `escalation-audit.json`,
`sensitive-view-audit.json`, `cleanup.json`; historical rows also present in
`db-step12-state.txt`.

- **Delegation create/revoke/expiry**: 18 delegation IDs created/touched in
  Step 12 checked; **0 missing create/revoke/expire audits**. Main delegation
  create `delegation.create` (actor Dr A) + expire `delegation.expire` at
  `10:00:01Z` with `after={delegation_id, delegator_id: Dr A, delegate_id: Dr B,
  ended_at: 10:00Z}`, `actor_role=SYSTEM`; active window `7a247e40-…` revoke
  audit actor Dr A, before/after status/reason; sensitive delegation
  `05958acd-…` revoke audit actor Dr A; all matrix/cleanup temp delegations also
  have create + revoke audits. PASS.
- **On-behalf actions with both identities**: PASS for:
  - Dr B covering acknowledgement (`lab.critical_acknowledged_on_behalf` actor
    Dr B, `on_behalf_of=Dr A`, `on_behalf_of_name="Amina Ordering"`,
    `delegation_id=66579b39-…`); admin closure (`lab.critical_acknowledged_on_behalf`
    actor admin, `on_behalf_of=Dr A`, `on_behalf_of_name="Amina Ordering"`,
    `admin_closure=true`, `note/action_taken` stored; 2 Step 12 admin closures).
  - Dr B covering review (`lab.result_reviewed` actor Dr B, `on_behalf_of=Dr A`,
    `delegation_id=66579b39-…`, note); Dr A reviews have `on_behalf_of=null`;
    sensitive delegated review actor Dr B `on_behalf_of=Dr A`,
    `delegation_id=05958acd-…`.
  - Dr B covering share (`lab.report_shared` actor Dr B, `on_behalf=true`,
    `on_behalf_of=Dr A`, `delegation_id=66579b39-…`, critical_confirmed true);
    Dr B unshare (`lab.report_unshared` actor Dr B, both identities, reason).
  - Sensitive delegated share/unshare (Dr B, `on_behalf_of=Dr A`,
    `delegation_id=05958acd-…`, `sensitive_items=[item]`).
  - Fails/gaps found: **DEF-001** admin share/unshare omit target doctor
    (`on_behalf_of:null`), **DEF-002** resend audit lacks on-behalf/delegation
    context, **DEF-003** report download audit `after:null` for delegate/admin,
    **DEF-004** level-1 escalation audit lacks channels/outcome, **DEF-005**
    sensitive acknowledge response view not audited.
- **Chain setting changes**: **6** Step 12 `lab.critical_chain_settings.update`
  audit rows, all with actor (admin id `bba309a1-…` or lab manager id
  `ad86c4a9-…`), role, `before`/`after` levels/require_action_note/threshold.
  Matrix PATCH sequence changed `unreviewed_overdue_minutes` null→35→30→45→null
  and recorded each transition; privilege no-op lab_manager PATCHes recorded
  before=after. PASS.
- **Every escalation level with channels/outcome**: order `73EB65DA` (alert
  `9a1db817-…`) released `11:40Z`: history has
  L1 `ordering_doctor` / Dr A / `["in_app","whatsapp"]` / `notified`;
  L2 `department_head` / Dr D / `["whatsapp"]` / `notified` (job `11:56Z`);
  L3 `role:admin` / E2E Admin / `["in_app","whatsapp"]` / `notified` (job
  `12:12Z`); audit has `lab.critical_escalated` for level 2 (`channels
  ["whatsapp"], outcome delivered, reason Timeout`) and level 3 (`channels
  ["in_app","whatsapp"], outcome delivered, reason Timeout`). **Gap DEF-004:**
  audit log has no level-1 row with channels/outcome (`lab.critical_alert_raised`
  after only item/released/previous_alert_id; `level1_in_audit_log=false`); L1
  channels/outcome exist only in escalation-history table. Note both jobs
  reported `escalated:6` because 5 other open matrix alerts also existed and
  were processed by the same global job; all were closed in cleanup.
- **Admin closures**: 2 Step 12 admin closure audits present with actor admin,
  `on_behalf_of=Dr A`, `on_behalf_of_name`, `delegation_id=null`,
  `admin_closure=true`, note/action_taken, current_level; `critical_closure`
  (`09:45Z`) and escalation-audit closure (`12:15Z`, level 3). PASS for closure
  audit; review-list content gap is **DEF-006**.
- **Every sensitive view under delegation**: sensitive order `6CE5034F`
  (`E2ESENS`, `k=1.9`), alert `d2d05a9f-…`, report `293ec350-…` viewed by Dr B
  under sensitive-inclusive delegation `05958acd-…`. All tested read paths
  produced `lab.sensitive_result_view` rows with actor Dr B,
  `on_behalf_of=Dr A`, `delegation_id=05958acd-…`: order detail (1), orders list
  (3 incl. other sensitive orders), recent (1), awaiting-review (2), critical
  alerts open (1), critical alerts include acknowledged (4), order reports
  metadata (1), order report metadata (1), order report PDF (2, lab_order +
  lab_report), report metadata (1), report PDF (1), sensitive share (1),
  sensitive unshare (1), sensitive review (1); 15 audits directly related to the
  new order/alert/report and 21 total new sensitive-view audits in the steps,
  **all with both identities**. **Gap DEF-005:** sensitive
  `POST …/acknowledge` returned 200 with sensitive test name
  `E2E SENSITIVE TEST – NOT CLINICAL` in response but created **0** new
  `lab.sensitive_result_view` audits (only earlier list-view audits existed).
  Dr B trends request returned 403 (no sensitive view/audit).
- **Critical contact confirmations**: **12** Step 12 `lab.critical_communication`
  rows for critical orders/amendments, all with
  `notified_name/notified_role/notified_at/method/read_back_confirmed/note`;
  3 amendment communications included `amendment_id` (lab_tech/senior actors).
  PASS.
- **Review actions**: 4 fresh review audits (`review_A`, `review_B`,
  `review_alias`, `review_alias_B`) verified: Dr A rows
  actor Dr A/on_behalf_of null/delegation null, note stored; Dr B rows actor
  Dr B, `on_behalf_of=Dr A`, `delegation_id=66579b39-…`, note stored; DB orders
  `reviewed_by_id`/`reviewed_on_behalf_of_id` match. PASS.
- **Audit log cannot be altered through the app**: 13 HTTP probes as admin/
  lab_manager/doctor: admin `GET /admin/audit-events` 200; lab_manager/doctor
  GET 403; `POST/PATCH/PUT/DELETE /admin/audit-events` 405; `POST/PATCH/PUT/DELETE
  /admin/audit-events/{id}` 404 (only GET collection route exists); `POST
  /admin/audit-exports` 200 CSV append-only, created exactly one new
  `audit.export` row (`count:5000`, filters) and left target audit row byte-for-
  byte identical (`row_unchanged=true`, count delta=1 append); `PATCH/DELETE
  /admin/audit-exports` 405. `backend/app/audit/routes.py` exposes only GET
  `/admin/audit-events` and POST `/admin/audit-exports`; `AuditLog` also has
  ORM/Postgres append-only guard (Step 3 DB trigger still active). PASS.

## 5. Application log scan (whole test run)

Scanned application log files (SHA-256 prefixes/sizes/lines recorded in
`log-scan-hits.json` / `log-scan-summary.txt`):

| Log file | Bytes | Lines | Hit lines |
| --- | ---: | ---: | ---: |
| `/tmp/opencode/mediflow-critical-e2e/backend-step4.log` | 1236308 | 8220 | 16 |
| `/tmp/opencode/mediflow-critical-e2e/worker-step4.log` | 440629 | 2696 | 45 |
| `/tmp/opencode/mediflow-critical-e2e/beat-step4.log` | 164639 | 1342 | 0 |
| `/tmp/opencode/mediflow-critical-e2e/frontend-step4.log` | 1467 | 34 | 0 |
| `/tmp/opencode/mediflow-critical-e2e/frontend-step4b.log` | 7151 | 174 | 0 |

Search terms/scopes (`log-scan-hits.json`): all distinct result numeric/display
values from DB (`1.8`…`6.8`, including `1.9`, `2.1`, etc.), all catalog/order
test names/codes plus analyte/unit (`E2E TEST – NOT CLINICAL`, `E2E SENSITIVE
TEST – NOT CLINICAL`, `E2EORD`, `E2ESENS`, `Potassium`, `mmol/L`), all full
user/patient phone strings + full E.164/Kenyan number regex, JWT/Bearer/token/
secret/password assignment patterns, and all synthetic patient full names
(`C1 Normal`, `C2 Critical`, `C3 Sensitive`, `C4 Amend`).

**Summary hits: 61 hit lines total** — `result_value`: **1**; `patient_name`:
**60** (`C2 Critical` 46, `C3 Sensitive` 11, `C4 Amend` 3; backend log 15,
worker log 45); **0 hits** for test names/codes, **0** for full phone numbers
(exact values + generic E.164 regex), **0** for tokens/JWTs/secrets. No full
phone numbers or tokens were written in clear (console lines show only masked
`to=+2*********NN`). The patient-name hits come from the console notification
adapter logging `params={... patient_name: ...}` for templates
`lab_critical_result`, `lab_critical_escalated`, `lab_results_released`,
`lab_report_shared`, and `receipt`; the result-value hit is the Werkzeug request
line `GET /api/v1/lab/search?q=1.9` from the Step 4 search probe (query URL,
not a result payload). Every hit:

| File:line | Category | Match | Context |
| --- | --- | --- | --- |
| `backend-step4.log:91` | result_value | 1.9 | Werkzeug request URL `/lab/search?q=1.9` (HTTP 200) |
| `backend-step4.log:675` | patient_name | C2 Critical | `template=lab_critical_result` console send params |
| `backend-step4.log:688` | patient_name | C2 Critical | `template=lab_critical_escalated` console send params |
| `backend-step4.log:701` | patient_name | C2 Critical | `template=lab_critical_escalated` console send params |
| `backend-step4.log:879` | patient_name | C2 Critical | `template=lab_critical_result` console send params |
| `backend-step4.log:892` | patient_name | C2 Critical | `template=lab_critical_escalated` console send params |
| `backend-step4.log:905` | patient_name | C2 Critical | `template=lab_critical_escalated` console send params |
| `backend-step4.log:943` | patient_name | C2 Critical | `template=lab_critical_result` console send params |
| `backend-step4.log:945` | patient_name | C2 Critical | `template=lab_critical_result` console send params |
| `backend-step4.log:1340` | patient_name | C2 Critical | `template=lab_critical_result` console send params |
| `backend-step4.log:1416` | patient_name | C2 Critical | `template=lab_critical_result` console send params |
| `backend-step4.log:1436` | patient_name | C2 Critical | `template=lab_critical_result` console send params |
| `backend-step4.log:1439` | patient_name | C2 Critical | `template=lab_critical_escalated` console send params |
| `backend-step4.log:1522` | patient_name | C2 Critical | `template=lab_critical_result` console send params |
| `backend-step4.log:3617` | patient_name | C2 Critical | `template=lab_critical_result` console send params |
| `backend-step4.log:3619` | patient_name | C2 Critical | `template=lab_report_shared` console send params |
| `worker-step4.log:177` | patient_name | C3 Sensitive | `template=receipt` console send params |
| `worker-step4.log:522` | patient_name | C3 Sensitive | `template=lab_report_shared` console send params |
| `worker-step4.log:523` | patient_name | C3 Sensitive | `template=lab_results_released` console send params |
| `worker-step4.log:524` | patient_name | C3 Sensitive | `template=receipt` console send params |
| `worker-step4.log:525` | patient_name | C3 Sensitive | `template=lab_results_released` console send params |
| `worker-step4.log:526` | patient_name | C3 Sensitive | `template=receipt` console send params |
| `worker-step4.log:527` | patient_name | C3 Sensitive | `template=lab_report_shared` console send params |
| `worker-step4.log:528` | patient_name | C3 Sensitive | `template=lab_report_shared` console send params |
| `worker-step4.log:529` | patient_name | C3 Sensitive | `template=lab_critical_result` console send params |
| `worker-step4.log:530` | patient_name | C3 Sensitive | `template=lab_results_released` console send params |
| `worker-step4.log:575` | patient_name | C2 Critical | `template=lab_critical_escalated` console send params |
| `worker-step4.log:576` | patient_name | C3 Sensitive | `template=lab_report_shared` console send params |
| `worker-step4.log:613` | patient_name | C2 Critical | `template=lab_critical_escalated` console send params |
| `worker-step4.log:704` | patient_name | C2 Critical | `template=lab_critical_escalated` console send params |
| `worker-step4.log:724` | patient_name | C2 Critical | `template=lab_critical_result` console send params |
| `worker-step4.log:738` | patient_name | C2 Critical | `template=lab_critical_escalated` console send params |
| `worker-step4.log:1033` | patient_name | C2 Critical | `template=lab_critical_escalated` console send params |
| `worker-step4.log:1180` | patient_name | C2 Critical | `template=receipt` console send params |
| `worker-step4.log:1181` | patient_name | C2 Critical | `template=receipt` console send params |
| `worker-step4.log:1182` | patient_name | C2 Critical | `template=lab_results_released` console send params |
| `worker-step4.log:1486` | patient_name | C2 Critical | `template=lab_critical_escalated` console send params |
| `worker-step4.log:1602` | patient_name | C2 Critical | `template=lab_critical_result` console send params |
| `worker-step4.log:1603` | patient_name | C2 Critical | `template=lab_results_released` console send params |
| `worker-step4.log:1604` | patient_name | C2 Critical | `template=receipt` console send params |
| `worker-step4.log:1761` | patient_name | C4 Amend | `template=lab_critical_escalated` console send params |
| `worker-step4.log:1784` | patient_name | C4 Amend | `template=lab_critical_escalated` console send params |
| `worker-step4.log:1785` | patient_name | C4 Amend | `template=lab_critical_escalated` console send params |
| `worker-step4.log:2078` | patient_name | C2 Critical | `template=lab_critical_result` console send params |
| `worker-step4.log:2079` | patient_name | C2 Critical | `template=lab_results_released` console send params |
| `worker-step4.log:2080` | patient_name | C2 Critical | `template=receipt` console send params |
| `worker-step4.log:2393` | patient_name | C2 Critical | `template=receipt` console send params |
| `worker-step4.log:2394` | patient_name | C2 Critical | `template=lab_results_released` console send params |
| `worker-step4.log:2395` | patient_name | C2 Critical | `template=lab_critical_result` console send params |
| `worker-step4.log:2630` | patient_name | C2 Critical | `template=lab_critical_escalated` console send params |
| `worker-step4.log:2631` | patient_name | C2 Critical | `template=lab_critical_escalated` console send params |
| `worker-step4.log:2632` | patient_name | C2 Critical | `template=lab_critical_escalated` console send params |
| `worker-step4.log:2633` | patient_name | C2 Critical | `template=lab_critical_escalated` console send params |
| `worker-step4.log:2634` | patient_name | C2 Critical | `template=lab_critical_escalated` console send params |
| `worker-step4.log:2635` | patient_name | C2 Critical | `template=lab_critical_escalated` console send params |
| `worker-step4.log:2636` | patient_name | C2 Critical | `template=lab_critical_escalated` console send params |
| `worker-step4.log:2637` | patient_name | C2 Critical | `template=lab_critical_escalated` console send params |
| `worker-step4.log:2638` | patient_name | C2 Critical | `template=lab_critical_escalated` console send params |
| `worker-step4.log:2639` | patient_name | C2 Critical | `template=lab_critical_escalated` console send params |
| `worker-step4.log:2640` | patient_name | C2 Critical | `template=lab_critical_escalated` console send params |
| `worker-step4.log:2641` | patient_name | C2 Critical | `template=lab_critical_escalated` console send params |

## Defects

### DEF-001 — Admin-on-behalf share and unshare audits omit the target doctor identity

- Severity: **major** (audit attribution requirement: every on-behalf action
  must record both actor and on-behalf doctor)
- Steps to reproduce:
  1. Use critical order `6E1FBE27`; as admin `POST /lab/orders/{id}/share`
     with `{critical_contact_confirmed:true, reason:"Doctor unavailable; admin
     sharing critical report after contacting patient"}`; inspect audit row.
  2. Ensure active share, then admin `POST /lab/orders/{id}/unshare` with a
     valid reason; inspect audit row.
- Expected: `lab.report_shared` / `lab.report_unshared` audit `after` carries
  `on_behalf=true` **and** `on_behalf_of = Dr A` / `on_behalf_of_name` (and
  reason), matching delegate rows and admin-closure audit fields.
- Actual: admin share row has `actor=admin`, `after.on_behalf=true`,
  `after.on_behalf_of=null`, `delegation_id=null`, `reason` present; admin
  unshare row has `actor=admin`, `after.on_behalf_of=null`,
  `delegation_id=null`, `reason/shares` present. Dr B delegate rows correctly
  include `on_behalf_of=Dr A` + `delegation_id=66579b39-…`. Cause:
  `share_order` / `unshare_order` derive `delegation_acting_for` only for
  `actor.role==DOCTOR`, and admin branches never fill `on_behalf_of` with
  `order.doctor.user_id`. Evidence: `audit-completeness.json`
  (`share_audits_ordinary`, `unshare_audits_ordinary`), `matrix-results.json`.
- Suggested fix: in `reports.share_order` / `unshare_order` set audit
  `on_behalf_of`/`on_behalf_of_name` to the order's doctor for every
  `on_behalf` action (admin and delegate), keeping `delegation_id` null for
  admin; add tests for admin share/unshare audit identity fields.

### DEF-002 — Resend-notice audits for delegate and admin lack on-behalf/delegation context

- Severity: **major** (audit completeness for on-behalf action; Step 4 DEF-003
  persists)
- Steps to reproduce:
  1. Share order `6E1FBE27` as Dr A; advance fake clock >60s.
  2. As Dr B during active A→B delegation call `POST
     /lab/orders/{id}/report/resend`; as admin call the same endpoint.
  3. Inspect `lab.report_notice_resent` audit rows.
- Expected: actor, `on_behalf=true`, `on_behalf_of=Dr A` and delegation ID for
  Dr B (and `on_behalf_of=Dr A`/reason for admin).
- Actual: all three resend rows (Dr A, Dr B, admin) have `after` only
  `{report_id: ...}`; Dr B and admin on-behalf rows contain no
  `on_behalf`/`on_behalf_of`/`delegation_id`. Evidence:
  `audit-completeness.json` (`resend_audits_ordinary`), `matrix-results.json`
  (`share.resend` 200 for Dr A/Dr B during/admin).
- Suggested fix: call `delegation_acting_for(actor, order, "share")` in
  `resend_notice` and include `on_behalf`, `on_behalf_of`, `delegation_id`,
  `reason` in its audit `after`; add delegate/admin audit tests.

### DEF-003 — Report PDF download audit rows are `after:null` and omit delegated on-behalf identity

- Severity: **major** (audit completeness for delegated action; Step 3 DEF-004
  persists)
- Steps to reproduce:
  1. During active A→B delegation, as Dr B call `GET
     /lab/orders/{order}/report/pdf` and `/lab/reports/{report}/pdf` for a
     released order; also as admin/lab roles.
  2. Inspect `lab.report_download` rows for the report entity.
- Expected: `lab.report_download` audit records actor plus `on_behalf_of`/
  `delegation_id` for delegate downloads (and identity context for admin).
- Actual: all `lab.report_download` rows for report `662eabf7-…` (Dr A, Dr B,
  admin, lab tech/senior/lab manager) have `after:null`; Dr B's two rows carry
  actor Dr B but no `on_behalf_of`/`delegation_id` (sensitive PDFs also get a
  separate `lab.sensitive_result_view` row with identities, but the
  `lab.report_download` row itself remains null). Evidence:
  `audit-completeness.json` (`report_download_audits_ordinary`),
  `sensitive-view-audit.json`.
- Suggested fix: resolve delegation context in `report_routes.order_report_pdf`/
  `report_pdf` and include `{on_behalf_of, delegation_id, report_id}` in
  `lab.report_download` audit `after`, for both delegated and admin downloads;
  test delegate PDF audit.

### DEF-004 — Level-1 escalation has channels/outcome only in escalation history, not in the audit log

- Severity: **minor** (audit/history split; operator audit query cannot see L1
  channels/outcome without reading escalation history)
- Steps to reproduce:
  1. Release critical order `73EB65DA` at `11:40Z` with exact Step 5 chain.
  2. Run `run_critical_escalations(now=11:56Z)` and `(now=12:12Z)`; inspect
     alert history and audit rows for alert `9a1db817-…`.
- Expected: every escalation level (1, 2, 3) has an audit entry carrying
  channels and outcome.
- Actual: history rows are L1 ordering_doctor `["in_app","whatsapp"]`
  `notified`, L2 department_head `["whatsapp"]` `notified`, L3 role:admin
  `["in_app","whatsapp"]` `notified`; audit log has `lab.critical_escalated`
  with channels/outcome for L2/L3 (`delivered`, reason Timeout) but only
  `lab.critical_alert_raised` for L1 with `after={item_id,released_at,
  previous_alert_id}` and no channels/outcome (`level1_in_audit_log=false`).
  Evidence: `escalation-audit.json`.
- Suggested fix: record an audit row (e.g. `lab.critical_level_notified`) at
  level-1/start_alert_chain with `level`, `recipient_rule`, `recipients`,
  `channels`, `outcome`, `error`, or include those fields in
  `lab.critical_alert_raised`/subsequent level audit; add per-level audit test.

### DEF-005 — Sensitive delegated acknowledge returns sensitive alert payload with no new sensitive-view audit

- Severity: **minor/moderate** (audit gap for sensitive view; response itself is
  authorized by sensitive delegation and contains test name but not value)
- Steps to reproduce:
  1. Create active sensitive-inclusive delegation `05958acd-…` A→B and release
     sensitive critical order `6CE5034F` (alert `d2d05a9f-…`).
  2. As Dr B `POST /lab/critical-alerts/{alert}/acknowledge` with
     `{action_taken:...}`; diff `lab.sensitive_result_view` audits before/after.
- Expected: every response exposing sensitive alert data under delegation is
  audited (or response masked); acknowledge action creates a sensitive-view
  audit row with both identities.
- Actual: HTTP 200 response includes `test_name="E2E SENSITIVE TEST – NOT
  CLINICAL"` (value not present in ack body) but `sensitive_view_audits_created=0`;
  the ack audit `lab.critical_acknowledged_on_behalf` itself has both identities
  (`on_behalf_of=Dr A`, delegation `05958acd-…`), and prior queue/list views
  were audited; a direct ack without prior view would return sensitive data
  with no `lab.sensitive_result_view` row. Evidence:
  `sensitive-view-audit.json` (`steps` last entry, `ack_audits`).
- Suggested fix: call `audit_sensitive_delegated_view(user, order,
  entity_type="lab_critical_alert", entity_id=alert.id)` inside/after
  `acknowledge_alert` for sensitive items when actor is a delegate (or mask
  sensitive fields in ack response), and assert audit in tests.

### DEF-006 — Department-head/clinical-lead admin-closure review list returns 200 but omits the new Step 12 admin closure

- Severity: **major** (authorization review gap; Step 7 DEF-002 persists)
- Steps to reproduce:
  1. Admin closes critical alert `critical_closure` (`D9C63A05` order; alert
     `…`) at `09:45Z`; keep a second open alert for comparison.
  2. As Dr D (head of `E2E-CLINIC`) call `GET /lab/critical-alerts/admin-closures`.
- Expected: Dr D (authorized clinical lead) sees admin closures, including the
  new Step 12 closure.
- Actual: Dr D gets **200** but `items_count=1` (only historical
  `AAD658B2`, where Dr D was a level-2 recipient) and
  `target_closure_present=false`; admin/lab_manager get 200 with 9 items
  including target closure. Cause remains Step 7 DEF-002:
  `critical_admin_closures` calls `results.list_alerts(user=Dr D,
  filter_name="admin_closures")`, whose `_can_access_alert` restricts a doctor
  to own/delegated/alerts where they were current-level recipient; it does not
  grant department-head review scope. Evidence: `matrix-results.json`
  (`critical.admin_closures` during Dr D vs admin/lab_manager). Note Dr D UI
  route gate from Step 7 remains a related gap (UI not re-opened in this step).
- Suggested fix: bypass `_can_access_alert` row filtering for department-head
  clinical leads on the admin-closures review view (or explicitly grant
  `Department.head_user_id` scope), and expose the existing admin-closures
  endpoint in a UI accessible to clinical leads; test Dr D sees newly closed
  alerts.

## Chat summary

- Step 12 authorization/audit E2E completed on `test/critical-e2e` (console sandbox, fake clock restored to real UTC, 0 open alerts, chain/settings restored, all Step 12 delegations revoked/ended, senior2 INACTIVE, 3 prior Step 9 patient shares preserved); 525/525 matrix calls and 106/106 IDOR attempts matched expected statuses/scope with 0 leaks and 0 mutations; 31/31 privilege-escalation attempts blocked/expected; audit immutability PASS (13 probes, row unchanged, only append-only `audit.export`).
- Matrix covers 35 endpoints × 15 callers (unauthenticated 401, Dr A, Dr B before/during/after, Dr C, Dr D, lab tech, senior, lab manager, admin, receptionist, cashier, pharmacist, patient); share gate 4/4 malformed confirms 422, queue extra fields/filters verified, critical gate allowed calls 200.
- Audit completeness PASS for delegation create/revoke/expiry (18 checked), chain settings (6 updates), admin closures (2), critical communications (12), review actions (4), and 15/21 sensitive-view audits with both identities; **DEF-001** admin share/unshare audits omit `on_behalf_of`, **DEF-002** resend audits lack on-behalf/delegation context, **DEF-003** PDF download audits `after:null`, **DEF-004** level-1 escalation audit lacks channels/outcome, **DEF-005** sensitive delegated acknowledge returns test name with 0 new sensitive-view audits, **DEF-006** Dr D admin-closure list 200 omits new closure.
- Log scan of 5 application logs (backend 8220 lines, worker 2696, beat 1342, frontend 34+174): 61 hit lines — 1 result value (`backend-step4.log:91 GET /lab/search?q=1.9` URL query), 60 patient-name hits (`C2 Critical` 46, `C3 Sensitive` 11, `C4 Amend` 3 from console-adapter `params` logs); 0 test-name, 0 full-phone, 0 token/JWT hits; all hits listed in report and `log-scan-hits.json`.
- Evidence: `docs/changes/e2e-critical/evidence/step-12/` (`matrix-results.json`, `matrix-summary.json`, `idor-results.json`, `privilege-escalation.json`, `audit-completeness.json`, `escalation-audit.json`, `sensitive-view-audit.json`, `log-scan-hits.json`, `cleanup.json`, `db-step12-state.txt`); no product code fixed, no real messages sent.
