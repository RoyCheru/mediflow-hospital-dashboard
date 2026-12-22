# Lab Portal Improvement — Change Note

Branch: `feature/lab-portal-improvement` (from `fix/critical-batch-1` / `e88df69`, which
includes D-01 to D-05 safety fixes; local `main` is stale and `test/critical-e2e` lacks
the fix batch).

Status: **Stage 1b completed — awaiting review.**

## Pre-Stage 1 performance fix: awaiting-review list

- Defect: `GET /lab/results/awaiting-review` issued per-order delegation, alert and
  result queries (N+1). The SQLite benchmark before the fix returned 300 results in
  **0.805 s with 611 queries** and 1,000 results in **2.690 s with 2,013 queries**
  (the existing E2E PostgreSQL measurement was 2.49–4.45 s with ~688 queries at 300).
- Fix (no behaviour change): `access.active_delegation_index` preloads active
  delegations once per list query and `can_act_for_order`/`delegation_acting_for`
  accept an optional preloaded index; `unreviewed_results` now uses projected SQL
  queries for orders/items, batch alert and result-snapshot maps (SQLAlchemy column
  projections), and no longer loads unrelated specimens. Access still runs through
  the single `can_act_for_order` function; sensitive audit rows and sorting are
  unchanged.
- After: 300 results in **0.128 s with 13 queries** and 1,000 results in
  **0.145 s with 16 queries** (same benchmark, target <1 s).
- Five-sample medians on the same fixtures:
  - Before (`12723b2`): 300 -> **0.414 s median, 611 queries**; 1,000 -> **1.297 s
    median, 2,013 queries**.
  - After: 300 -> **0.051 s median, 13 queries**; 1,000 -> **0.137 s median, 16 queries**.
  - Browser UI timing after this fix is still pending (previous E2E at 300:
    8,742 ms widget / 6,415 ms full list; that measurement included the slow API).
- Regression: new `tests/test_awaiting_review_performance.py` (300 and 1,000,
  asserts <1 s) plus the covering-doctor awaiting-review test and sensitive-scope
  review tests pass (5 passed).

## Stage 0 audit

- Decision: no application code, migrations, tests or fixtures changed; all findings and
  open decisions recorded in `docs/changes/lab-portal-improvement-audit.md`.
- Existing surfaces reviewed: lab overview, worklist tabs/cards/order modal/label,
  result entry and Checks, verification queue/batch verify, completed/reports/amendments,
  catalog/approvals/settings, doctor dashboard/widgets, awaiting review, patient record
  and health trends, consultation lab orders/sharing, delegation, patient results portal,
  admin analytics/audit.
- Safety checks confirmed: single access function `can_act_for_order` used by lab order/
  result/report routes; independent verifier enforced (self-verification only with setting
  and audit); critical communication gate/alert chain/delegation/sensitive masking/audit
  redaction existing; append-only/string-length helpers available for reuse.
- Key gaps recorded: no stage-event ledger/helper/backfill/TAT function; no `DeltaRule`
  or `VerificationHold` model (legacy ad-hoc parameter delta fields and seeded delta
  values exist); worklist lacks counts/TAT clocks/blocked filter/stuck threshold/URL
  filters/scan input/barcode graphic/rejected-label rule; lab overview has no KPIs/roll-up;
  doctor awaiting-review lacks filters/per-row values/previous final/sparkline and has a
  measured N+1 performance failure; no specimen/order tracker or reception stage view;
  covering-doctor access stops at lab endpoints (consultation/patient/trends direct
  ownership); review-before-share conflict recorded; no axe tests.
- Stage 0 open decisions listed in the audit (§5): TAT metric definitions; comment/delta-
  rule reviewers; batch second-confirmation threshold; mandatory sex on lab orders;
  stuck thresholds/recipients; covering-doctor clinical read boundary; review-gates-share
  rule; legacy delta config vs DeltaRule; existing escalation default preservation;
  seeded TAT values; conditional Stage 6 patient card.

## Stage 1a — stage events, metrics and backfill

- Decisions applied:
  - TAT is in minutes. Metrics in `app/lab/stage_constants.py`:
    `collected_to_verified` (catalog target metric), `received_to_verified`, and
    `verified_to_critical_acknowledged`. `verified_to_released` is not defined as a
    separate metric because current `_release` verifies and releases in one step with
    the same timestamp (item status goes directly to `verified`/`amended`).
  - Catalog targets use the pinned test version's `tat_routine_minutes` /
    `tat_stat_minutes` by order priority, applied to `collected_at -> verified`.
    `LabOrderItem.expected_ready_at` is nullable and only set when a target exists.
    Seeded TAT values remain untouched in this part; decision 10 cleanup/demo seed
    will land with the DeltaRule/demo seed work in Stage 2 (no new hardcoded values).
- Model/migration `0024_lab_order_item_events`:
  - New `app/lab/event_models.py::LabOrderItemEvent` (`lab_order_item_events`):
    `item_id`, `stage`, `occurred_at`, nullable `actor_user_id`, `source`
    (`user`/`system`/`backfill`), nullable `specimen_id`/`result_id`/`alert_id`,
    optional `reason_code`, unique `idempotency_key`; indexes on
    `(item_id, occurred_at)` and `(stage, occurred_at)`.
  - Append-only ORM listeners plus database triggers through `make_append_only`
    (`trg_lab_order_item_events_*`), enforced on SQLite and PostgreSQL.
  - Adds nullable `lab_order_items.expected_ready_at` (`DateTime(timezone=True)`).
- Helper and TAT:
  - `app/lab/stage_events.py::record_stage_event` is the one append-only writer:
    validates stage/source, canonicalizes IDs, deterministic idempotency key
    (including related IDs and reason code), checks pending/DB duplicates, adds the
    event in the caller transaction (no commit). `source` defaults to `user` when
    an actor is supplied and `system` otherwise.
  - `app/lab/stage_tat.py`: `catalog_tat_minutes`, `expected_ready_at`,
    `compute_tat`/`compute_tat_metrics`; handles recollection restart boundary,
    missing stages returning `"unknown"`, UTC elapsed durations across DST.
  - `app/cli.py`: `flask backfill-lab-events [--dry-run]`, backed by
    `app/lab/stage_backfill.py::backfill_lab_events`; reconstructs events from
    audit rows, specimen recollection chains and status timestamps, never guesses
    missing times, reports `items`, `events_created`, `events_would_create`,
    `events_existing`, `items_incomplete`; dry-run writes nothing; idempotent by
    event signature/reference even when live event timestamps differ slightly
    (rejection/recollection).
- Transition call sites routed through `record_stage_event` in Stage 1a:
  - `app/lab/orders.py::sign_order` — `ordered` per item at signing.
  - `app/lab/orders.py::_set_item_status` — status mapping
    (`cleared_for_lab`→`billing_cleared`, `sample_collected`→`collected`,
    `sample_received`→`received`, `in_processing`→`processing_started`,
    `results_entered`→`resulted`, `verified`→`verified`, `amended`→`amended`,
    `cancelled`→`cancelled`); supports `event_stage=None` for the rejection reset.
    Call sites: `_clear_items` (payment/claim/override clearance),
    `cancel_item`/`cancel_order`, `collect_specimen`, `receive_specimen`,
    `process_specimen`, `reject_specimen`, `results.submit_item`,
    `results.return_item`, `results._release`.
  - `app/lab/orders.py::_set_specimen_status` — maps `collected`→`collected`,
    `received`→`received`, `in_processing`→`processing_started`,
    `rejected`→`rejected`; call sites `collect_specimen`, `receive_specimen`,
    `process_specimen`, `reject_specimen`, `_close_empty_specimens` (cancelled
    specimen itself has no item stage). Duplicate specimen/item writes in the same
    transition collapse through the idempotency key.
  - `app/lab/orders.py::reject_specimen` — `rejected` (rejected specimen id,
    rejection code) and `recollection_requested` (recollection specimen id,
    rejection code) per affected item; the status reset back to
    `cleared_for_lab` deliberately suppresses a second `billing_cleared`.
  - `collect_specimen` sets `expected_ready_at` from the pinned catalog target.
  - Stage 1b will add result/amendment/alert/report/review/shared transitions and
    the transition architecture guard.
- Tests:
  - New `tests/test_lab_stage_events.py` (8 tests): exactly one event per
    item/specimen transition, actor/source/related IDs, duplicate/double-collect
    and rollback, ORM + DB append-only refusal, rejection/recollection/cancel
    stages, catalog TAT/priority target, TAT rework/missing/DST, backfill dry-run,
    idempotence, live-event dedupe and incomplete-history count.
  - New `tests/test_lab_stage_events_migration.py`: 0024 upgrade/downgrade/upgrade
    round trip, indexes, append-only triggers and `expected_ready_at`.
  - `tests/test_string_length_contract.py`: stage/source constants fit columns.
  - All existing migration-head assertions updated to `0024_lab_order_item_events`
    (including the 0023 downgrade-refusal test expecting 0023 after 0024 downgrade).
- Verification:
  - SQLite new suite + migration + string contract: 15 passed; final targeted
    (including all migration head tests): 21 passed; lab orders regression:
    28 passed, 1 skipped; lab results regression: 43 passed.
  - PostgreSQL: fresh migration upgrade to 0024, downgrade to 0023 (table and
    column removed), re-upgrade passed against disposable
    `mediflow_stage1a_migtest`; `tests/test_lab_stage_events.py` 8 passed on
    `mediflow_fixbatch1_test`.
  - Stage 1b full suites/Postgres critical-flow regression are still pending.

## Stage 1b — result, amendment, alert, report and review transitions

- Event writes wrap existing logic without changing side-effect order; every write is in
  the caller's transaction (no commit inside `record_stage_event`):
  - `results._release`: explicit `Stage.VERIFIED` and `Stage.RELEASED` events at
    `when` (normal release and amendment release); `_set_item_status` emits `verified`
    for a normal item and `amended` for an amendment item (deduped through the shared
    key for the normal `verified` event).
  - `results.start_amendment` -> `amendment_started` at `started_at`;
    `submit_amendment` -> `amendment_submitted` at `submitted_at`;
    `cancel_amendment` -> `amendment_cancelled` at `cancelled_at`.
  - `results.acknowledge_alert` -> `critical_acknowledged` at `now` with `alert_id`
    and actor; amendment system closures (`acknowledged_by_id` null) do not emit it.
  - `results.review_order` -> `reviewed` for each released (VERIFIED/AMENDED with
    `released_at`) item at `now`/actor.
  - `reports.share_order` -> `shared` for each released item at `shared_at`/actor;
    `reports.notify_amended` auto-share -> `shared` with source `system` at
    `shared_at` for each released item.
  - Result submit/return remain routed through `_set_item_status` (`resulted` /
    `processing_started`); cancellation remains the same helper route.
- Shared idempotency key scheme: `canonical_idempotency_key` is now
  `"{item_id}|{stage}|{occurred_at UTC ISO}"`; related IDs and reason codes stay on
  the event but are not part of the key so a live transition and its backfill match.
  `reject_specimen` audit after payloads now include `"at"` (metadata, allowed by
  audit redaction) so live rejection/recollection times and backfilled times converge.
- Backfill extended to amendments (`amendment_started/submitted/cancelled`, and
  `verified/released/amended` at `verified_at`), alert acknowledgements (only real
  user acknowledgements; `acknowledged_by_id` required), reviews, shares
  (including auto-amendment shares) and live release events, using the model
  timestamps for exact transition instants. Current backfill never sets
  `expected_ready_at`.
- New tests added in this part:
  - `tests/test_lab_stage_events.py`:
    `test_expected_ready_at` behaviour extended inside
    `test_catalog_tat_target_sets_expected_ready_at_and_priority_path`;
    `test_result_submit_and_release_write_resulted_verified_released_once`;
    `test_amendment_events_add_without_rewriting_history`;
    `test_amendment_cancel_writes_event_and_keeps_history`;
    `test_critical_acknowledgement_writes_event`;
    `test_review_and_share_write_events_once`;
    `test_verification_failure_rolls_back_release_events`;
    `test_backfill_after_live_full_flow_creates_nothing`;
    `test_live_event_after_backfill_reuses_key_and_creates_no_duplicate`;
    `test_transition_failure_rolls_back_event_with_transition`.
  - `tests/test_architecture_guards.py`:
    `test_every_lab_transition_writes_a_stage_event_or_uses_the_stage_helper`,
    `test_stage_constants_cover_status_maps`.
  - Fixed `tests/test_lab_reports.py::test_amendment_requires_a_senior_and_a_different_verifier`
    to select the `k` result row by parameter code for version 1/2 (PostgreSQL row
    order exposed an ordering assumption in the test; product behaviour unchanged).
- Verification:
  - Full SQLite backend suite: **802 collected -> 790 passed, 12 skipped, 0 failed**
    after solo reruns of 4 load-induced parallel-chunk failures (perf 1,000 timing,
    2 `test_lab_results` fixture errors, 1 lab-engine error) and 67 tests recovered
    from interrupted parallel chunk list files; all 802 node IDs accounted for.
  - Full frontend suite: **18 files / 77 tests passed**.
  - PostgreSQL regression set (`test_lab_stage_events.py`,
    `test_architecture_guards.py`, `test_critical_alert_amendments.py`,
    `test_lab_reports.py`, `test_covering_doctor_escalation.py`,
    `test_sensitive_scope_policy.py`): **80 tests**, 79 passed in parallel chunks and
    the one order-dependent `test_lab_reports` test passed solo after the test fix
    (effective **80/80**).
  - Postgres migration `0024` fresh upgrade/downgrade/re-upgrade verified earlier;
    `LabOrderItemEvent` FKs are all `ON DELETE RESTRICT` (`confdeltype='r'` on
    Postgres).
  - Seeded TAT/delta cleanup + demo seed script are explicitly deferred to the start
    of Stage 2 (before any TAT clock is displayed), per review decisions.

## Verification

- Stage 0 is documentation-only; no code/test suite rerun warranted. Existing unrelated
  workspace files (`backend/docs/PRD.md` deletion, `backend/docs/MediFlow-PRD.md`,
  phase5/uat evidence) were left untouched.

## Transition call sites (all stages)

Stage 1a call sites are listed above. Stage 1b call sites:
`results._release`, `results.start_amendment`, `results.submit_amendment`,
`results.cancel_amendment`, `results.acknowledge_alert`, `results.review_order`,
`reports.share_order`, `reports.notify_amended`; result submit/return still route through
`results.submit_item` / `results.return_item` -> `orders._set_item_status`. Later stages
will append their call sites here.
