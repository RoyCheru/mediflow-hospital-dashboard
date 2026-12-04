"""`flask seed-lab-catalog`: the routine test library as drafts (LAB-5).

Idempotent. Loads ``seed_data/catalog.json``. A seeded test or panel is
created once; on later runs it is refreshed from the file **only while it is
an untouched draft** (``seed_touched`` false and never approved). Anything a
lab manager edited or approved is skipped and reported, never overwritten.
"""

import json
from pathlib import Path

from app.common.audit import record_audit
from app.extensions import db
from app.lab import engine
from app.lab.models import (
    LabDepartment,
    LabFormula,
    LabFormulaTestCase,
    LabInterpretationRule,
    LabPanel,
    LabPanelTest,
    LabParameter,
    LabReferenceRange,
    LabSpecimenType,
    LabTest,
    LabUnit,
    LabUnitConversion,
    LoincStatus,
    WorkflowStatus,
)

SEED_FILE = Path(__file__).parent / "seed_data" / "catalog.json"
BANNER = "Seed default, requires lab validation."


def load_spec(path=None):
    return json.loads(Path(path or SEED_FILE).read_text(encoding="utf-8"))


def _reference(spec):
    departments = {}
    for item in spec["departments"]:
        row = LabDepartment.query.filter_by(code=item["code"]).first()
        if row is None:
            row = LabDepartment(code=item["code"], name=item["name"], display_order=item["order"])
            db.session.add(row)
        departments[item["code"]] = row
    specimens = {}
    for item in spec["specimen_types"]:
        row = LabSpecimenType.query.filter_by(code=item["code"]).first()
        if row is None:
            row = LabSpecimenType(code=item["code"], name=item["name"], container=item["container"])
            db.session.add(row)
        specimens[item["code"]] = row
    for item in spec["units"]:
        if LabUnit.query.filter_by(code=item["code"]).first() is None:
            db.session.add(LabUnit(code=item["code"], ucum=item["ucum"]))
    for item in spec["conversions"]:
        exists = LabUnitConversion.query.filter_by(
            analyte=item["analyte"], from_unit=item["from_unit"], to_unit=item["to_unit"]
        ).first()
        if exists is None:
            db.session.add(
                LabUnitConversion(
                    analyte=item["analyte"],
                    from_unit=item["from_unit"],
                    to_unit=item["to_unit"],
                    factor=item["factor"],
                    offset=item.get("offset", 0.0),
                    note=item.get("note"),
                )
            )
    db.session.flush()
    return departments, specimens


def _refreshable(item):
    return not item.seed_touched and item.current_version_number is None


def _validate(spec_test):
    """The seed file must pass the same expression checks as the editor."""
    codes = {parameter["code"] for parameter in spec_test["parameters"]}
    names = codes | {"age", "female", "male", "pregnant", "mean_normal_pt", "isi"}
    for parameter in spec_test["parameters"]:
        formula = parameter.get("formula")
        if formula:
            engine.validate_expression(formula["expression"], names)
            if formula.get("applicability"):
                engine.validate_expression(formula["applicability"], names)
    for rule in spec_test.get("rules", []):
        engine.validate_expression(rule["condition"], engine.rule_names_for(codes))


def _apply_test(test, spec_test, departments, specimens):
    test.name = spec_test["name"]
    test.department_id = departments[spec_test["department"]].id
    test.specimen_type_id = specimens[spec_test["specimen"]].id
    test.alternate_specimens = spec_test.get("alternate_specimens", [])
    test.tat_routine_minutes = spec_test.get("tat_routine_minutes")
    test.tat_stat_minutes = spec_test.get("tat_stat_minutes")
    test.is_sensitive = spec_test.get("is_sensitive", False)
    test.patient_preparation = spec_test.get("patient_preparation")
    test.differential = spec_test.get("differential")
    test.description = spec_test.get("description")
    test.loinc_hint = spec_test.get("loinc_hint")
    test.source_note = BANNER
    test.workflow_status = WorkflowStatus.DRAFT
    db.session.flush()
    existing = {parameter.code: parameter for parameter in test.parameters}
    for order, spec_param in enumerate(spec_test["parameters"], start=1):
        parameter = existing.pop(spec_param["code"], None)
        if parameter is None:
            parameter = LabParameter(test_id=test.id, code=spec_param["code"])
            db.session.add(parameter)
        parameter.name = spec_param["name"]
        parameter.unit = spec_param.get("unit")
        parameter.ucum = spec_param.get("ucum")
        parameter.decimals = spec_param.get("decimals", 1)
        parameter.display_order = order * 10
        parameter.result_type = spec_param["result_type"]
        parameter.value_set = spec_param.get("value_set")
        parameter.loinc_hint = spec_param.get("loinc_hint")
        if parameter.loinc_status != LoincStatus.MANUAL:
            parameter.loinc_status = parameter.loinc_status or LoincStatus.PENDING
        parameter.plausibility_low = spec_param.get("plausibility_low")
        parameter.plausibility_high = spec_param.get("plausibility_high")
        parameter.delta_mode = spec_param.get("delta_mode")
        parameter.delta_value = spec_param.get("delta_value")
        parameter.delta_window_hours = spec_param.get("delta_window_hours")
        parameter.visibility = spec_param.get("visibility", "printed")
        parameter.alternate_units = spec_param.get("alternate_units", [])
        parameter.is_active = True
        db.session.flush()
        for range_ in parameter.ranges:
            range_.is_active = False
        for spec_range in spec_param.get("ranges", []):
            db.session.add(
                LabReferenceRange(
                    parameter_id=parameter.id,
                    sex=spec_range["sex"],
                    age_unit=spec_range["age_unit"],
                    age_low_value=spec_range["age_low_value"],
                    age_high_value=spec_range["age_high_value"],
                    age_low_days=engine.to_days(
                        spec_range["age_low_value"], spec_range["age_unit"]
                    ),
                    age_high_days=engine.to_days(
                        spec_range["age_high_value"], spec_range["age_unit"]
                    ),
                    condition=spec_range.get("condition"),
                    low=spec_range.get("low"),
                    high=spec_range.get("high"),
                    critical_low=spec_range.get("critical_low"),
                    critical_high=spec_range.get("critical_high"),
                    normal_text=spec_range.get("normal_text"),
                    source_note=spec_range.get("source_note"),
                    status="draft",
                )
            )
        spec_formula = spec_param.get("formula")
        if spec_formula:
            formula = parameter.formula or LabFormula(parameter_id=parameter.id, version=1)
            if parameter.formula is None:
                db.session.add(formula)
            formula.method = spec_formula.get("method")
            formula.expression = spec_formula["expression"]
            formula.applicability = spec_formula.get("applicability")
            formula.applicability_message = spec_formula.get("applicability_message")
            formula.required_settings = spec_formula.get("required_settings", [])
            formula.output_unit = spec_formula.get("output_unit")
            formula.output_decimals = spec_formula.get("output_decimals", 1)
            formula.inputs = sorted(
                code for code in (p["code"] for p in spec_test["parameters"])
                if code != spec_param["code"] and code in spec_formula["expression"]
            )
            formula.status = "draft"
            db.session.flush()
            for case in formula.test_cases:
                case.is_active = False
            for case in spec_formula.get("test_cases", []):
                db.session.add(
                    LabFormulaTestCase(
                        formula_id=formula.id,
                        description=case.get("description"),
                        inputs=case["inputs"],
                        expected=case.get("expected"),
                        tolerance=case.get("tolerance", 0.05),
                    )
                )
    for leftover in existing.values():
        leftover.is_active = False
    for rule in LabInterpretationRule.query.filter_by(test_id=test.id).all():
        rule.is_active = False
    for order, spec_rule in enumerate(spec_test.get("rules", []), start=1):
        db.session.add(
            LabInterpretationRule(
                test_id=test.id,
                rule_order=order,
                condition=spec_rule["condition"],
                text=spec_rule["text"],
                severity=spec_rule["severity"],
            )
        )
    db.session.flush()


def seed_lab_catalog(path=None):
    spec = load_spec(path)
    departments, specimens = _reference(spec)
    report = {"created": [], "refreshed": [], "skipped": []}
    for spec_test in spec["tests"]:
        _validate(spec_test)
        test = LabTest.query.filter_by(seed_key=spec_test["key"]).first()
        if test is None:
            if LabTest.query.filter_by(code=spec_test["code"]).first() is not None:
                report["skipped"].append(f"{spec_test['code']}: code already used by a lab test")
                continue
            test = LabTest(
                code=spec_test["code"],
                name=spec_test["name"],
                seed_key=spec_test["key"],
                department_id=departments[spec_test["department"]].id,
                specimen_type_id=specimens[spec_test["specimen"]].id,
                loinc_status=LoincStatus.PENDING,
            )
            db.session.add(test)
            db.session.flush()
            _apply_test(test, spec_test, departments, specimens)
            report["created"].append(spec_test["code"])
        elif _refreshable(test):
            _apply_test(test, spec_test, departments, specimens)
            db.session.expire(test)
            report["refreshed"].append(spec_test["code"])
        else:
            report["skipped"].append(f"{spec_test['code']}: edited or approved by the lab")
    for spec_panel in spec["panels"]:
        panel = LabPanel.query.filter_by(seed_key=spec_panel["key"]).first()
        if panel is not None and not _refreshable(panel):
            report["skipped"].append(f"{spec_panel['code']}: edited or approved by the lab")
            continue
        created = panel is None
        if created:
            panel = LabPanel(
                code=spec_panel["code"],
                name=spec_panel["name"],
                seed_key=spec_panel["key"],
                department_id=departments[spec_panel["department"]].id,
                loinc_status=LoincStatus.PENDING,
            )
            db.session.add(panel)
            db.session.flush()
        panel.name = spec_panel["name"]
        panel.department_id = departments[spec_panel["department"]].id
        panel.is_sensitive = spec_panel.get("sensitive", False)
        panel.source_note = BANNER
        panel.workflow_status = WorkflowStatus.DRAFT
        members = {
            member.test_id: member
            for member in LabPanelTest.query.filter_by(panel_id=panel.id)
        }
        for order, code in enumerate(spec_panel["tests"], start=1):
            test = LabTest.query.filter_by(code=code).first()
            if test is None:
                continue
            member = members.pop(test.id, None) or LabPanelTest(panel_id=panel.id, test_id=test.id)
            member.display_order = order
            member.is_active = True
            db.session.add(member)
        for member in members.values():
            member.is_active = False
        report["created" if created else "refreshed"].append(spec_panel["code"])
    record_audit(
        "lab.seed",
        "lab_catalog",
        None,
        actor_role="SYSTEM",
        after={key: len(value) for key, value in report.items()},
    )
    db.session.commit()
    return report
