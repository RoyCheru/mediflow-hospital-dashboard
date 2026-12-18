"""LAB-1: who may do what in the lab catalog (phase 1).

One mapping, so a policy change (for example letting admins edit catalog
content) is a one-line edit here. Routes use these sets with
``@auth_required(*...)``; the frontend mirrors them in ``src/lib/labAccess.ts``.
"""

from app.common.enums import Role

# Edit tests, panels, parameters, ranges, rules, formulas; LOINC mapping.
CATALOG_EDIT = (Role.LAB_MANAGER,)
# Approve or discard drafts (creates the immutable approved version).
CATALOG_APPROVE = (Role.LAB_MANAGER,)
# Read the full catalog, including ranges, formulas and versions. Admin is
# deliberately read-only for catalog content.
CATALOG_VIEW = (
    Role.LAB_MANAGER,
    Role.ADMIN,
    Role.SENIOR_LAB_TECHNOLOGIST,
    Role.LAB_TECHNICIAN,
)
# Export the catalog template/workbook (lab manager and admin only).
CATALOG_EXPORT = (Role.LAB_MANAGER, Role.ADMIN)
# Bulk price linking is billing metadata, administered by the admin only.
PRICE_IMPORT = (Role.ADMIN,)
# Lab settings: the lab manager edits, the admin views.
SETTINGS_EDIT = (Role.LAB_MANAGER,)
# PATCH /lab/settings: the lab manager, and the admin for the self-verification
# setting only (LAB-1; the service refuses any other key from an admin).
SETTINGS_PATCH = (Role.LAB_MANAGER, Role.ADMIN)
SETTINGS_VIEW = (Role.LAB_MANAGER, Role.ADMIN)
# Add a unit to the managed unit list (reference data, not catalog content).
UNIT_MANAGE = (Role.LAB_MANAGER, Role.ADMIN)
# Import the LOINC table (CLI) and view its status.
LOINC_VIEW = CATALOG_VIEW
# Read-only catalog search for ordering: no ranges, formulas or rules.
DOCTOR_SEARCH = (Role.DOCTOR, *CATALOG_VIEW)

# --- Phase 2: orders and specimens (LAB-6 to LAB-9, LAB-18) ------------------------
# Create, edit and sign orders: doctors, for their own visits only (checked in the
# service).
ORDER_CREATE = (Role.DOCTOR,)
# Cancel an order or item before collection. Doctors: own orders only.
ORDER_CANCEL = (Role.DOCTOR, Role.SENIOR_LAB_TECHNOLOGIST, Role.LAB_MANAGER, Role.ADMIN)
# View orders. Doctors: own orders only. Cashier and reception see lab order
# invoices through billing, not these endpoints.
ORDER_VIEW = (Role.DOCTOR, *CATALOG_VIEW)
# STAT or emergency override of clearance (justification required). Doctors:
# own orders only.
ORDER_OVERRIDE = (
    Role.DOCTOR,
    Role.LAB_TECHNICIAN,
    Role.SENIOR_LAB_TECHNOLOGIST,
    Role.ADMIN,
)
# Collect, receive, process and reject specimens.
SPECIMEN_HANDLE = (Role.LAB_TECHNICIAN, Role.SENIOR_LAB_TECHNOLOGIST)
# The laboratory portal worklist.
WORKLIST_VIEW = CATALOG_VIEW
# Who sees the names of sensitive tests: lab roles (and the ordering doctor).
SENSITIVE_VIEW = (Role.LAB_TECHNICIAN, Role.SENIOR_LAB_TECHNOLOGIST, Role.LAB_MANAGER)
# Link a lab test to a priced service (billing metadata, not catalog content).
BILLING_LINK = (Role.ADMIN,)

# --- Phase 3: results, verification, release (LAB-10 to LAB-14) ---------------------
# Enter or edit draft results, attachments, submit for verification.
RESULT_ENTER = (Role.LAB_TECHNICIAN, Role.SENIOR_LAB_TECHNOLOGIST)
# Verify and release, return to the technician.
RESULT_VERIFY = (Role.SENIOR_LAB_TECHNOLOGIST,)
# Record who was told about a critical result.
CRITICAL_COMMUNICATE = (Role.LAB_TECHNICIAN, Role.SENIOR_LAB_TECHNOLOGIST)
# Read unreleased values. The admin's reads are an audit view: each one is logged.
RESULT_VIEW_UNRELEASED = (
    Role.LAB_TECHNICIAN,
    Role.SENIOR_LAB_TECHNOLOGIST,
    Role.LAB_MANAGER,
    Role.ADMIN,
)
# Read released results. Doctors: their own orders only (checked in the service).
RESULT_VIEW = (Role.DOCTOR, *RESULT_VIEW_UNRELEASED)
# Acknowledge a critical result: the ordering doctor, or the admin on their
# behalf (logged as such).
CRITICAL_ACK = (Role.DOCTOR, Role.ADMIN)
# The doctor dashboard's "Lab results" widget: released results of the doctor's
# own orders only (the same data as their consultation pages).
RESULT_FEED = (Role.DOCTOR,)

# --- Phase 4: official reports, sharing and amendments (LAB-15 to LAB-17) -----------
# Report metadata/PDF. Doctors: own orders only (checked in reports.py). The
# admin may read metadata but not a report containing a restricted test.
REPORT_VIEW = (Role.DOCTOR, *CATALOG_VIEW)
# Share/unshare: the ordering doctor, or an admin on their behalf with a reason
# (sensitive reports are doctor-only).
REPORT_SHARE = (Role.DOCTOR, Role.ADMIN)
# Amendments: only a senior technologist starts one; entry is the usual lab
# entry set and verification is the senior set, always by a different user.
AMENDMENT_START = (Role.SENIOR_LAB_TECHNOLOGIST,)
AMENDMENT_ENTER = RESULT_ENTER
AMENDMENT_VERIFY = RESULT_VERIFY
