# Laboratory phase 1: roles, catalog engine and seeded test library

Branch: `feat/lab-foundation-catalog`, from `feat/pharmacy-inventory-and-pricing`.

Why not `main`: this phase reuses code that exists only on unmerged branches:
- the pharmacist role pattern (role enum, routing, navigation, Staff access);
- the append-only trigger helper (`app/common/append_only.py`);
- the `system_settings` store and the notification service;
- the audit log immutability (AUD-4).

The branches stack as follows: `feat/notifications-and-channel-settings`, then
`fix/todays-schedule-and-no-show`, then `feat/pharmacy-inventory-and-pricing`,
then this branch.

## PRD

- The committed PRD copy (`backend/docs/PRD.md`) has **no Section 7.11
  Laboratory** and the old BIL-17. In the working tree, a new
  `backend/docs/MediFlow-PRD.md` replaces it. That file has Section 7.11
  Laboratory (LAB-1 to LAB-20) and the revised BIL-17 (a lab order invoice is
  finalized when the doctor signs the order).
- That change is the user's own work in progress. It is **not committed on
  this branch**: `PRD.md` deleted and `MediFlow-PRD.md` untracked. This work
  follows the requirements in `MediFlow-PRD.md`.
- `MediFlow-PRD.md` numbers Laboratory as 7.11, which the committed copy
  used for Pharmacy (PHM-1 to PHM-8). It has no PHM, ADM-6 or ADM-7
  requirements, and its Section 5 matrix has no pharmacist. Recorded for the
  user to reconcile. Nothing here depends on it.
- Section 13 of the PRD names Next.js. The frontend is actually **TanStack
  Start/Router** (file routes under `frontend/src/routes`, React Query). This
  work follows the actual code.

## Discovery

Evidence was gathered on 2026-12-02 against `2fbdb1f`.

- **Roles**:
  - `Role` enum (`backend/app/common/enums.py`): `PATIENT`, `DOCTOR`,
    `RECEPTIONIST`, `CASHIER`, `ADMIN`, `PHARMACIST`.
  - `users.role` is a non-native enum (`String(32)`, no CHECK), so new values
    need no migration.
  - `STAFF_ROLES` drives the staff inactivity timeout.
  - The server enforces roles on every route with `@auth_required(Role...)`
    (`app/common/decorators.py`).
  - The pharmacist was added with the same pieces this phase needs: the
    enum value, `STAFF_ROLES`, the `create_staff` whitelist
    (`app/auth/service.py`), a seeded user, and the frontend pieces listed
    next.
- **Frontend role wiring**:
  - the `Role` type (`frontend/src/types/api.ts`);
  - `homeForRole()` and `requireRole()` (`frontend/src/lib/roleGuard.ts`);
  - per-area layouts with `beforeLoad: requireRole([...])` and `RoleGate`
    (`frontend/src/routes/pharmacy/route.tsx`);
  - `roleNavigation` and `roleHome` (`frontend/src/lib/navigation.ts`);
  - notification deep links (`NotificationsInbox.targetFor`).
- **Staff access**: Admin → Doctors & Staff (`frontend/src/routes/admin/staff.tsx`).
  The roles a new account may take come from a list there (line 54), and the
  server creates the account in `create_staff()`. Activation and
  deactivation use the existing user status toggle (Settings → Staff access,
  `PATCH /admin/users/<id>`).
- **Settings**:
  - Admin Settings (`frontend/src/routes/admin/settings.tsx`) has the tabs
    Profile & security, Staff access, Notifications, Appointment rules, Drug
    prices and Integrations.
  - Key/value settings live in `system_settings`, read through a module
    with defaults in code (`app/scheduling/settings.py`,
    `app/pharmacy/service.py:get_settings`), and every change is audited with
    before and after values.
- **Audit**:
  - `record_audit(action, entity_type, entity_id, actor, before, after)`
    (`app/common/audit.py`) is shown on the admin Audit Log page.
  - `audit_logs` is append-only: ORM listeners plus database triggers that
    refuse UPDATE, DELETE and TRUNCATE (AUD-4, migration `0009`).
  - `make_append_only(table)` adds the same triggers to any table.
- **Seeding and migrations**:
  - Alembic through Flask-Migrate. `0001_initial` runs `create_all`, so later
    migrations are idempotent. The current head is `0010_pharmacy`.
  - Seeds are Flask CLI commands: `flask seed` (full demo, skips when the
    admin exists) and per-module idempotent seeds (`flask seed-pharmacy`,
    `app/pharmacy/seed.py`).
- **Tests**:
  - pytest on SQLite in memory by default; on Postgres when
    `MEDIFLOW_TEST_DATABASE_URL` points at a schema (`mediflow_pytest2`
    here).
  - Concurrency and trigger tests are skipped unless that variable names
    Postgres.
  - Playwright E2E runs against a backend on 5001 and a frontend on
    8081/8082, with a Postgres schema `mediflow_e2e`.
- **Existing lab, catalog or LOINC code**:
  - Only a lab "service" in the price list: the demo seed has a "Complete
    blood count" service that doctors can add to a bill.
  - Notification templates for "New lab result or scan" (attachment
    uploads).
  - No lab tests, parameters, ranges, LOINC tables, lab roles or `/lab` pages.
- **Components**:
  - `frontend/src/components/kit.tsx`: `Panel`, `PageHeader`, `Badge` (tones
    success, warning, danger, info, muted; a `statusTone` map lowercases the
    label), `Field`, `Modal`, `FilterSelect`, `DetailRow`, `EmptyState`, and
    the table class names.
  - `DataState.tsx`: `LoadingRows`, `ErrorBlock`, `EmptyBlock`.
  - `ui/button.tsx` and `ListPagination`.
  - Tabs on pages are styled links or buttons with the same pill classes.
