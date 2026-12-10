# Laboratory phase 4: reports, doctor sharing, patient results and amendments

Branch: `feature/lab-phase-4-reports-sharing-amendments`, from
`fix/doctor-dashboard-lab`.

Why not `origin/main`: the doctor-dashboard lab commits (released-results widget,
the doctor lab-order panel and the separate lab-invoice display) exist only on
the current lab tip. `origin/main` contains phases 1–3 and the UAT fixes, but not
that follow-up. Branching from `origin/main` would remove the UI phase 4 extends.

Out of scope: QC log, turnaround analytics and analyzer interfaces (phase 5 and
later).

## Schema (migrations `0017` and `0018`)

`0017_lab_reports_sharing_amendments` adds:

- `lab_reports`: one immutable PDF per release state of an order. Fields include
  the order, patient, doctor, version, unique reference, verification code,
  original/amended kind, superseded report, private storage key, SHA-256, size,
  page count, sensitive flag, release/generation time and generator.
- `lab_report_shares`: the doctor's explicit patient share. It stores the order,
  report version, patient, doctor, sharer, time, comment, on-behalf reason,
  sensitive-test confirmations, critical-result confirmation, amendment
  auto-share marker and revocation (who, when, reason).
- `lab_result_amendments`: item, reason code/text, from/to result version,
  status, starter, submitter, verifier and cancellation.
- `lab_results.version_number` and `amendment_id`; the unique key becomes
  `(item_id, parameter_code, version_number)`. Every earlier released version is
  kept.
- `amendment_id` on critical communications and alerts, so an amended critical
  value needs its own communication record and raises its own alert.

`0018_lab_report_notifications` backfills any notification rules/templates added
after migration `0008`, including `lab.report_shared` and
`lab.report_amended`. Existing rows are never rewritten; downgrade is a no-op for
that data.

The migrations are idempotent and reversible; `test_lab_reports_migration.py`
does the 0016 → 0018 → 0016 → 0018 round trip. `lab_reports` is append-only
(ORM and database triggers) and a storage key is never reused.

## Official A4 report (LAB-15)

Generated synchronously when a result set is released, one report per order.
Each later release of another item in the same order appends a new report
version; the latest version is current and earlier versions remain stored.

The payload builder in `app/lab/reports.py` reads **only the release snapshots**
for result values, units, ranges, critical limits, flags, interpretation,
pregnancy status, sign-off and catalog/formula versions. It never reads the live
catalog. A test edits the live parameter unit/range after release and confirms a
regenerated payload still shows the released values.

Reportlab renders the A4 document. PIL normalizes the optional hospital logo to
a private JPEG. The PDF contains:

- hospital letterhead from Admin Settings → Hospital profile; blank fields are
  omitted and no hospital-specific name is hardcoded;
- patient name, ID, age, sex, date of birth, visit and ordering doctor;
- specimen accession, type, collection/receipt times and collector;
- results grouped by department/test, with result, unit, patient-specific range,
  critical limits and textual `H`, `L`, `CRITICAL LOW`/`CRITICAL HIGH` flags;
- interpretation, technician/item comments and sign-off with times;
- self-verified marker, catalog/formula versions, report reference, generation
  time, verification code and `Page X of Y`;
- repeated table headers across pages and a footer that says the report is valid
  only if released.

The stored PDF is immutable. Downloads stream through authenticated endpoints
with `Cache-Control: no-store`; there is no public storage URL. A public-safe
verification endpoint returns only `valid`, the report reference and release
time when a printed verification code is checked.

Existing phase 3 released items have no report row. Downloading their report
lazily generates one; this is audited.

## Doctor review and sharing (LAB-15/LAB-17)

`Review & share` on a released order opens the released results and the PDF.
The doctor can add a plain-text comment (1,000 characters) and explicitly share.
Until the share succeeds the patient sees nothing.

- Doctors can share only their own orders.
- An admin may share a non-sensitive report on the doctor's behalf with a
  mandatory reason. Sensitive reports are doctor-only because the admin sees
  only “Restricted test”.
- A sensitive report requires an exact confirmation list of every restricted
  item, with a second confirmation step.
- A critical report requires a confirmation that the doctor contacted the
  patient first. The existing acknowledgment flow is unchanged.
- Unshare requires a mandatory reason and revokes all active shares for the
  order. The action is audited.
- A report-ready notification is queued through the central notification
  service after sharing. Its body contains no test name and no value. It uses
  the admin's in-app/WhatsApp/email channel settings, patient consent and quiet
  hours.
- A resend action sends the same generic notice, is audited and is rate-limited
  to once a minute.

## Patient lab results (LAB-17)

`/patient/results` now has a **Shared lab reports** section from
`GET /patients/me/lab-reports` (patient ownership enforced). It shows date,
tests, doctor, doctor comment, report reference and a PDF download. External
uploads remain in a separate **External reports and scans** section; existing
uploads are not deleted.

A second patient cannot see another patient's report: tested at the API. An
unshared report is not listed and its PDF is refused. Once an amendment is
shared, the patient sees the newest version marked AMENDED and Current, and the
earlier version marked Superseded; the earlier PDF remains downloadable.

## Amendments (LAB-16)

Only a senior lab technologist can start an amendment. A mandatory reason code
(`transcription_error`, `wrong_patient_value`, `analyzer_rerun`, `other`) and
text are required. Starting an amendment clones the current released values into
a new result version while the item remains released; the old snapshots are
never changed.

The amendment is entered in the same worksheet component (amendment mode),
submitted for verification, and must be verified by a **different** senior lab
technologist from the one who entered/submitted it. The self-verification
setting does not relax this rule. If the amendment is still critical, a new
communication record scoped to the amendment is required and a new alert is
raised.

Verification creates new snapshots, moves the item to `AMENDED`, appends a new
report version marked AMENDED that references the original, notifies the
ordering doctor, and extends an existing patient share to the amended report
(earlier versions stay readable as superseded).

`GET /lab/items/<id>/result-versions` and the Completed tab's History dialog show
every earlier version with the amendment reason, sign-off and values.

## Completed and Reports (LAB-18)

The formerly disabled PDF/Print actions now work:

- PDF downloads the latest report, generating a legacy report if needed.
- Print fetches the same PDF and opens the print view.
- Amend is shown to senior technologists.
- History shows all result versions.
- Admin sees a Share action for non-sensitive reports, with a reason; restricted
  reports show no PDF/Print/share action for the admin.

## API and authorization

| Endpoint | Roles | Notes |
|---|---|---|
| `GET /lab/orders/<id>/reports` | doctor own, lab roles, admin | metadata only |
| `GET /lab/orders/<id>/report` | doctor own, lab roles, admin | latest metadata |
| `GET /lab/orders/<id>/report/pdf` | doctor own, lab roles, admin non-sensitive | streams and audits |
| `GET /lab/reports/<id>/pdf` | doctor own, lab roles, admin non-sensitive | streams and audits |
| `GET /lab/reports/verify/<code>` | public | valid/invalid, reference, release time only |
| `POST /lab/orders/<id>/share` | doctor own, admin non-sensitive | comment, sensitive/critical confirmations, admin reason |
| `POST /lab/orders/<id>/unshare` | doctor own, admin | mandatory reason, audited |
| `POST /lab/orders/<id>/report/resend` | doctor own, admin | generic notice, rate-limited |
| `GET /patients/me/lab-reports` | patient | shared reports only; audited |
| `GET /patients/me/lab-reports/<id>/pdf` | patient | active share for that report; audited |
| `GET /lab/items/<id>/amendments` | lab/report roles | history |
| `POST /lab/items/<id>/amendments` | senior technologist | reason code + text |
| `GET/PUT /lab/amendments/<id>/worksheet|results` | lab entry roles | amendment mode |
| `POST /lab/amendments/<id>/submit` | lab entry roles | |
| `POST /lab/amendments/<id>/verify` | senior, different user | always separated |
| `POST /lab/amendments/<id>/communications` | lab roles | amendment-scoped critical record |
| `GET /lab/items/<id>/result-versions` | released-result readers | every version |
| `GET/PATCH /admin/hospital-profile`, `POST /admin/hospital-profile/logo` | admin | letterhead settings; audited |

Report download and patient list reads are audited. Sensitive-test names never
appear in notifications or external messages.

## Notifications

| Event | Recipient | Channels |
|---|---|---|
| `lab.report_shared` | patient | in-app, WhatsApp, email (admin-configured; consent and quiet hours) |
| `lab.report_amended` | ordering doctor | in-app |

Both templates contain only the patient/order/report notice and never test names
or values. The amended report extends an active share automatically; no
notification is sent when nothing is shared.

## Frontend

- Admin Settings → **Hospital profile**: name, address, phone, email and
  JPEG/PNG logo upload, with safe blank defaults.
- Doctor consultation → **Review & share** dialog: released results, PDF,
  comment, sensitive and critical confirmations, share/unshare/resend.
- Lab Completed and Reports: real PDF/Print/Amend/History actions, report
  reference/version/share status and restricted-report handling.
- Lab amendment route `/lab/amendments/$amendmentId`, reusing the result
  workspace in amendment mode.
- Patient `/patient/results`: shared reports with Current/Amended/Superseded
  labels and downloads, plus separate external reports.
- Notification links route lab reports to `/patient/results` for patients and
  `/doctor` for doctors.

## Tests and verification

Backend:

- `backend/tests/test_lab_reports.py`:
  - release generates a stored report; SHA/size/page count match; bytes unchanged;
  - report content survives live catalog edits (snapshot-only);
  - report append-only update refusal;
  - verification endpoint has no patient data;
  - doctor share/patient download/second-patient isolation/unshare;
  - generic patient notification has no test name or value;
  - sensitive confirmation and admin-sensitive share/PDF refusal;
  - critical sharing confirmation;
  - admin share on behalf with reason;
  - staggered release creates report version 2;
  - amendment senior-only, reason validation, different verifier, version history,
    amended report supersedes original and appears to the patient with the old
    version superseded, doctor notification generic;
  - hospital profile/logo and letterhead payload;
  - PDF layout for 1 and 80 results.
- `backend/tests/test_lab_reports_migration.py`: 0016 ↔ 0018 round trip.
- Existing `test_lab_results.py`, `test_lab_orders.py`,
  `test_doctor_lab_dashboard.py` remain green.

Frontend:

- `frontend/e2e/lab-phase-4.spec.ts`: release → Completed PDF/Print actions →
  doctor review/share → patient sees the shared report → senior starts/enters an
  amendment → second senior verifies → patient sees AMENDED Current and
  Superseded versions.
- Existing lab catalog/orders/results and patient-journey E2E are rerun.

Commands:

```bash
cd backend && .venv/bin/ruff check app tests
cd backend && .venv/bin/pytest -q
cd frontend && npm run lint
cd frontend && npx tsc --noEmit
cd frontend && npm run test
cd frontend && npm run build
cd frontend && npm run test:e2e
```

## Dependencies and decisions

- Reportlab and Pillow are now explicit backend dependencies for the official
  report layout and logo normalization. The older minimal PDF helper remains for
  invoices/receipts/referral letters.
- A report is generated before the release transaction commits: a PDF/storage
  failure rolls the release back instead of leaving a released result without a
  report. If the database commit fails after storage, the object is orphaned but
  unreferenced; keys are never overwritten.
- An admin cannot share or download a sensitive report, preserving LAB-17 and the
  existing restricted-test rule.
- Sensitive sharing is doctor-only and requires the exact restricted item IDs.
- A patient's access to a report version is checked against a share for that
  specific report, not merely the order, so an unshared later report never leaks.
- Amendment verification always requires a different senior technologist, even
  when the self-verification lab setting is off.
- Existing phase 3 reports are generated lazily on first download; no mock or
  seeded report rows are added.
