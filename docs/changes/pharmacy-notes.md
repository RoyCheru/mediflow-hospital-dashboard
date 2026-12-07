# Pharmacy inventory, drug pricing and dispensing (PHM-1 to PHM-8, ADM-6, ADM-7)

Branch: `feat/pharmacy-inventory-and-pricing`, from `fix/todays-schedule-and-no-show`.

Why not `main`: this work depends on code that exists only on unmerged branches:
- the notification service, rules and `system_settings` store
  (`feat/notifications-and-channel-settings`), used for low-stock, expiry and
  reconciliation alerts and the pharmacy settings;
- the append-only trigger helper `app/common/append_only.py`
  (`fix/todays-schedule-and-no-show`), reused for the ledger and the
  dispensing audit log;
- the BIL-16 to BIL-19 invoice rules underneath both.

## Discovery

Evidence was gathered on 2026-12-01 against the code at `fbbf559`, the dev
database (Postgres, `public`) and the test app.
`backend/tests/test_pharmacy_discovery.py` holds the tests.

### 1. Prices and history

- **Service prices are already effective-dated.**
  - `ServicePrice` (`app/scheduling/models.py`) has `amount_minor` (integer
    KES cents), `effective_from` and `effective_to`.
  - `current_price()` (`app/scheduling/service.py:224`) picks the row in force
    now.
  - `add_service_price()` (`:301`) closes the previous row
    (`effective_to = now`) and inserts the new one in the same transaction,
    and audits `service.price_change`.
- **Gaps:**
  - No reason is stored or required.
  - The audit entry has only the new amount (no "before").
  - Nothing enforces one current row per service: no partial unique index.
    The dev data is clean (5 services, 5 current rows, no service with two).
  - Old rows are mutable.
- **Drug prices**: none. There is no drug catalog.
- **Invoice lines snapshot their own price.** `InvoiceLine`
  (`app/billing/models.py:138`) stores `description`, `service_code`,
  `quantity`, `unit_price_minor` and `line_total_minor`.
  - Draft lines are priced when added (`app/billing/service.py:404-427`).
  - `_snapshot_line_prices()` (`:582`) re-prices draft service lines once,
    at finalization (BIL-17).
  - A finalized invoice is never re-read from the price list.
  - Guard test `test_finalized_invoice_keeps_its_prices_after_a_price_change`
    passes: after a price change, the invoice total and every line's
    description and unit price are unchanged.
- **Read paths that use a live price.** None derives a historical amount from
  a live price:
  - `serialize_service` (`current_price_minor`) shows the current price.
  - The default consultation line (`_default_line_for_appointment`) is used
    only for new drafts.
  - Line pricing on a draft, and the finalization snapshot.
  - Revenue analytics, the dashboard, the daily cash view and claims all
    read `transactions`, `invoices` or `invoice_allocations` amounts.
  So no historical read path needs fixing. The task's "failing test" turned
  out to be a passing guard, and the failing items are the gaps above.

### 2. Prescriptions

- `Prescription` (`app/clinical_records/models.py:62`): visit, doctor,
  status `ISSUED` or `CANCELLED`, notes, `issued_at`.
- `PrescriptionItem` (`:95`): **free text**: `drug_name` (String 200),
  `dose`, `frequency`, `duration`, `route`, `instructions`, and `quantity`
  (nullable integer).
  - There is no catalog reference, strength, form or price.
  - The name is the item's own copy (guard test
    `test_prescription_items_keep_their_own_copy_of_the_drug`).
- The schema is `PrescriptionItemSchema` (`app/clinical_records/schemas.py:29`).
  The doctor's writer posts free text to `POST /visits/<id>/prescriptions`.
- Dev data: 2 prescriptions with 2 free-text items ("Bruffen", "Butanoxis"),
  both with quantity 2. These are the legacy items. They are left untouched
  and cannot be dispensed until mapped (see "Legacy data report").

### 3. Existing pharmacy or stock code

None: no drug, stock, batch or dispensing models, endpoints, jobs or pages.
"pharmacy stock" was a v1 non-goal in the PRD (now moved into scope). The
patient portal lists prescriptions (`/patients/me/prescriptions`) and the
notification catalog has a "prescription ready" template; nothing else
mentions a pharmacy.

### 4. Roles and auth

- `Role` (`app/common/enums.py:4`): `PATIENT`, `DOCTOR`, `RECEPTIONIST`,
  `CASHIER`, `ADMIN`. **No pharmacist.**
  - `STAFF_ROLES` (`:12`) drives the staff inactivity timeout.
  - `users.role` is a non-native enum (`String(32)`, no CHECK constraint), so
    adding a value needs no migration.
- Server checks: `@auth_required(Role...)` (`app/common/decorators.py`) on
  every route. `create_staff()` (`app/auth/service.py:284`) whitelists staff
  roles.
- Frontend:
  - the `Role` type (`src/types/api.ts:1`);
  - `homeForRole()` and `requireRole()` (`src/lib/roleGuard.ts`);
  - per-area layouts, `beforeLoad: requireRole([...])` plus `RoleGate`
    (for example `src/routes/cashier/route.tsx`);
  - the navigation config (`src/lib/navigation.ts`, `roleNavigation` and
    `roleHome`);
  - the role list for Staff access (`src/routes/admin/staff.tsx:54`).
- To add a pharmacist, all of these change, plus a `/pharmacy` area.

### 5. Settings and secrets

- **Admin Settings** (`src/routes/admin/settings.tsx`) has the tabs Profile &
  security, Staff access, Notifications (channels, rules, templates, delivery
  log) and Appointment rules. There is no separate "Integrations" tab today;
  the SMTP, SMS and WhatsApp channel cards live under Notifications.
- **Channel secrets** (`ChannelConfig.secrets`, `app/notifications/models.py`):
  - stored as JSON in an `EncryptedText` column (Fernet with
    `ENCRYPTION_KEY`, prefix `enc:v1:`);
  - `serialize_channel_config` returns only `configured` and the *names* of
    the configured secrets, never values;
  - secret-looking keys sent in `settings` are moved into `secrets`;
  - changing a secret needs the admin's password;
  - the audit entry uses the serialized form, so no values are logged.
  - Dev data: no channel has secrets stored.
- **Finding: plaintext fallback.** `EncryptedText` (`app/common/crypto.py:29`)
  silently stores the **plaintext** when `ENCRYPTION_KEY` is unset or invalid.
  Only a warning is logged, and only for an invalid key. The dev `.env` sets
  the key, so nothing is stored in plaintext there. But a deployment without
  the key would store channel secrets, national IDs and SHA numbers in
  plaintext. `test_secrets_are_never_stored_in_plaintext_without_a_key`
  (xfail) shows it.
- **Env-only secrets**: `TWILIO_ACCOUNT_SID`, `TWILIO_AUTH_TOKEN`,
  `SMTP_USERNAME`, `SMTP_PASSWORD`, M-Pesa and SHA keys come from
  environment variables (`app/config.py:60-90`). They are never returned by
  any endpoint. `ChannelConfig.last_error` stores `str(exception)[:500]`
  from providers, which could echo a credential in some provider errors.
- **Storage for uploads**: `STORAGE_BACKEND` (`local` or `s3`),
  `STORAGE_LOCAL_DIR`, `STORAGE_BUCKET` and `STORAGE_SIGNED_URL_TTL_SECONDS`
  (`app/config.py:44-50`).
  - The local backend writes under `STORAGE_LOCAL_DIR` and serves
    HMAC-signed, expiring `/api/v1/storage/...` URLs.
  - The S3 backend uses `boto3.client("s3")` with ambient AWS credentials.
    It has no endpoint, so it cannot reach MinIO.
  - The dev `.env` uses `local`.
  - No storage settings exist in the database or UI.

### 6. Concurrency baseline

- **Database**: PostgreSQL 16 in dev, default isolation `read committed`
  (`SHOW transaction_isolation`). No `SQLALCHEMY_ENGINE_OPTIONS` isolation
  override (`app/config.py:31`).
- **Migrations**: Alembic through Flask-Migrate.
  - `0001_initial` builds a fresh database with `create_all`, so later
    migrations are idempotent.
  - The current head is `0009_appointment_no_show`.
- **Row locks**: `lock_row()` (`app/common/locking.py`) runs
  `SELECT id ... FOR UPDATE`.
- **Tests**: SQLite in memory by default. They run on Postgres when
  `MEDIFLOW_TEST_DATABASE_URL` points at a schema (`mediflow_pytest2` is
  used here). Row-locking and concurrency tests are skipped unless that
  variable names Postgres, because SQLite ignores `FOR UPDATE`.

## What changed

### Roles

| Role | Pharmacy module |
| --- | --- |
| Pharmacist (`PHARMACIST`, new) | Manage drugs; receive, adjust and write off stock; change selling prices; **dispense**; reverse dispenses with a reason; alerts; dispensing log; CSV exports. Home `/pharmacy`. |
| Admin | Everything above **except dispensing** (separation of duties, 403); the Drug Prices and Integrations settings; reconciliation; pharmacy settings. Page `/admin/pharmacy` (Inventory, Alerts, Dispensing log, Reconciliation). |
| Doctor | `GET /pharmacy/availability` only: catalog search with In stock, Low or Out of stock, never quantities. Prescribes from the catalog. |
| Reception, cashier, patient | No access; every pharmacy and integration endpoint returns 403. |

Role checks live on every route (`app/pharmacy/routes.py`,
`app/integrations/routes.py`). The frontend mirrors them:
- `requireRole(["PHARMACIST"])` and `RoleGate` on `/pharmacy`;
- the admin layout on `/admin/pharmacy` and `/admin/settings`;
- `homeForRole` sends pharmacists to `/pharmacy`;
- navigation for pharmacists, plus a Pharmacy entry for admins;
- Staff access can create pharmacist accounts (`create_staff` accepts the
  role) and deactivate them (the existing status toggle);
- `STAFF_ROLES` includes the pharmacist, so the staff inactivity timeout
  applies.

### Status mapping

| Spec | Code |
| --- | --- |
| Batch `active`, `quarantined`, `expired`, `depleted` | `ACTIVE`, `QUARANTINED`, `EXPIRED`, `DEPLETED` |
| Movement `receipt`, `dispense`, `dispense_reversal`, `adjustment`, `expiry_writeoff` | `RECEIPT`, `DISPENSE`, `DISPENSE_REVERSAL`, `ADJUSTMENT`, `EXPIRY_WRITEOFF` |
| Dispensing record status | `DISPENSED`, or `REVERSAL` (with `reversal_of`) |
| Stock status shown | `IN_STOCK`, `LOW` (available at or below the reorder level), `OUT_OF_STOCK`, `EXPIRING_SOON` (nearest expiry within the warning window) |
| "Prescription is active" | `Prescription.status == ISSUED` |

### Endpoint-to-page map

| Endpoint | Roles | Page |
| --- | --- | --- |
| `GET/POST /pharmacy/drugs`, `GET/PATCH /pharmacy/drugs/<id>` | pharmacist, admin | Inventory (list, Add drug, View) |
| `GET/POST /pharmacy/drugs/<id>/prices` | pharmacist, admin | Drug detail price history; Settings → Drug prices |
| `GET /pharmacy/prices/export` | pharmacist, admin | Settings → Drug prices → Export CSV |
| `GET /pharmacy/stock` | pharmacist, admin | (stock summary per drug; the inventory list embeds it) |
| `GET/POST /pharmacy/batches`, `POST .../adjust`, `POST .../write-off` | pharmacist, admin | Inventory → Receive; drug detail → Adjust, Write off |
| `GET /pharmacy/queue` | pharmacist, admin | Dispensing Queue |
| `POST /pharmacy/dispense` (`Idempotency-Key`) | pharmacist | Dispensing Queue → Dispense |
| `POST /pharmacy/dispensing/<id>/reverse` | pharmacist, admin | API only so far (see gaps) |
| `GET /pharmacy/dispensing` | pharmacist, admin | records of one item (API) |
| `GET /pharmacy/dispensing-log` (`?format=csv`) | pharmacist, admin | Dispensing Log; admin Pharmacy → Dispensing log |
| `GET /pharmacy/alerts` | pharmacist, admin (reconciliation alerts admin only) | Stock Alerts; admin Pharmacy → Alerts |
| `GET /pharmacy/reconciliation` | admin | admin Pharmacy → Reconciliation |
| `GET /pharmacy/availability` | doctor, pharmacist, admin | Consultation → Prescriptions drug search |
| `GET/PATCH /admin/pharmacy-settings` | admin | API only (defaults 90/30 days, alerts on) |
| `GET/PATCH /admin/integrations/storage`, `POST .../test` | admin | Settings → Integrations → MinIO |
| `POST /admin/services/<id>/prices` (now needs `reason`) | admin | Departments & Services → Update price |

### Prices (PHM-5)

- **Drug prices**: `drug_prices` is effective-dated, with exactly one current
  row per drug (partial unique index). A change locks the drug, closes the
  current row and inserts the new one in one transaction. It needs a reason
  and audits `drug.price_change` with the old and new amounts.
  - A trigger refuses DELETE, TRUNCATE and any UPDATE except closing
    `effective_to` once, with nothing else changing.
- **Service prices** reuse their existing history (`service_prices` already
  had `effective_from` and `effective_to`). They now:
  - require a reason (`ServicePriceSchema`), with the reason and who changed
    it stored;
  - lock the service while changing;
  - audit the old and new amounts;
  - enforce one current row (partial unique index).
  The first price of a new service records "Initial price".
- **Prescriptions** copy the drug's name, strength, form and the price at
  prescribing.
- **Invoices**: while the visit has an open draft, each priced catalog item
  goes onto it as a drug line (`invoice_lines.drug_id` and
  `prescription_item_id`, quantity × price at prescribing). Finalization
  re-prices only service lines (BIL-17), so drug lines never change, and
  finalized invoices are never recalculated. No read path derived historical
  amounts from live prices (Discovery 1), so none needed fixing.

### Stock (PHM-2)

- **Receipts**: the expiry must be after today (hospital day), the quantity
  above zero, and the batch number unique per drug.
- **Adjustments** need a reason (at least 5 characters). A negative one
  cannot exceed the quantity on hand.
- **Write-off** applies only to expired batches.
- Every change goes through `_move()`: a guarded
  `UPDATE stock_batches SET quantity_on_hand = quantity_on_hand + :d WHERE id = :id AND quantity_on_hand + :d >= 0`
  plus one `stock_movements` row and an audit entry, in one transaction.
  `CHECK (quantity_on_hand >= 0)` is the last line of defence.

### Dispensing (PHM-3, PHM-4): the concurrency approach

`POST /pharmacy/dispense` runs one transaction, with up to 3 attempts on
deadlock (`40P01`), serialization failure (`40001`) or lock timeout (`55P03`):

1. `SET LOCAL lock_timeout = '5s'` (Postgres).
2. Insert the idempotency row (`idempotency_keys`, unique on scope and key)
   inside the same transaction.
   - A concurrent request with the same key blocks on the unique index, then
     gets an IntegrityError and returns the stored result.
   - A replay after completion returns the stored result with `replayed:
     true` and HTTP 200.
   - The same key with a different body returns 409.
   - A refused dispense rolls the key back too, so a retry starts fresh.
3. `SELECT ... FOR UPDATE` on the prescription item. Then compute what
   remains (prescribed − dispensed + reversed) and refuse with 409 for:
   - `EXCEEDS_PRESCRIBED`;
   - `PRESCRIPTION_NOT_ACTIVE`;
   - `NOT_IN_CATALOG` (legacy free text);
   - `NO_PRESCRIBED_QUANTITY`;
   - `NO_PRICE`.
4. Select the eligible batches (status `ACTIVE`, expiry after today in the
   hospital time zone, on hand above zero) in order of expiry date, then id,
   with `FOR UPDATE` and **no `SKIP LOCKED`**, which would report false
   shortages. Locking in one global order prevents deadlocks between
   dispenses.
5. Allocate first expiry, first out. If stock is short, roll back the whole
   transaction and return 409 `INSUFFICIENT_STOCK` with `available`. There is
   no partial dispense unless the pharmacist asks for less.
6. For each batch:
   - the guarded deduct;
   - a `DISPENSE` movement;
   - a `dispensing_records` row with the batch number copied, the unit price
     snapshot, `idempotency_key` `<key>:<n>` and `request_key`;
   - one `pharmacy_dispensing_audit_log` row.
   Batches that reach zero become `DEPLETED`. The audit row's `timestamp`
   is `DEFAULT now()` in the database, and `dispensed_by` comes from the
   session, never the body.
7. After the commit, the low-stock check runs.

Why: in READ COMMITTED, `FOR UPDATE` re-reads a locked row after the other
transaction commits. So the second of two dispenses sees the reduced quantity
and either fits in what is left or fails whole. The guarded UPDATE and the
CHECK constraint cover any path that skipped the lock.

### Reversal (PHM-7)

- Pharmacist or admin, with a reason.
- It inserts a `REVERSAL` dispensing record (`reversal_of`, unique, so a
  dispense is reversed once), a `DISPENSE_REVERSAL` movement into the
  original batch, and an audit row with negative `qty` and `reversal_of`. It
  never edits the original rows.
- **Rule**: if the original batch is expired or quarantined (or expires
  today or earlier), the return is recorded and immediately written off
  (`EXPIRY_WRITEOFF`) in the same transaction, so it never re-enters sellable
  stock. A `DEPLETED` batch that receives stock back becomes `ACTIVE` again.

### Alerts and jobs (PHM-6, PHM-8)

- **Low stock**: when available stock (active, not expired) is at or below
  the reorder level, one `pharmacy_alerts` row opens. A partial unique index
  allows one open alert per drug and kind, so it alerts once per crossing.
  Pharmacists and admins are notified (`pharmacy.low_stock`, deduped per
  alert). A restock above the level resolves the alert and its
  notifications. It is checked after every receipt, adjustment, dispense,
  reversal, drug update and expiry run.
- **Expiry** (`app.tasks.pharmacy.expiry_check`, or `flask
  pharmacy-expiry-check`):
  - marks batches whose expiry date is today or earlier as `EXPIRED`
    (excluded from dispensing; stock stays on hand until written off);
  - opens `EXPIRY_CRITICAL` (within `expiry_critical_days`, default 30) and
    `EXPIRY_WARNING` (within `expiry_warning_days`, default 90) alerts once
    per batch;
  - resolves expiry alerts of empty batches;
  - notifies pharmacists and admins.
  It is idempotent and keyed to the hospital day. It runs **hourly**
  (Celery beat), so the day change in Nairobi is picked up within the hour.
- **Reconciliation** (`app.tasks.pharmacy.reconcile`, daily, or `flask
  pharmacy-reconcile`; report `GET /pharmacy/reconciliation`):
  - compares each batch's `quantity_on_hand` with the sum of its movements;
  - opens one alert per mismatched batch and notifies admins;
  - resolves the alert when the batch matches again;
  - **never corrects anything**.
- **Settings** in `system_settings`, admin only, audited:
  `expiry_warning_days` (90), `expiry_critical_days` (30),
  `low_stock_alerts_enabled` (true).

### MinIO and secrets (ADM-7)

- **Storage record**: `storage_configs`, one row, holds the endpoint, bucket,
  region, TLS on or off, enabled flag, and the last test, success and error.
  - `secrets` is a `SecretText` column, Fernet-encrypted with
    `ENCRYPTION_KEY`.
  - `SecretText` **refuses to store without a valid key**, instead of falling
    back to plaintext.
- **Write-only**:
  - the API returns `configured`, `access_key_configured`,
    `secret_key_configured` and a masked hint (`••••` plus the last two
    characters of the access key), never a value;
  - the UI fields start empty and say "set" or "not set".
- **Changes**:
  - changing a key requires the admin's password (403 otherwise);
  - audited as `integration.storage_update` with **field names only**.
- **Test connection** heads the bucket, writes and deletes a small object,
  and records the result. Errors are stored with every secret value replaced
  by `[redacted]`.
- **Status**: `NOT_CONFIGURED`, `UNTESTED`, `TESTED` (works but not enabled),
  `CONNECTED` or `ERROR`.
- **Adapter**: `get_object_storage()` uses these settings when they are
  enabled and complete (boto3 with the endpoint, path-style addressing and
  short presigned URLs). Otherwise it falls back to the environment
  (`STORAGE_BACKEND`, `STORAGE_BUCKET`).
- **Existing files are not migrated.** Today's uploads live under
  `STORAGE_LOCAL_DIR` (local backend in dev). If MinIO is enabled, new
  uploads go there, while existing attachment keys still point at the old
  store, so reading them would fail until they are copied over. Recorded as
  a follow-up.
- **Existing channel secrets** (SMTP, SMS, WhatsApp):
  - already encrypted, write-only, password-gated and audited without
    values; the column is now `SecretText` too, so it can never be written
    in plaintext;
  - provider error text (`last_error` on channels and deliveries) is now
    redacted of channel secrets and the SMTP and Twilio environment
    credentials before it is stored or shown.
  None of these were found stored in plaintext (dev data has no channel
  secrets).

## Migration notes and rollback

- `0010_pharmacy`, reversible and idempotent:
  - creates the pharmacy tables and `storage_configs` from the model
    definitions with their triggers;
  - adds `prescription_items` columns (`drug_id` and the snapshot columns),
    `invoice_lines` columns (`drug_id`, `prescription_item_id`) and
    `service_prices` columns (`reason`, `changed_by_id`);
  - adds the one-current-price index;
  - **refuses to run** (and changes nothing) if a service already has two
    current prices.
- **Rollback**: `flask db downgrade 0009_appointment_no_show` drops the new
  tables and columns. **All stock, price-history and dispensing rows are lost**,
  and catalog references on prescriptions are removed (the copied drug names
  stay).
- Tested:
  - an SQLite round trip, plus the refusal (`test_pharmacy_migration.py`);
  - upgrade, downgrade and re-upgrade on the seeded Postgres E2E schema, with
    all 12 triggers present afterwards.
- **To run locally**: `flask db upgrade` (applies `0010`; the dev database
  is at `0009`), then `flask seed-pharmacy` to add the demo pharmacist
  (`pharmacist@mediflow.test` / `Pharmacist12345!`) and stock. A fresh
  `flask seed` includes it.

## Decisions

| Decision | Choice | Why |
| --- | --- | --- |
| Drug identity | Generic name, strength and form are immutable once a prescription item or batch references the drug (409 `DRUG_IDENTITY_LOCKED`); create a new drug and deactivate the old one | Keeps every prescription, batch and log row meaning the same drug |
| Drugs | Deactivated, never deleted (no delete endpoint; FKs are `RESTRICT`) | History |
| Admin cannot dispense | `POST /pharmacy/dispense` allows the pharmacist only | Separation of duties |
| Price used for a dispense | The item's price at prescribing (falls back to the current price for items without one) | The patient was billed that price |
| Drug billing | A drug line goes onto the visit's open draft when prescribing; none after the visit is completed | Payment-before-dispense is out of scope; the encounter bill shows the drugs |
| Reversal | Into the original batch; written off when that batch is unusable | Never re-sell expired or quarantined stock |
| "Expired" | Expiry date today or earlier; dispensable only when the expiry is after today | Hospital day, server side |
| Alert thresholds | Reorder level per drug; expiry 90 and 30 days, configurable | As specified |
| Password re-entry | Required to set or change storage and channel keys | Limits damage from a hijacked session |
| Reason length | At least 5 characters after trimming (prices, adjustments, write-offs, reversals) | Short but not empty |
| Expiry job cadence | Hourly, idempotent | Catches the hospital day change; Celery runs in UTC |
| Append-only | Triggers (Postgres and SQLite) on `stock_movements`, `dispensing_records`, `pharmacy_dispensing_audit_log`, and `drug_prices` (close-once rule) | The app role owns the tables, so REVOKE would not hold |

## Legacy-data report

- **Prescription items without a catalog drug**: dev database, 2 items on 2
  prescriptions ("Bruffen" ×2, "Butanoxis" ×2), both free text. They were
  left untouched. In the queue they show "Not in catalog: cannot dispense",
  and the API refuses them with `NOT_IN_CATALOG`. Mapping them needs a
  deliberate step (follow-up).
- **Insecurely stored secrets**: none found in data. The insecure
  behaviours, fixed above, were the plaintext fallback of `EncryptedText`
  and unredacted provider errors.

## Known gaps and follow-ups

- Payment before dispensing (out of scope): dispensing does not check that
  the drug line is paid.
- Purchase orders and procurement, an adjustment approval workflow, CSV
  price import, a controlled-substance register, multi-store stock.
- **Reversal UI**: the endpoint, rules and tests exist, but the page has no
  button yet.
- **Pharmacy settings UI**: `/admin/pharmacy-settings` is API-only; the
  defaults apply.
- Mapping legacy free-text prescription items to catalog drugs.
- Copying existing uploads into MinIO.
- Separate non-owner database role (the triggers can still be disabled by
  the owner).
- The MinIO connection test against a real MinIO
  (`test_storage_connection_against_minio`) is written but **was not run**.
  The container registries (Docker Hub, quay.io) refused pulls, and
  downloading the MinIO binary was blocked here. Run it with
  `MEDIFLOW_TEST_MINIO_URL=http://localhost:9000` against
  `docker run -p 9000:9000 minio/minio server /data`.
- Service price rows are not append-only at the database level (only drug
  prices are), as the spec lists.

## Other bugs noticed (not fixed)

- `flask seed` returns early when the admin exists, so existing databases
  never get new demo users. `flask seed-pharmacy` covers the pharmacist.

## Verification

| Check | Result |
| --- | --- |
| Discovery tests | The 7 strict-xfail tests now pass; the guards still pass. |
| `test_pharmacy.py` on SQLite | 19 pass (5 skipped: 4 Postgres-only, 1 MinIO). |
| `test_pharmacy.py` and discovery tests on **Postgres** | All pass, including TRUNCATE refusal and the concurrency tests:<br>• 12 parallel dispenses on 10 units: exactly 10 succeed, 2 get `INSUFFICIENT_STOCK`, stock ends at 0;<br>• 4 parallel dispenses of 2 on a 5-unit prescription: 2 succeed, 2 get `EXCEEDS_PRESCRIBED`;<br>• 5 parallel replays of one key: one dispense;<br>• dispenses and adjustments taking batch locks in opposite orders: no deadlock. |
| Price immutability | An invoice with service and drug lines, then both prices changed: lines and total unchanged, the prescription keeps its price, new prescriptions use the new price, history complete with the old row closed (test and E2E). |
| Migrations | `test_pharmacy_migration.py` (round trip and refusal); Postgres upgrade, downgrade and upgrade on seeded data. |
| Seed | `test_seed_covers_every_pharmacy_state`: out, low, expiring and expired batches, a price change, catalog prescriptions, dispenses, and a clean reconciliation. |
| Related suites | Encounter billing, invoice lifecycle, doctor visits, billing amounts, admin integration, auth, notifications, scheduling, phase-2 patient (one test updated to prescribe from the catalog), demo seed: pass. |
| Full backend suite | **Not run end to end.** It takes over an hour on this machine; the suites near every change were run instead. |
| Frontend | Type-check, lint (the 9 old warnings), vitest (50) and build pass. |
| E2E (Postgres backend) | `pharmacy.spec.ts`: 2 pass. `doctor-consultation.spec.ts`: 2 pass (now prescribes from the catalog). The full Playwright suite was not re-run. |
| MinIO connection test | **Not run** (no MinIO available here; see gaps). |
