# Step 13 — Existing data and defaults

Branch: `test/critical-e2e`. Work used throwaway database copies on the isolated
PostgreSQL (`mediflow-critical-e2e-pg`); console sandbox active, no real
messages. The original `mediflow_critical_e2e` and
`mediflow_critical_e2e_pre` databases were not modified. Evidence files are in
`docs/changes/e2e-critical/evidence/step-13/`.

## Test databases and setup

- **Pre-phase copy `mediflow_critical_e2e_step13_pre`**: cloned from the
  existing pre-migration fixture `mediflow_critical_e2e_pre` (base fixtures +
  pre alert `a78edfca-…`, order `7D6A0F0A`, released `2026-12-18T12:44:30Z`),
  then downgraded to `0021_lab_catalog_bulk` (4.32s) to recreate a true
  pre-0022 schema. The pre-0022 app from commit `091c3c9` was extracted and run
  on a separate port; through its API flows two more critical alerts were
  created on the existing pre visit/test:
  - **E** order `246D66CB` (id `246d66cb-…`), item `c73761fc-…`, alert
    `167f8464-…`, value `2.2`, released `2026-12-19T14:48:15Z`.
  - **U** order `264AE9F9` (id `264ae9f9-…`), item `298ad87f-…`, alert
    `66b06829-…`, value `2.3`, released `2026-12-19T14:48:58Z`.
  The old pre-0022 escalation job (`run_critical_escalations(now=release+31m)`)
  was run once before migration: it escalated **both a78 and E** to admin
  (`escalated_at=2026-12-19T15:19:15Z`, `escalated_to=[E2E Admin]`, one
  `lab.critical_escalated` notification each); U was created after that job and
  left un-escalated. Pre-migration state: `pre-migration-state.txt`,
  `old-pre-job-before-after.json`, `old-pre-created-E.json`,
  `old-pre-created-U.json`.
  - `0022_covering_doctor_escalation` was then applied forward with the current
    app (2.67s; `migration-pre-clone-upgrade-0022.log`). Post-migration state:
    all 3 alerts open, `current_level=1`, `delivery_state='delivered'`,
    `current_recipient_id=NULL`, `last_notified_at=NULL`, escalation-history
    table empty; old `escalated_at`/`escalated_to` remain on a78 and E
    (`post-migration-pre-state.txt`).
  - The upgraded copy was served by a temporary current-app Flask process on
    port 5051 with its own fake-clock file; UI evidence used the existing
    frontend with API requests proxied to that server (screenshots/JSON below).
    Temporary servers were stopped afterwards; primary services/clock remained
    untouched and healthy.
- **Larger fresh-DB copy `mediflow_critical_e2e_step13_rollback`**: clone of
  the fresh primary database `mediflow_critical_e2e` (29 MB; 401 orders, 87
  alerts, 34 delegations, 243 escalation rows, 9,667 audit rows, 3,539
  notifications) used for rollback/forward and migration timing.

## Checks

| Check | Result | Evidence |
| --- | --- | --- |
| 1. After migrating, open alerts still show in queue and banner with sensible level/delivery state and can be acknowledged; report level/state | **PASS for visibility and acknowledgement; PARTIAL/FAIL for sensible migrated state on pre-escalated alerts (DEF-001)** | `post-migration-pre-state.txt`, `pre-alert-ack-and-queue.json`, `ui-pre-alert.json`, `pre-alert-banner-doctor.png`, `pre-alert-queue-labmanager.png`: after migration all 3 pre alerts were open in Dr Pre Doctor's API queue and banner and in lab manager's queue. Migration assigned **all three** `current_level=1`, `delivery_state='delivered'`, `current_recipient_id=NULL`, `last_notified_at=NULL`, empty `escalation_history`; a78/E retained old `escalated_at=15:19:15Z` and `escalated_to=[admin]`. UI banner showed 3 rows for orders `7D6A0F0A`, `246D66CB`, `264AE9F9` with `Acknowledge` buttons (3/3) and the word `escalated` on a78/E; lab-manager queue KPI `Critical alerts 3`, rows all showed `Level 1` / `Delivered` and `Escalated 19 Dec 2026, 18:19` on a78/E. The un-escalated alert U (`66b06829-…`) was acknowledged by Pre Doctor via `POST /lab/critical-alerts/{id}/acknowledge {"action_taken":"Step 13 pre-migration open alert acknowledgement"}` → **200**, `acknowledged_at=2026-12-19T15:30:00Z`, `acknowledged_by=Pre Doctor`, and disappeared from the open queue (doctor queue went from 3 to 2 rows: a78 and E). Level 1/Delivered is consistent for un-escalated U; for pre-escalated a78/E the queue simultaneously shows `Level 1 Delivered` and an old `Escalated` timestamp, and `current_recipient_id`/`last_notified_at` are null — see DEF-001. |
| 2. Pre-migration alert already past timeout and escalated to admins must not escalate again/restart chain or send duplicate notifications when job first runs | **FAIL — DEF-001** | `old-pre-job-before-after.json`, `pre-alert-job-first-run.json`: before migration old job escalated a78 and E to admin with exactly 1 `lab.critical_escalated` notification each (`fd042ea6-…`, `d5ee8f72-…`; 2 total). Migration kept old `escalated_at`/`escalated_to` but reset new chain columns to defaults. First run of the new `run_critical_escalations(now=2026-12-19T15:30:00Z)` returned `{"escalated":2}`: both a78 and E advanced `current_level` 1→2, `delivery_state=delivered`, `current_recipient_id=admin a03bacbc-…`, `last_notified_at=15:30Z`, overwrote `escalated_at` from `15:19:15Z` to `15:30Z`, appended a level-2 `role:admin`/`["in_app"]`/`notified` history row, created 2 new `lab.critical_escalated` audit rows, and created 2 **duplicate** notifications with new dedupe keys `lab.critical_escalated:<alert>:level2:a03bacbc-…` (each alert now has 2 escalation notifications: old `lab.critical_escalated:<alert>:<admin>` + new level2 key; total escalation notifications 2→4). U was already acknowledged so had no new escalation. Expected: legacy escalated alerts must not escalate again or send duplicate notifications/restart chain. |
| 3. With no chain configured and no delegations, run entire Step 2 flow again; confirm identical default behavior (ordering doctor → admins after `critical_escalation_minutes`) | **PASS** | `pre-step2-default-flow.json`, `pre-clone-final-state.txt`: `GET /lab/escalation-settings` returned `is_default=true`, default levels L1 `ordering_doctor` timeout `30` channels `["in_app","whatsapp","sms"]`, L2 `role:admin` timeout null channels `["in_app"]`; DB `lab.critical_escalation_chain` rows = **0**, `doctor_delegations` rows = **0**. Full Step 2 flow through API on the upgraded copy: created/signed order `1A7475E7` (`9b3641f4-…` alert), paid, collected/received/processed, entered `k=2.1` critical, submitted, recorded communication, verified/released at `16:00Z`. Alert at release: `current_level=1`, `delivery_state=delivered`, `current_recipient=Pre Doctor`, history `[(1, ordering_doctor, ["in_app","whatsapp","sms"], notified)]`; notification `lab.critical_result` to Pre Doctor only. Job at `16:29Z` (before 30m) returned `{"escalated":0}` (still level 1, 1 notification). Job at `16:30Z` returned `{"escalated":1}`: alert `current_level=2`, `delivered`, recipient Pre Admin `a03bacbc-…`, history L1 ordering_doctor notified + L2 `role:admin`/`["in_app"]`/notified; notification `lab.critical_escalated` to admin `a03bacbc-…` with body `A critical lab result for Pre Patient (order 1A7475E7) has not been acknowledged by Pre Doctor after 30 minutes.` Acknowledge at `16:35Z` → 200; final open alerts 0, chain rows 0, delegations 0. Behavior matches pre-existing default: ordering doctor first, admins after 30 minutes. |
| 4. Roll back last migration on fresh DB if supported, forward again, report data loss | **PASS for rollback support/execution; destructive data loss reported** | `rollback-downgrade-0021.log`, `rollback-upgrade-0022.log`, `rollback-before.json`, `rollback-after_downgrade.json`, `rollback-after_upgrade.json`: migration `0022` implements a working `downgrade()`; downgrade `0022→0021` succeeded in **6.10s** and upgrade `0021→0022` succeeded in **4.76s** on the larger fresh-DB clone. Schema restored cleanly; old columns/rows preserved (`lab_orders` 401, `lab_critical_alerts` 87, `audit_logs` 9,667, `notifications` 3,539, `departments` 1; old `acknowledged_at` 87, `escalated_at` 25, `escalated_to` 25). **Data loss:** downgrade drops `doctor_delegations` (**34 rows**) and `lab_critical_alert_escalations` (**243 rows**), and drops new columns on `lab_orders` (`reviewed_at` 12 rows, `reviewed_by_id` 12, `reviewed_on_behalf_of_id` 6, `review_note` 12) and `lab_critical_alerts` (`current_level>1` 25, `delivery_state` non-delivered 6, `current_recipient_id` 78, `last_notified_at` 84, `action_taken` 85, `acknowledged_on_behalf_of` 25, `previous_alert_id` 4) and `departments.head_user_id` (1). Forward migration recreates tables/columns with defaults, leaving all these new-data values **0/empty**; the lost data is not recoverable from the migration. |
| 5. Migration time on larger copy of data | **4.76s upgrade; 6.10s downgrade** | `rollback-upgrade-0022.log` (`ELAPSED_SECONDS=4.76`), `rollback-downgrade-0021.log` (`ELAPSED_SECONDS=6.10`): `/usr/bin/time` on `flask db upgrade`/`downgrade` for the 29 MB clone (401 orders, 87 alerts, 34 delegations, 243 escalation rows, 9,667 audits). Small pre-clone migration took 2.67s upgrade / 4.32s downgrade (`migration-pre-clone-upgrade-0022.log`, `migration-pre-clone-downgrade-0021.log`). |

## Defects

### DEF-001 — Pre-existing escalated alerts get default level 1/delivered and are re-escalated with duplicate notifications on first job run

- Severity: **major** (existing critical-alert data state is misrepresented after
  migration; duplicate escalation notifications and overwritten escalation
  timestamp/audit on first job)
- Steps to reproduce:
  1. On a pre-0022 database, release a critical result and run the pre-0022
     escalation job so `lab_critical_alerts.escalated_at` is set and
     `escalated_to` contains admin(s) with one `lab.critical_escalated`
     notification (reproduced on a78 `7D6A0F0A` and E `246D66CB`).
  2. Apply `0022_covering_doctor_escalation`; inspect the alert/API/UI.
  3. Run the new `run_critical_escalations` job at a time past
     `released_at + critical_escalation_minutes`; inspect alert fields,
     escalation history, audit rows and notifications.
- Expected: pre-existing escalated alerts must not be re-escalated or restart
  the new chain and must not send duplicate notifications; new
  `current_level`/`delivery_state` (and recipient/timer) should represent the
  already-escalated state sensibly.
- Actual: migration 0022 only adds columns with defaults (`current_level=1`,
  `delivery_state='delivered'`, `current_recipient_id=NULL`,
  `last_notified_at=NULL`) and does not migrate old `escalated_at`/`escalated_to`
  into the new level/timer/history; escalation history is empty. Queue shows
  `Level 1 Delivered` alongside old `Escalated 15:19`; banner shows `escalated`.
  On first new job run at `15:30Z`, both old escalated alerts advance 1→2,
  overwrite `escalated_at` to `15:30Z`, add level-2 history/audit rows, and
  create new `lab.critical_escalated` notifications whose dedupe key contains
  `:level2:` (old notification key had no level), so each alert has 2
  escalation notifications (total 2→4) (`pre-alert-job-first-run.json`).
  Evidence: `pre-migration-state.txt`, `post-migration-pre-state.txt`,
  `old-pre-job-before-after.json`, `pre-alert-job-first-run.json`,
  `ui-pre-alert.json`, `pre-alert-banner-doctor.png`,
  `pre-alert-queue-labmanager.png`.
- Suggested fix: add a data backfill in migration 0022 (or follow-up data
  migration) for legacy alerts with `escalated_at IS NOT NULL`: populate
  `current_level`/`current_recipient_id`/`last_notified_at`/`delivery_state`
  and an escalation-history row matching the pre-0022 escalated-to-admin state
  (or preserve legacy columns and make `run_critical_escalations` treat
  non-null legacy `escalated_at` as already at the admin/final level and skip
  further escalation/notifications). Also consider setting
  `current_recipient_id`/`last_notified_at` from legacy data for un-escalated
  open alerts so `delivered` is not reported with null recipient/timer. Add a
  migration test with pre-0022 escalated alert asserting no job re-escalation
  and no duplicate `lab.critical_escalated` notification.

## Notes

- The upgraded `step13_pre` copy still has no backfilled `lab_critical_escalated`
  notification-rule/template rows from the new catalog (36 rules / 176
  templates; Step 0 DEF-001 remains); runtime fallback worked for the Step 2
  flow and escalation notifications.
- Temporary Step 13 helper servers/ports (5051/8086) and the old-commit app
  server (5052) were stopped after evidence capture; primary `mediflow_critical_e2e`
  remained at `0022`, primary services healthy, clock real. Rollback/forward
  test database retains the post-upgrade schema with new-table/column data
  cleared (expected loss documented above).

## Chat summary

- Step 13 existing-data/defaults E2E completed on `test/critical-e2e` using cloned throwaway DB copies: pre-phase copy `step13_pre` (old commit `091c3c9` created escalated alerts a78/E and open un-escalated U before current 0022 migration) and larger fresh-DB clone `step13_rollback` (29 MB, 401 orders, 87 alerts).
- Check 1 PASS for visibility/ack: after migration all 3 open alerts show in doctor banner and lab-manager queue and U acknowledges 200; all got defaults `current_level=1`, `delivery_state=delivered`, `current_recipient_id=NULL`, `last_notified_at=NULL`, empty history (pre-escalated a78/E retained old `escalated_at`/`escalated_to`, causing contradictory `Level 1 Delivered` + Escalated UI).
- Check 2 FAIL (DEF-001): first new job at 15:30Z returned escalated 2, re-escalated pre-escalated a78/E to level 2, overwrote `escalated_at`, added history/audit and duplicate `lab.critical_escalated` notifications via new `:level2:` dedupe keys (2→4 total).
- Check 3 PASS: no chain configured (`is_default=true`, chain rows 0) and no delegations; full Step 2 flow order `1A7475E7` delivered level 1 to ordering doctor, job at 16:29 escalated 0, job at 16:30 escalated 1 to admin `a03bacbc-…` with expected notification; acknowledged cleanly.
- Check 4/5: downgrade supported and works (0022→0021 6.10s, forward 4.76s on larger copy) but is destructive: lost 34 delegation rows, 243 escalation rows, 12 reviewed-order states, 25 escalated alert levels/78 recipients/84 timers/85 actions/25 ack-on-behalf/4 previous links, and 1 department head; old order/alert/audit/notification counts and old escalation/ack columns preserved. Evidence: `docs/changes/e2e-critical/evidence/step-13/`.
