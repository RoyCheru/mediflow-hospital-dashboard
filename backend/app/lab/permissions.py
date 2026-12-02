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
# Lab settings: the lab manager edits, the admin views.
SETTINGS_EDIT = (Role.LAB_MANAGER,)
SETTINGS_VIEW = (Role.LAB_MANAGER, Role.ADMIN)
# Import the LOINC table (CLI) and view its status.
LOINC_VIEW = CATALOG_VIEW
# Read-only catalog search for ordering: no ranges, formulas or rules.
DOCTOR_SEARCH = (Role.DOCTOR, *CATALOG_VIEW)
