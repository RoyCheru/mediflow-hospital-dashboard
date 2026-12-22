# Lab Portal Improvement — Change Note

Branch: `feature/lab-portal-improvement` (from `fix/critical-batch-1` / `e88df69`, which
includes D-01 to D-05 safety fixes; local `main` is stale and `test/critical-e2e` lacks
the fix batch).

Status: **Stage 0 completed — audit only; waiting for go-ahead before Stage 1.**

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

## Verification

- Stage 0 is documentation-only; no code/test suite rerun warranted. Existing unrelated
  workspace files (`backend/docs/PRD.md` deletion, `backend/docs/MediFlow-PRD.md`,
  phase5/uat evidence) were left untouched.

## Transition call sites (Stage 1 to update later)

Not yet implemented; Stage 1 will route all item/order/specimen/result/amendment/alert/
report/review/sharing transitions through `record_stage_event` and list every call site
here.
