# Step 0 — Environment

Branch: `test/critical-e2e`. All test records are synthetic; phones/emails are
masked in this report. No real messages were sent; the console/sandbox adapter
was active.

## Checks

| Check | Result | Evidence |
| --- | --- | --- |
| Read PRD critical-result, sharing, sensitive-result and RBAC requirements | PASS | `evidence/step-00/docs-read-check.txt`: LAB-13 (critical communication/alert/escalation), LAB-15/16 (official PDF report/sharing/amendments), LAB-17 (sensitive test no external content), TRD-12/14 (sensitive visibility/audit), AUTH-2/G4/G7 and §5 Role Permissions Matrix. |
| Read `docs/changes/covering-doctor-escalation.md` and branch change description | PASS | `evidence/step-00/docs-read-check.txt`: change note sections and commits `9e41b83`, `23c23de`, `447f41e`; note documents 11-point check and deviations. |
| Read PR description | BLOCKED | `evidence/step-00/pr-description-check.txt`: no PR exists (prior step: `gh` CLI/token unavailable); commit messages + change note reviewed instead. |
| Fresh DB `mediflow_critical_e2e` created and all migrations applied cleanly | PASS | `evidence/step-00/migration-primary.log`: migrations `0001` → `0022_covering_doctor_escalation` all succeeded; DB verification: head `0022_covering_doctor_escalation`, 85 public tables (`migration-db-verification.txt`). |
| Pre-existing DB `mediflow_critical_e2e_pre` created at `0021` with an **OPEN** critical alert from before this phase | PASS | Built with pre-0022 app commit `091c3c9` using app API flows (no direct alert insert): order/collect/receive/enter/critical communication/verify; alert `a78edfca-39e4-4426-9e62-93ac796aa060`, `acknowledged_at IS NULL` (`pre-alert-before-upgrade.txt`, `migration-pre-to-0021.log`). |
| Current `0022` migration applies cleanly to pre-existing open-alert data | PASS | `evidence/step-00/migration-pre-to-0022.log`: `Running upgrade 0021_lab_catalog_bulk -> 0022_covering_doctor_escalation`; `migration-db-verification.txt`: head `0022`, 2 new tables + `departments.head_user_id` present, open alert preserved with `current_level=1`, `delivery_state=delivered`, `acknowledged_at NULL`. |
| New notification rules/templates exist on upgraded pre-existing DB | FAIL | `evidence/step-00/data-inventory.txt`: fresh DB has 5 new rules and 20 new templates; upgraded `0021→0022` DB has **0** new rules and **0** new templates (DEF-001). |
| Backend, worker, scheduler and frontend started and healthy | PASS | `evidence/step-00/services-running-verification.txt`: Flask `:5050` health `{"status":"ok"}`, Celery worker `celery@TDL-CROY ready`, beat sending due tasks every 60s, worker receiving/succeeding tasks, frontend `:8085/auth/login` HTTP 200/title `Sign in — MediFlow`. Logs: `backend-sandbox-log.txt`, `worker-log.txt`, `beat-log.txt`, `frontend-log.txt`. |
| Sandbox adapter active (console) and no real messages | PASS | `evidence/step-00/sandbox-adapter-verification.txt`: app config `MESSAGING_MODE=console`, `EMAIL_PROVIDER=console`; WHATSAPP/SMS/EMAIL channel configs `provider=console, enabled=True`; test messages returned SENT provider refs `wa-sim-…`, `email-sim-…`; masked app captures `Simulated WhatsApp/SMS/email to=…` in `backend-sandbox-log.txt`. |
| How to force provider failure works without real messages | PASS | `evidence/step-00/provider-failure-webhook-example.json`: status webhook marked delivery `sms-sim-…` `FAILED`, error `Simulated provider failure`; DB row confirmed `SMS|FAILED|Simulated provider failure`. Recipe documented in `env.md`. |
| Clock control works (set clock, run job, move forward) | PASS | `evidence/step-00/clock-before-grace.txt` (`--now 16:00Z`, marked 0), `clock-after-grace.txt` (`--now 16:31Z`, marked 1), `clock-rerun.txt` (`--now 16:40Z`, marked 0); DB `appointments` `NO_SHOW`, history `SCHEDULED→NO_SHOW` system (`data-inventory.txt`); escalation clock hook at `17:00Z` returned `{'escalated': 0, 'minutes': 30}` (`clock-escalation-hook.txt`). |
| Users created with masked E.164 phones; Dr E has no phone | PASS | `evidence/step-00/data-inventory.txt`: Admin + Dr A/B/C/D + lab tech/senior/manager/reception/cashier/pharmacist all ACTIVE with `+2547000100xx`/`+2547000100xx`-pattern masked phones; Dr E ACTIVE with `NO_PHONE`; patient C1 user ACTIVE. Exact synthetic credentials/IDs in `env.md`. No secrets/full phones in this report. |
| Staff accounts carry WhatsApp consent | FAIL | `evidence/step-00/data-inventory.txt`: `users` has no consent columns; consent records exist only for patients (all 4 patients have WHATSAPP + EMAIL `granted=t`). No app flow can record staff WhatsApp consent; setup could only set E.164 phone (DEF-002). |
| Patients C1–C4 created via app flows | PASS | `evidence/step-00/data-inventory.txt` and `primary-api-log.jsonl`: C1 `MF-2026-000001` (`6007a467-…`), C2 `MF-2026-000002` (`3a3c7821-…`), C3 `MF-2026-000003` (`4cdfba2b-…`), C4 `MF-2026-000004` (`ee8edc65-…`); all four have WHATSAPP and EMAIL consent granted (`t`). |
| Catalog configured with `E2E TEST – NOT CLINICAL` critical limits | PASS | `evidence/step-00/data-inventory.txt`: `E2EORD` version 1 approved, non-sensitive, parameter `k`, range `low=3.5, high=5.1, critical_low=2.5, critical_high=6.5`, plausibility `1/12`; sensitive variant `E2ESENS` version 1 approved, `is_sensitive=true`, same limits. Limits recorded in `env.md`. |
| `env.md` and `step-00.md` written with required environment details | PASS | `docs/changes/e2e-critical/env.md` (URLs, synthetic users/IDs, patient IDs, clock control, sandbox capture, provider-failure recipe, isolated DBs) and this file. |

## Defects

### DEF-001 — Upgraded databases do not receive the new covering-doctor/escalation notification rules and templates

- Severity: **major**
- Steps to reproduce:
  1. Create a database at revision `0021_lab_catalog_bulk` (using a pre-0022 app/commit `091c3c9`) and create/upgrade normal data, including an open critical alert (`mediflow_critical_e2e_pre` in this environment).
  2. Run the current `0022_covering_doctor_escalation` migration.
  3. Query `notification_rules` for `lab.delegation_created`, `lab.delegation_revoked`, `lab.delegation_expired`, `lab.critical_not_reached`, `lab.critical_alert_closed`; query `notification_templates` for their template keys.
- Expected: the new rules/templates added in `app/notifications/catalog.py` are backfilled for existing databases, just as migration `0018_lab_report_notifications` did for previously added rules; fresh DB (`mediflow_critical_e2e`) has them (5 rules, 20 templates).
- Actual: upgraded `mediflow_critical_e2e_pre` has **0** rows for those 5 rules and **0** rows for the 5 template keys (36 rules / 176 templates total vs 41 / 196 on fresh). Runtime `notify()` falls back to `DEFAULT_RULES_BY_EVENT`/`DEFAULT_TEMPLATES`, so basic delivery still occurs, but admin Notification Rules/Templates settings cannot list or update these new events on upgraded installations (`PATCH /admin/notification-rules/<event>` returns 404 if row absent).
- Suggested fix: add an idempotent data backfill (in migration `0022` or a follow-up data migration) seeding `DEFAULT_RULES` and `DEFAULT_TEMPLATES` for missing new event keys/templates; add a migration test that upgrades a database populated at `0021` and asserts the new rules/templates exist.

### DEF-002 — Staff accounts have no WhatsApp consent representation

- Severity: **major**
- Steps to reproduce:
  1. Create staff users (doctor/admin) through `POST /api/v1/admin/users` with a phone.
  2. Try to record their WhatsApp consent through any app flow.
  3. Inspect `information_schema.columns` for `users` matching `%consent%` and inspect `consent_records`.
- Expected: staff phone numbers can be accompanied by a recorded WhatsApp consent/opt-in (as requested for the E2E staff population) or an explicit app-supported staff opt-in mechanism.
- Actual: no staff consent column/table/endpoint exists; `consent_records` references only `patient_profiles`. Staff external notifications are gated only by rule channels/`staff_external` context and phone presence. In this environment all staff got E.164 phones but WhatsApp consent could not be stored; all four patients have consent records (`WHATSAPP` and `EMAIL` granted).
- Suggested fix: add a staff-level channel consent/opt-in record and API (and enforce it in staff external delivery before queueing WhatsApp/SMS/email), or explicitly document and implement a staff notification preference/consent model; add tests covering staff opt-out and consent enforcement. Until fixed, QA results involving staff external notifications should note that consent is not enforced in the sandbox environment.
