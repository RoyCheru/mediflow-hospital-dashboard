# Lab catalog bulk import, export, review approval and price linking

Branch: `feature/lab-catalog-bulk`, stacked on `feature/patient-health-trends`
(which contains phases 1–5). No mock catalog data is shipped.

## Schema (migration `0021_lab_catalog_bulk`)

Adds the columns required by the import/export template without changing the
existing versioned snapshot model:

- `lab_tests.display_order` (integer, default 0).
- `lab_panels.display_order` (integer, default 0).
- `lab_panels.specimen_type_id` (nullable FK to `lab_specimen_types`, RESTRICT).
- `lab_panels.differential` (JSON, nullable optional differential rule).
- `lab_parameters.better_direction` (`none`/`lower`/`higher`/`band`, default
  `none`).

Existing approved snapshots remain immutable. The catalog working copy and
`LabCatalogVersion` snapshot serializers include these fields.

## Import workflow (lab manager)

1. `GET /api/v1/lab/catalog/template` downloads a multi-sheet `.xlsx` workbook:
   `Instructions`, `Tests`, `Parameters`, `Ranges`, `Interpretations`, `Panels`.
   Headers are present with no example/mock data rows. `.csv` template download
   is also available with `?format=csv`.
2. `POST /api/v1/lab/catalog/import/preview` accepts multipart `file`/`files`
   (`.xlsx` or `.csv`) and returns a dry-run report: counts (`new`, `changed`,
   `unchanged`, `errors`, `warnings`), per-sheet counts, changes, and errors with
   `sheet`, `row`, `column` and a plain message. Nothing is written.
3. `POST /api/v1/lab/catalog/import/confirm` revalidates and applies the plan
   atomically. If there are errors, confirm returns 409 with the error list unless
   `valid_only=true`/form `valid_only` is set, in which case valid rows are
   applied and erroneous rows are skipped.

Formats:

- `.xlsx`: one workbook with the named sheets above. Cells are read as plain
  text; formula cells are returned as `=<formula source>` and never evaluated;
  macros are ignored.
- `.csv`: either a set of CSV files named by sheet (`Tests.csv`,
  `Parameters.csv`, …) or one CSV with a leading `sheet` column written by the
  CSV export/template format (`sheet,<name>,__header__,<columns...>` for the
  header row and `sheet,<name>,<cells...>` for data rows).

Limits: files up to 5 MB, 6,000 rows per sheet and 20,000 total rows. Extension
and content type are checked; zip/OOXML and UTF-8 CSV parsing errors return a
plain 4xx message.

### Columns

- **Tests**: `code`, `name`, `department`, `specimen_type`,
  `tat_routine_minutes`, `tat_stat_minutes`, `loinc_code`, `sensitive`,
  `display_order`, `active`. Department/specimen accept code or name.
- **Parameters**: `test_code`, `parameter_code`, `name`, `unit`, `result_type`,
  `decimals`, `coded_values`, `delta_mode`, `delta_value`,
  `delta_window_hours`, `plausibility_low`, `plausibility_high`,
  `better_direction`, `display_order`. Coded values accept
  `Negative:normal;Positive:abnormal` or JSON list/object.
- **Ranges**: `test_code`, `parameter_code`, `sex`, `age_from`, `age_to`,
  `age_unit`, `condition`, `low`, `high`, `critical_low`, `critical_high`,
  `source_note`.
- **Interpretations**: `test_code`, `parameter_code`, `condition`, `text`,
  `severity`.
- **Panels**: `panel_code`, `name`, `department`, `specimen_type`,
  `member_test_code` (one row per member), `differential` (optional JSON rule or
  `codes=a|b;total=100;tolerance=2`).

### Reused server validation

The import planner validates against the same rules as the editor:

- managed unit list (exact code; unknown/free-text units refused);
- limit order across parameter plausibility and range critical/reference limits
  (`plausibility_low < critical_low < low < high < critical_high <
  plausibility_high`);
- range overlap (including `any` overlapping male/female) as errors and gaps as
  warnings;
- complete delta fields (mode + value above 0 + window hours);
- coded value set shape and result type;
- condition expression syntax through the restricted expression engine;
- unknown department/specimen type;
- duplicate test/panel/parameter codes and duplicate range keys;
- LOINC format (`digits-digits`);
- panel members must exist and differential codes must be parameters of members;
- parameter codes must be formula variable identifiers and cannot use reserved
  context names.

Formulas cannot be imported: an unexpected `formula`/`expression` column in
`Parameters` is reported as a header error, and calculated parameters are
created as draft placeholders marked `needs_formula` (the API reports
`needs_formula: true`; the editor shows a “Needs formula” badge). Approval stays
blocked until a valid formula and test cases are configured in the editor.

### Draft, version and idempotency rules

- Every imported test/panel lands with `workflow_status = draft` (or stays a
  draft); new items have no approved version and are not orderable.
- Existing approved tests/panels are never overwritten in place: a changed row
  writes the working copy as a draft while `current_version_number` and the
  immutable `LabCatalogVersion` snapshot remain unchanged. The next approval
  creates the next version.
- Unchanged rows are ignored (no mutation and no per-item audit). Importing the
  same file twice produces no duplicates and reports only unchanged rows.
- Existing fields not present in the template (description, patient
  preparation, alternate units, UCUM, visibility, short code, history) are
  preserved on update.
- Panel membership declared in a panel sheet is applied to the working copy;
  omitted active members are deactivated. Parameters/ranges/rules omitted from a
  sheet are preserved (import is additive/update for those sections).
- Existing approved tests/panels changed by import get a fresh draft working
  copy referencing the same immutable approved version.

### Spreadsheet injection protection

- Export writes every text cell through a neutralizer: values beginning with
  `=`, `+`, `-` or `@` are prefixed with an apostrophe. Numbers are written as
  numeric cells.
- Import reverses the leading apostrophe only when followed by one of those
  formula-trigger characters, so the stored value is the literal text (e.g.
  `=cmd`) and never a live formula. Formula cells in an `.xlsx` are read as text
  `=<source>`; cached values are ignored and nothing is evaluated.
- The same protection applies to the CSV export.

## Export (lab manager and admin)

`GET /api/v1/lab/catalog/export?scope=approved|drafts&format=xlsx|csv`

- `scope=approved` exports latest approved snapshots for tests/panels with a
  current version.
- `scope=drafts` (alias `all`) exports current working copies for all items.
- Format is the same template sheets (with `Instructions`), so the export can be
  edited and re-imported. The test suite proves an approved export → clear
  catalog → import → drafts export round trip is identical.
- Export is audit-logged (`lab.catalog.export`) with scope, format and SHA-256.

## Bulk review and approval (lab manager)

- `GET /api/v1/lab/catalog` now returns each item's `validation`
  (`errors`/`warnings`) and supports `status=validation_errors`,
  `status=validation_warnings` and `status=needs_attention` in addition to the
  existing draft/needs_price/department/range-required filters. `needs_attention`
  lists non-approved items with validation errors or warnings plus approved tests
  that have no price.
- `POST /api/v1/lab/catalog/bulk-approve` accepts
  `{"items": [{"kind": "test"|"panel", "id": "..."}]}`. It runs
  `validation_report` per item, skips invalid/inactive/already-approved items
  with reasons, and approves the remainder individually through the existing
  approve path (so each approval is audited separately with its own action).
- The catalog screen has multi-select checkboxes, an “Approve selected” action
  that lists skipped items/reasons, and the new validation/needs-attention
  filters. Status cells show error/warning counts.

## Bulk price linking (admin only)

- `GET /api/v1/lab/catalog/prices/template` (xlsx/csv) with an `Instructions`
  sheet and `Prices` sheet headers: `code`, `billing_service_name`,
  `department`, `price`.
- `POST /api/v1/lab/catalog/prices/import/preview` and `.../confirm` use the
  same preview/counts/errors/valid-only confirm flow as catalog import.
- Each row resolves an existing test or panel by `code`, resolves department by
  code or name (blank defaults to `Laboratory`), and matches an existing service
  in that department by name or code. If none exists, a new service is created
  with a unique derived code (`LAB-<CODE>`, suffixed if needed).
- Prices are stored in `service_prices` as `amount_minor` (KES decimal rounded
  to cents), effective from `utcnow()`. A price change closes the previous
  current price (`effective_to`) and inserts a new effective-dated price; the
  finalized invoice lines are never modified. Importing the same file again is
  unchanged/idempotent.
- Price import is audit-logged (`lab.catalog.price_import`: file name, SHA-256,
  counts, created services/prices and links), with `service.create`,
  `service.price_change` and billing-link audits for applied rows.
- Existing `PUT /lab/<kind>s/<id>/billing` now also accepts `service_code`
  (optionally with `department_id`) so the admin can link a test/panel to an
  existing service by code; `BillingLinkCard` exposes that input.

## Authorization

- Catalog template/preview/confirm/bulk-approve: lab manager only.
- Catalog export: lab manager and admin.
- Price template/preview/confirm: admin only.
- Catalog reads keep the existing viewer roles; edit stays lab manager;
  existing billing-link permission stays admin.
- Unauthenticated requests receive 401; disallowed roles receive 403 on the
  server.

## UI

- Catalog page: template download, import dialog (file picker → dry-run preview
  with counts/errors/warnings → optional “import valid rows only” → confirm),
  export Approved/Drafts, new filters, validation badges, multi-select + Approve
  selected with skipped reasons.
- Admin on catalog page: price template download and Bulk prices import dialog.
- Test editor shows `Needs formula` and Better direction (optional).
- Billing link card supports linking by existing service code.

## Deviations / limitations

- No import of formulas (out of scope by requirement); calculated parameters are
  placeholders that need formula setup before approval.
- LOINC table download, analyzer mappings and historical result import remain
  out of scope.
- The template does not include every catalog attribute (description, short
  code, patient prep, alternate specimens/units, visibility, alternate units,
  parameter LOINC mapping, panel sensitive flag). Existing values are preserved
  on update; new rows use safe defaults.
- Importing a parameter/range/rule section does not deactivate omitted entries;
  panel membership does replace the panel's active member list.
- Price effective date is import time (the specified price sheet has no
  effective-date column); all imports are audited.
- Values-only placeholder validation warnings are returned in preview but do not
  block import; approval validation still blocks missing formulas.

## Tests

`backend/tests/test_lab_catalog_bulk.py` (12 tests):

1. Template download (instructions/headers) and clean multi-sheet import preview
   → confirm; all rows land as drafts; audit has file hash/counts/created drafts;
   calculated placeholder marked `needs_formula`.
2. Every validation error type reports sheet, row, column and message (unit,
   limit order, overlap, delta, condition syntax, unknown department/specimen,
   duplicate codes, LOINC format, panel member, formula column); gaps are
   warnings; valid rows import with `valid_only`.
3. Import twice is idempotent; changing an approved test only creates a draft
   working copy (approved snapshot unchanged).
4. Approved export → clear catalog → import → export round trip is identical
   (including panel differential).
5. Spreadsheet injection: dangerous cells treated as text on import and
   neutralized on xlsx/CSV export.
6. Formula cells are read as text and not evaluated.
7. CSV import works as one sheet-column CSV and as a set of per-sheet CSV files.
8. Bulk approval skips invalid items with reasons, approves valid ones with
   individual audits, and the needs-attention/validation-errors filters work.
9. Bulk price import creates effective-dated prices/services, links tests,
   preserves an existing finalized invoice, is idempotent, and reports errors
   with sheet/row/column; linking by service code is covered.
10. Authorization matrix for every new endpoint (roles and unauthenticated).
11. 500-test workbook imports under the performance guard.
12. Migration 0021 round trip checks new columns (upgrade/downgrade/upgrade).

- `frontend/src/lib/labAccess.test.ts` covers the new role helpers.
- Frontend `tsc`, ESLint, production build and Vitest run as part of the final
  verification.

## Final verification

- Dev PostgreSQL upgraded to `0021_lab_catalog_bulk (head)`.
- Backend: `ruff check`, bulk/catalog/migration/order suites passed.
- Frontend: `tsc --noEmit`, ESLint, production build and Vitest (69 tests) passed.
- No mock catalog data was added; imports from the template only create drafts.
- Authorization is enforced server-side on every new endpoint and unauthenticated
  requests get 401.
- Deviations: formulas are intentionally not imported (calculated placeholders
  require the editor); template omits secondary attributes listed above; price
  effective date is import time; omitted parameter/range/rule sections are
  preserved on update.
