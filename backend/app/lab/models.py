"""Laboratory catalog (LAB-2 to LAB-5, LAB-14 groundwork, LAB-17 flag).

The editable catalog (tests, panels, parameters, ranges, rules, formulas) is
the *working copy*. A lab manager approves it into an immutable
``LabCatalogVersion`` snapshot (full JSON). Later phases store the version id
on orders and results, so past reports never change. Rows are soft-deleted
(``is_active``); foreign keys are ON DELETE RESTRICT; no money is stored here.
"""

from uuid import uuid4

from sqlalchemy import event, func

from app.common.append_only import make_append_only
from app.common.base import BaseModel, TimestampMixin
from app.extensions import db

RESTRICT = {"ondelete": "RESTRICT"}


class ResultType:
    NUMERIC = "numeric"
    CODED = "coded"
    SEMI_QUANTITATIVE = "semi_quantitative"
    TITRE = "titre"
    TEXT = "text"
    CALCULATED = "calculated"
    ALL = (NUMERIC, CODED, SEMI_QUANTITATIVE, TITRE, TEXT, CALCULATED)


class LoincStatus:
    PENDING = "pending"
    MAPPED = "mapped"
    AMBIGUOUS = "ambiguous"
    MANUAL = "manual"
    ALL = (PENDING, MAPPED, AMBIGUOUS, MANUAL)


class WorkflowStatus:
    """Working copy state relative to the approved version."""

    DRAFT = "draft"  # edited (or never approved)
    PENDING_APPROVAL = "pending_approval"  # submitted for approval
    APPROVED = "approved"  # matches the current approved version
    ALL = (DRAFT, PENDING_APPROVAL, APPROVED)


def _in(values):
    return ", ".join(f"'{value}'" for value in values)


def _uuid_init(self, **kwargs):
    kwargs.setdefault("id", uuid4())
    BaseModel.__init__(self, **kwargs)


class LabDepartment(BaseModel, TimestampMixin):
    __tablename__ = "lab_departments"

    code = db.Column(db.String(32), nullable=False, unique=True)
    name = db.Column(db.String(120), nullable=False, unique=True)
    display_order = db.Column(db.Integer, nullable=False, default=0)
    is_active = db.Column(db.Boolean, nullable=False, default=True)

    __init__ = _uuid_init


class LabSpecimenType(BaseModel, TimestampMixin):
    __tablename__ = "lab_specimen_types"

    code = db.Column(db.String(32), nullable=False, unique=True)
    name = db.Column(db.String(120), nullable=False, unique=True)
    container = db.Column(db.String(160), nullable=True)
    notes = db.Column(db.Text, nullable=True)
    is_active = db.Column(db.Boolean, nullable=False, default=True)

    __init__ = _uuid_init


class LabUnit(BaseModel, TimestampMixin):
    """Display unit with its UCUM code where one applies."""

    __tablename__ = "lab_units"

    code = db.Column(db.String(40), nullable=False, unique=True)
    ucum = db.Column(db.String(60), nullable=True)
    description = db.Column(db.String(160), nullable=True)
    is_active = db.Column(db.Boolean, nullable=False, default=True)

    __init__ = _uuid_init


class LabUnitConversion(BaseModel, TimestampMixin):
    """value_in_to = value_in_from * factor (+ offset). Analyte-specific when
    the factor depends on molar mass (creatinine, glucose, cholesterol...)."""

    __tablename__ = "lab_unit_conversions"
    __table_args__ = (
        db.UniqueConstraint("analyte", "from_unit", "to_unit", name="uq_lab_unit_conversion"),
        db.CheckConstraint("factor > 0", name="ck_lab_unit_conversion_factor"),
    )

    analyte = db.Column(db.String(60), nullable=False, default="")
    from_unit = db.Column(db.String(40), nullable=False)
    to_unit = db.Column(db.String(40), nullable=False)
    factor = db.Column(db.Float, nullable=False)
    offset = db.Column(db.Float, nullable=False, default=0.0)
    note = db.Column(db.Text, nullable=True)

    __init__ = _uuid_init


class _Catalogued:
    """Columns shared by tests and panels (orderable, versioned items)."""

    code = db.Column(db.String(40), nullable=False, unique=True)
    name = db.Column(db.String(160), nullable=False)
    description = db.Column(db.Text, nullable=True)
    is_active = db.Column(db.Boolean, nullable=False, default=True)
    is_sensitive = db.Column(db.Boolean, nullable=False, default=False)
    loinc_code = db.Column(db.String(20), nullable=True)
    loinc_status = db.Column(db.String(16), nullable=False, default=LoincStatus.PENDING)
    loinc_hint = db.Column(db.JSON, nullable=True)
    workflow_status = db.Column(db.String(20), nullable=False, default=WorkflowStatus.DRAFT)
    current_version_number = db.Column(db.Integer, nullable=True)
    submitted_at = db.Column(db.DateTime(timezone=True), nullable=True)
    # Seed bookkeeping: a seeded item is refreshed by the seed only while untouched.
    seed_key = db.Column(db.String(80), nullable=True, unique=True)
    seed_touched = db.Column(db.Boolean, nullable=False, default=False)
    source_note = db.Column(db.Text, nullable=True)
    display_order = db.Column(db.Integer, nullable=False, default=0)


class LabTest(_Catalogued, BaseModel, TimestampMixin):
    __tablename__ = "lab_tests"
    __table_args__ = (
        db.CheckConstraint(f"loinc_status IN ({_in(LoincStatus.ALL)})", name="ck_lab_tests_loinc"),
        db.CheckConstraint(
            f"workflow_status IN ({_in(WorkflowStatus.ALL)})", name="ck_lab_tests_workflow"
        ),
        db.CheckConstraint(
            "tat_routine_minutes IS NULL OR tat_routine_minutes > 0", name="ck_lab_tests_tat"
        ),
        db.CheckConstraint(
            "tat_stat_minutes IS NULL OR tat_stat_minutes > 0", name="ck_lab_tests_tat_stat"
        ),
    )

    short_code = db.Column(db.String(20), nullable=True)
    department_id = db.Column(
        db.Uuid(as_uuid=True), db.ForeignKey("lab_departments.id", **RESTRICT), nullable=False
    )
    specimen_type_id = db.Column(
        db.Uuid(as_uuid=True), db.ForeignKey("lab_specimen_types.id", **RESTRICT), nullable=False
    )
    # Other acceptable specimen type codes (the primary one is specimen_type_id).
    alternate_specimens = db.Column(db.JSON, nullable=False, default=list)
    tat_routine_minutes = db.Column(db.Integer, nullable=True)
    tat_stat_minutes = db.Column(db.Integer, nullable=True)
    patient_preparation = db.Column(db.Text, nullable=True)
    # LAB-11: parameters whose percentages must add up to a total, for example
    # {"codes": ["neut_pct", ...], "total": 100, "tolerance": 2}. Versioned.
    differential = db.Column(db.JSON, nullable=True)
    # Price placeholder: the lab billing phase links a price-list service here.
    service_id = db.Column(
        db.Uuid(as_uuid=True), db.ForeignKey("services.id", **RESTRICT), nullable=True
    )

    department = db.relationship("LabDepartment", lazy="joined")
    specimen_type = db.relationship("LabSpecimenType", lazy="joined")
    parameters = db.relationship(
        "LabParameter",
        back_populates="test",
        order_by="LabParameter.display_order",
        lazy="selectin",
    )

    __init__ = _uuid_init


class LabPanel(_Catalogued, BaseModel, TimestampMixin):
    __tablename__ = "lab_panels"
    __table_args__ = (
        db.CheckConstraint(f"loinc_status IN ({_in(LoincStatus.ALL)})", name="ck_lab_panels_loinc"),
        db.CheckConstraint(
            f"workflow_status IN ({_in(WorkflowStatus.ALL)})", name="ck_lab_panels_workflow"
        ),
    )

    department_id = db.Column(
        db.Uuid(as_uuid=True), db.ForeignKey("lab_departments.id", **RESTRICT), nullable=False
    )
    specimen_type_id = db.Column(
        db.Uuid(as_uuid=True), db.ForeignKey("lab_specimen_types.id", **RESTRICT), nullable=True
    )
    # The panel's own price-list service: a panel is billed as one line (POT-1).
    service_id = db.Column(
        db.Uuid(as_uuid=True), db.ForeignKey("services.id", **RESTRICT), nullable=True
    )

    department = db.relationship("LabDepartment", lazy="joined")
    specimen_type = db.relationship("LabSpecimenType", lazy="joined")
    differential = db.Column(db.JSON, nullable=True)
    members = db.relationship(
        "LabPanelTest", order_by="LabPanelTest.display_order", lazy="selectin"
    )

    __init__ = _uuid_init


class LabPanelTest(BaseModel, TimestampMixin):
    __tablename__ = "lab_panel_tests"
    __table_args__ = (db.UniqueConstraint("panel_id", "test_id", name="uq_lab_panel_test"),)

    panel_id = db.Column(
        db.Uuid(as_uuid=True), db.ForeignKey("lab_panels.id", **RESTRICT), nullable=False
    )
    test_id = db.Column(
        db.Uuid(as_uuid=True), db.ForeignKey("lab_tests.id", **RESTRICT), nullable=False
    )
    display_order = db.Column(db.Integer, nullable=False, default=0)
    is_active = db.Column(db.Boolean, nullable=False, default=True)

    test = db.relationship("LabTest", lazy="joined")

    __init__ = _uuid_init


class LabParameter(BaseModel, TimestampMixin):
    """A reportable value inside a test."""

    __tablename__ = "lab_parameters"
    __table_args__ = (
        db.UniqueConstraint("test_id", "code", name="uq_lab_parameter_code"),
        db.CheckConstraint(f"result_type IN ({_in(ResultType.ALL)})", name="ck_lab_param_type"),
        db.CheckConstraint(f"loinc_status IN ({_in(LoincStatus.ALL)})", name="ck_lab_param_loinc"),
        db.CheckConstraint(
            "delta_mode IS NULL OR delta_mode IN ('percent', 'absolute')",
            name="ck_lab_param_delta_mode",
        ),
        db.CheckConstraint("visibility IN ('printed', 'hidden')", name="ck_lab_param_visibility"),
        db.CheckConstraint("decimals >= 0 AND decimals <= 6", name="ck_lab_param_decimals"),
    )

    test_id = db.Column(
        db.Uuid(as_uuid=True), db.ForeignKey("lab_tests.id", **RESTRICT), nullable=False
    )
    # A short identifier used as the variable name in formulas and rules.
    code = db.Column(db.String(40), nullable=False)
    name = db.Column(db.String(160), nullable=False)
    unit = db.Column(db.String(40), nullable=True)
    ucum = db.Column(db.String(60), nullable=True)
    decimals = db.Column(db.Integer, nullable=False, default=1)
    display_order = db.Column(db.Integer, nullable=False, default=0)
    result_type = db.Column(db.String(24), nullable=False, default=ResultType.NUMERIC)
    # coded: [{"value": "Negative", "normal": true}, ...]
    # semi_quantitative: ordered levels, same shape, lowest first.
    value_set = db.Column(db.JSON, nullable=True)
    loinc_code = db.Column(db.String(20), nullable=True)
    loinc_status = db.Column(db.String(16), nullable=False, default=LoincStatus.PENDING)
    loinc_hint = db.Column(db.JSON, nullable=True)
    plausibility_low = db.Column(db.Float, nullable=True)
    plausibility_high = db.Column(db.Float, nullable=True)
    delta_mode = db.Column(db.String(10), nullable=True)
    delta_value = db.Column(db.Float, nullable=True)
    delta_window_hours = db.Column(db.Integer, nullable=True)
    better_direction = db.Column(db.String(10), nullable=False, default="none")
    visibility = db.Column(db.String(10), nullable=False, default="printed")
    # LAB-11: other units a value may be typed in, each with an explicit factor
    # into ``unit``: [{"unit": "mg/dL", "factor": 88.4, "offset": 0}]. Versioned,
    # so only lab-manager-approved conversions are ever applied.
    alternate_units = db.Column(db.JSON, nullable=False, default=list)
    is_active = db.Column(db.Boolean, nullable=False, default=True)

    test = db.relationship("LabTest", back_populates="parameters")
    ranges = db.relationship("LabReferenceRange", lazy="selectin", back_populates="parameter")
    formula = db.relationship("LabFormula", uselist=False, lazy="selectin")

    __init__ = _uuid_init


class LabReferenceRange(BaseModel, TimestampMixin):
    """Per parameter, sex, age band (stored in days) and optional condition.

    The age band is [low, high): low inclusive, high exclusive, NULL high means
    unbounded. It is kept as entered (``age_low_value``/``age_high_value`` in
    ``age_unit``) so a birthday lands exactly on the edge, and normalized to
    days (year = 365.25 days, month = 30.4375 days) for ordering and overlap.
    """

    __tablename__ = "lab_reference_ranges"
    __table_args__ = (
        db.CheckConstraint("sex IN ('any', 'male', 'female')", name="ck_lab_range_sex"),
        db.CheckConstraint("status IN ('draft', 'approved')", name="ck_lab_range_status"),
        db.CheckConstraint("age_unit IN ('days', 'months', 'years')", name="ck_lab_range_age_unit"),
        db.CheckConstraint(
            "age_high_days IS NULL OR age_low_days < age_high_days", name="ck_lab_range_age"
        ),
        db.CheckConstraint("low IS NULL OR high IS NULL OR low <= high", name="ck_lab_range_order"),
    )

    parameter_id = db.Column(
        db.Uuid(as_uuid=True), db.ForeignKey("lab_parameters.id", **RESTRICT), nullable=False
    )
    sex = db.Column(db.String(8), nullable=False, default="any")
    # As entered (exact calendar comparison) ...
    age_low_value = db.Column(db.Integer, nullable=False, default=0)
    age_high_value = db.Column(db.Integer, nullable=True)
    # ... and normalized to days (ordering, overlap and gap checks).
    age_low_days = db.Column(db.Integer, nullable=False, default=0)
    age_high_days = db.Column(db.Integer, nullable=True)
    age_unit = db.Column(db.String(8), nullable=False, default="years")
    condition = db.Column(db.String(40), nullable=True)
    low = db.Column(db.Float, nullable=True)
    high = db.Column(db.Float, nullable=True)
    critical_low = db.Column(db.Float, nullable=True)
    critical_high = db.Column(db.Float, nullable=True)
    normal_text = db.Column(db.String(160), nullable=True)
    valid_from = db.Column(db.Date, nullable=True)
    status = db.Column(db.String(10), nullable=False, default="draft")
    source_note = db.Column(db.Text, nullable=True)
    approved_by_id = db.Column(
        db.Uuid(as_uuid=True), db.ForeignKey("users.id", **RESTRICT), nullable=True
    )
    approved_at = db.Column(db.DateTime(timezone=True), nullable=True)
    is_active = db.Column(db.Boolean, nullable=False, default=True)

    parameter = db.relationship("LabParameter", back_populates="ranges")

    __init__ = _uuid_init


class LabInterpretationRule(BaseModel, TimestampMixin):
    __tablename__ = "lab_interpretation_rules"
    __table_args__ = (
        db.CheckConstraint(
            "(test_id IS NOT NULL AND panel_id IS NULL) OR "
            "(test_id IS NULL AND panel_id IS NOT NULL)",
            name="ck_lab_rule_owner",
        ),
        db.CheckConstraint(
            "severity IN ('info', 'abnormal', 'critical')", name="ck_lab_rule_severity"
        ),
    )

    test_id = db.Column(
        db.Uuid(as_uuid=True), db.ForeignKey("lab_tests.id", **RESTRICT), nullable=True
    )
    panel_id = db.Column(
        db.Uuid(as_uuid=True), db.ForeignKey("lab_panels.id", **RESTRICT), nullable=True
    )
    rule_order = db.Column(db.Integer, nullable=False, default=0)
    # Restricted expression over parameter values, flags and patient context.
    condition = db.Column(db.Text, nullable=False)
    text = db.Column(db.Text, nullable=False)
    severity = db.Column(db.String(10), nullable=False, default="info")
    is_active = db.Column(db.Boolean, nullable=False, default=True)

    __init__ = _uuid_init


class LabFormula(BaseModel, TimestampMixin):
    """Calculated field for a parameter of result type ``calculated``."""

    __tablename__ = "lab_formulas"
    __table_args__ = (
        db.UniqueConstraint("parameter_id", name="uq_lab_formula_parameter"),
        db.CheckConstraint("output_decimals >= 0 AND output_decimals <= 6", name="ck_formula_dp"),
    )

    parameter_id = db.Column(
        db.Uuid(as_uuid=True), db.ForeignKey("lab_parameters.id", **RESTRICT), nullable=False
    )
    method = db.Column(db.String(60), nullable=True)
    expression = db.Column(db.Text, nullable=False)
    # Variable names the expression may use (parameter codes, context, settings).
    inputs = db.Column(db.JSON, nullable=False, default=list)
    # Optional restricted expression; when false the field is "not calculable".
    applicability = db.Column(db.Text, nullable=True)
    applicability_message = db.Column(db.String(200), nullable=True)
    # Lab settings the formula needs (for example INR: mean_normal_pt, isi).
    required_settings = db.Column(db.JSON, nullable=False, default=list)
    output_unit = db.Column(db.String(40), nullable=True)
    output_decimals = db.Column(db.Integer, nullable=False, default=1)
    version = db.Column(db.Integer, nullable=False, default=1)
    status = db.Column(db.String(10), nullable=False, default="draft")

    test_cases = db.relationship(
        "LabFormulaTestCase", lazy="selectin", order_by="LabFormulaTestCase.created_at"
    )

    __init__ = _uuid_init


class LabFormulaTestCase(BaseModel, TimestampMixin):
    __tablename__ = "lab_formula_test_cases"

    formula_id = db.Column(
        db.Uuid(as_uuid=True), db.ForeignKey("lab_formulas.id", **RESTRICT), nullable=False
    )
    description = db.Column(db.String(200), nullable=True)
    inputs = db.Column(db.JSON, nullable=False, default=dict)
    # None means the formula must report "not calculable" for these inputs.
    expected = db.Column(db.Float, nullable=True)
    tolerance = db.Column(db.Float, nullable=False, default=0.05)
    is_active = db.Column(db.Boolean, nullable=False, default=True)

    __init__ = _uuid_init


class LabCoagCalibration(BaseModel, TimestampMixin):
    """Per analyzer and reagent lot: mean normal PT and ISI for INR (LAB-4).
    No defaults are shipped; INR is not calculated until one is active."""

    __tablename__ = "lab_coag_calibrations"
    __table_args__ = (
        db.UniqueConstraint("analyzer", "reagent_lot", name="uq_lab_coag_lot"),
        db.CheckConstraint("isi > 0 AND mean_normal_pt > 0", name="ck_lab_coag_positive"),
    )

    analyzer = db.Column(db.String(120), nullable=False)
    reagent = db.Column(db.String(120), nullable=True)
    reagent_lot = db.Column(db.String(80), nullable=False)
    isi = db.Column(db.Float, nullable=False)
    mean_normal_pt = db.Column(db.Float, nullable=False)
    is_active = db.Column(db.Boolean, nullable=False, default=True)

    __init__ = _uuid_init


class LabCatalogVersion(BaseModel):
    """Immutable approved snapshot of a test or panel (LAB-3, LAB-14)."""

    __tablename__ = "lab_catalog_versions"
    __table_args__ = (
        db.UniqueConstraint(
            "item_type", "item_id", "version_number", name="uq_lab_catalog_version"
        ),
        db.CheckConstraint("item_type IN ('test', 'panel')", name="ck_lab_version_item_type"),
    )

    item_type = db.Column(db.String(10), nullable=False)
    item_id = db.Column(db.Uuid(as_uuid=True), nullable=False, index=True)
    version_number = db.Column(db.Integer, nullable=False)
    snapshot = db.Column(db.JSON, nullable=False)
    submitted_by_id = db.Column(
        db.Uuid(as_uuid=True), db.ForeignKey("users.id", **RESTRICT), nullable=True
    )
    approved_by_id = db.Column(
        db.Uuid(as_uuid=True), db.ForeignKey("users.id", **RESTRICT), nullable=False
    )
    approved_at = db.Column(db.DateTime(timezone=True), nullable=False, server_default=func.now())
    note = db.Column(db.Text, nullable=True)

    approver = db.relationship("User", foreign_keys=[approved_by_id], lazy="joined")

    __init__ = _uuid_init


class LoincTerm(db.Model):
    """The imported LOINC table (read-only for the app)."""

    __tablename__ = "lab_loinc_terms"
    __table_args__ = (db.Index("ix_lab_loinc_component", "component"),)

    loinc_num = db.Column(db.String(10), primary_key=True)
    component = db.Column(db.String(255), nullable=True)
    property = db.Column(db.String(30), nullable=True)
    time_aspect = db.Column(db.String(30), nullable=True)
    system = db.Column(db.String(100), nullable=True)
    scale = db.Column(db.String(30), nullable=True)
    method = db.Column(db.String(100), nullable=True)
    long_common_name = db.Column(db.String(400), nullable=True)
    short_name = db.Column(db.String(80), nullable=True)
    loinc_class = db.Column(db.String(40), nullable=True)
    status = db.Column(db.String(20), nullable=True)
    external_copyright_notice = db.Column(db.Text, nullable=True)


@event.listens_for(LabCatalogVersion, "before_update")
def _no_version_update(mapper, connection, target):
    raise ValueError("lab_catalog_versions is append-only: UPDATE refused")


@event.listens_for(LabCatalogVersion, "before_delete")
def _no_version_delete(mapper, connection, target):
    raise ValueError("lab_catalog_versions is append-only: DELETE refused")


make_append_only(LabCatalogVersion.__table__)
