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
