"""Lab catalog bulk import/export, bulk review approval and admin price linking."""

import hashlib
import io
import time

import pytest

from app.audit.models import AuditLog
from app.billing.models import Invoice
from app.common.enums import Role
from app.extensions import db
from app.lab.bulk import HEADERS, PRICE_HEADERS  # noqa: F401
from app.lab.models import (
    LabCatalogVersion,
    LabFormula,
    LabFormulaTestCase,
    LabInterpretationRule,
    LabPanel,
    LabPanelTest,
    LabParameter,
    LabReferenceRange,
    LabTest,
    WorkflowStatus,
)
from app.lab.spreadsheet import (
    read_csv_files,
    read_xlsx_numbered,
    write_csv_sheets,
    write_xlsx,
)
from app.scheduling.models import Department, Service, ServicePrice
from tests.conftest import login, make_user
from tests.helpers import auth, create_visit_flow

PASSWORD = "LabUser12345!"
LAB_USERS = {
    "lab_manager": ("labmanager@test.local", "0700000011", Role.LAB_MANAGER),
    "senior": ("senior@test.local", "0700000012", Role.SENIOR_LAB_TECHNOLOGIST),
    "technician": ("tech@test.local", "0700000013", Role.LAB_TECHNICIAN),
}
API = "/api/v1"


def _call(client, token, method, url, body=None):
    response = getattr(client, method)(f"{API}{url}", json=body or {}, headers=auth(token))
    return response, (response.get_json() or {}).get("data")


def _upload(client, token, url, data, filename="catalog.xlsx", valid_only=False, fields=None):
    payload = {"file": (io.BytesIO(data), filename, "application/octet-stream")}
    if valid_only:
        payload["valid_only"] = "true"
    if fields:
        payload.update(fields)
    return client.post(
        f"{API}{url}",
        data=payload,
        content_type="multipart/form-data",
        headers=auth(token),
    )


def _rows(headers, items):
    return [headers] + [[item.get(header, "") for header in headers] for item in items]


def _workbook(
    tests=(),
    parameters=(),
    ranges=(),
    interpretations=(),
    panels=(),
    extra_sheets=(),
):
    sheets = [
        ("Tests", _rows(HEADERS["Tests"], tests)),
        ("Parameters", _rows(HEADERS["Parameters"], parameters)),
        ("Ranges", _rows(HEADERS["Ranges"], ranges)),
        ("Interpretations", _rows(HEADERS["Interpretations"], interpretations)),
        ("Panels", _rows(HEADERS["Panels"], panels)),
    ]
    sheets.extend(extra_sheets)
    return write_xlsx(sheets)


def _clean_test(code="T1", **overrides):
    row = {
        "code": code,
        "name": f"Test {code}",
        "department": "BIOCHEM",
        "specimen_type": "SERUM",
        "tat_routine_minutes": 60,
        "tat_stat_minutes": 30,
        "loinc_code": "2823-3",
        "sensitive": "no",
        "display_order": 10,
        "active": "yes",
    }
    row.update(overrides)
    return row


def _clean_param(test_code="T1", parameter_code="k", **overrides):
    row = {
        "test_code": test_code,
        "parameter_code": parameter_code,
        "name": "Potassium",
        "unit": "mmol/L",
        "result_type": "numeric",
        "decimals": 1,
        "coded_values": "",
        "delta_mode": "",
        "delta_value": "",
        "delta_window_hours": "",
        "plausibility_low": 1,
        "plausibility_high": 12,
        "better_direction": "lower",
        "display_order": 10,
    }
    row.update(overrides)
    return row


def _clean_range(test_code="T1", parameter_code="k", **overrides):
    row = {
        "test_code": test_code,
        "parameter_code": parameter_code,
        "sex": "any",
        "age_from": 0,
        "age_to": "",
        "age_unit": "years",
        "condition": "",
        "low": 3.5,
        "high": 5.1,
        "critical_low": 2.5,
        "critical_high": 6.5,
        "source_note": "Synthetic test range",
    }
    row.update(overrides)
    return row


def _clean_file():
    return _workbook(
        tests=[_clean_test("T1")],
        parameters=[_clean_param("T1", "k")],
        ranges=[_clean_range("T1", "k")],
    )


@pytest.fixture()
def ltokens(client, tokens):
    from app.lab.seed import _reference, load_spec

    for email, phone, role in LAB_USERS.values():
        make_user(email, phone, PASSWORD, role, "Lab", role.value.title())
    _reference(load_spec())
    db.session.commit()
    return {
        **tokens,
        **{key: login(client, value[0], PASSWORD) for key, value in LAB_USERS.items()},
    }


def test_template_download_and_clean_import_preview_confirm(client, ltokens):
    manager = ltokens["lab_manager"]
    response = client.get(f"{API}/lab/catalog/template", headers=auth(manager))
    assert response.status_code == 200
    assert response.data.startswith(b"PK")
    assert "spreadsheetml" in response.content_type
    sheets = read_xlsx_numbered(response.data)
    assert {"Instructions", "Tests", "Parameters", "Ranges", "Interpretations", "Panels"} <= set(
        sheets
    )
    assert sheets["Tests"][0][1] == HEADERS["Tests"]
    assert sheets["Parameters"][0][1] == HEADERS["Parameters"]

    data = _workbook(
        tests=[
            _clean_test("T1"),
            _clean_test(
                "T2",
                name="Calculated test",
                department="HAEM",
                specimen_type="EDTA_WB",
                loinc_code="",
            ),
        ],
        parameters=[
            _clean_param("T1", "k"),
            _clean_param(
                "T1",
                "code_val",
                name="Coded result",
                unit="",
                result_type="coded",
                decimals=0,
                coded_values="Negative:normal;Positive:abnormal",
                plausibility_low="",
                plausibility_high="",
                better_direction="none",
                display_order=20,
            ),
            _clean_param(
                "T2",
                "calc",
                name="Calculated placeholder",
                unit="",
                result_type="calculated",
                decimals=1,
                plausibility_low="",
                plausibility_high="",
                display_order=10,
            ),
        ],
        ranges=[_clean_range("T1", "k")],
        interpretations=[
            {
                "test_code": "T1",
                "parameter_code": "k",
                "condition": "flag_k == 'high'",
                "text": "High potassium",
                "severity": "abnormal",
            }
        ],
        panels=[
            {
                "panel_code": "PAN1",
                "name": "Panel one",
                "department": "BIOCHEM",
                "specimen_type": "SERUM",
                "member_test_code": "T1",
                "differential": "",
            },
            {
                "panel_code": "PAN1",
                "name": "Panel one",
                "department": "BIOCHEM",
                "specimen_type": "SERUM",
                "member_test_code": "T2",
                "differential": "",
            },
        ],
    )
    assert LabTest.query.count() == 0
    preview = _upload(client, manager, "/lab/catalog/import/preview", data)
    assert preview.status_code == 200, preview.get_json()
    report = preview.get_json()["data"]
    assert report["errors"] == []
    assert report["counts"]["new"] > 0
    assert report["file_name"] == "catalog.xlsx"
    assert report["sha256"] == hashlib.sha256(data).hexdigest()
    assert any(w["sheet"] == "Parameters" and w["row"] == 4 for w in report["warnings"])
    # Preview writes nothing.
    assert LabTest.query.count() == 0

    confirmed = _upload(client, manager, "/lab/catalog/import/confirm", data)
    assert confirmed.status_code == 200, confirmed.get_json()
    result = confirmed.get_json()["data"]
    assert {item["code"] for item in result["applied"]["created"]} == {"T1", "T2", "PAN1"}
    t1 = LabTest.query.filter_by(code="T1").one()
    t2 = LabTest.query.filter_by(code="T2").one()
    assert t1.workflow_status == WorkflowStatus.DRAFT
    assert t1.current_version_number is None
    assert t1.loinc_code == "2823-3" and t1.loinc_status == "manual"
    assert t1.display_order == 10
    assert t2.workflow_status == WorkflowStatus.DRAFT
    k = LabParameter.query.filter_by(test_id=t1.id, code="k").one()
    assert k.unit == "mmol/L" and k.better_direction == "lower"
    coded = LabParameter.query.filter_by(test_id=t1.id, code="code_val").one()
    assert coded.value_set == [
        {"value": "Negative", "normal": True},
        {"value": "Positive", "normal": False},
    ]
    calc = LabParameter.query.filter_by(test_id=t2.id, code="calc").one()
    assert calc.result_type == "calculated" and calc.formula is None
    response, detail = _call(client, manager, "get", f"/lab/tests/{t2.id}")
    assert detail["parameters"][0]["needs_formula"] is True
    range_ = LabReferenceRange.query.filter_by(parameter_id=k.id).one()
    assert range_.status == "draft" and range_.low == 3.5 and range_.critical_low == 2.5
    rule = LabInterpretationRule.query.filter_by(test_id=t1.id).one()
    assert rule.condition == "flag_k == 'high'" and rule.severity == "abnormal"
    panel = LabPanel.query.filter_by(code="PAN1").one()
    assert panel.workflow_status == WorkflowStatus.DRAFT
    assert [m.test.code for m in panel.members if m.is_active] == ["T1", "T2"]
    assert panel.specimen_type is not None
    audit = AuditLog.query.filter_by(action="lab.catalog.import").one()
    assert audit.actor_user_id is not None and audit.actor_role == "LAB_MANAGER"
    assert audit.after["file_name"] == "catalog.xlsx"
    assert audit.after["sha256"] == hashlib.sha256(data).hexdigest()
    assert audit.after["counts"]["errors"] == 0
    assert len(audit.after["created_draft_versions"]) == 3


def test_validation_errors_report_sheet_row_column_and_valid_rows_only(client, ltokens):
    manager = ltokens["lab_manager"]

    def preview(data, filename="errors.xlsx"):
        response = _upload(client, manager, "/lab/catalog/import/preview", data, filename)
        assert response.status_code == 200, response.get_json()
        return response.get_json()["data"]

    cases = [
        (
            "unit",
            _workbook(
                tests=[_clean_test("U1")],
                parameters=[_clean_param("U1", "k", unit="mmo1/L")],
            ),
            "Parameters",
            2,
            "unit",
        ),
        (
            "limit order",
            _workbook(
                tests=[_clean_test("L1")],
                parameters=[_clean_param("L1", "k")],
                ranges=[_clean_range("L1", "k", low=5, high=2)],
            ),
            "Ranges",
            2,
            "low",
        ),
        (
            "range overlap",
            _workbook(
                tests=[_clean_test("O1")],
                parameters=[_clean_param("O1", "k")],
                ranges=[
                    _clean_range("O1", "k", age_from=0, age_to=18),
                    _clean_range("O1", "k", age_from=10, age_to=20),
                ],
            ),
            "Ranges",
            3,
            "age_from",
        ),
        (
            "delta incomplete",
            _workbook(
                tests=[_clean_test("D1")],
                parameters=[_clean_param("D1", "k", delta_mode="absolute", delta_window_hours=24)],
            ),
            "Parameters",
            2,
            "delta_value",
        ),
        (
            "delta fields without mode",
            _workbook(
                tests=[_clean_test("D2")],
                parameters=[_clean_param("D2", "k", delta_value=1)],
            ),
            "Parameters",
            2,
            "delta_mode",
        ),
        (
            "condition syntax",
            _workbook(
                tests=[_clean_test("C1")],
                parameters=[_clean_param("C1", "k")],
                interpretations=[
                    {
                        "test_code": "C1",
                        "parameter_code": "k",
                        "condition": "flag_k ==",
                        "text": "Broken",
                        "severity": "info",
                    }
                ],
            ),
            "Interpretations",
            2,
            "condition",
        ),
        (
            "unknown department",
            _workbook(tests=[_clean_test("DEP1", department="NOPE")]),
            "Tests",
            2,
            "department",
        ),
        (
            "unknown specimen type",
            _workbook(tests=[_clean_test("SPEC1", specimen_type="NOPE")]),
            "Tests",
            2,
            "specimen_type",
        ),
        (
            "duplicate test code",
            _workbook(tests=[_clean_test("DUP"), _clean_test("DUP", name="Again")]),
            "Tests",
            3,
            "code",
        ),
        (
            "duplicate parameter code",
            _workbook(
                tests=[_clean_test("DP1")],
                parameters=[
                    _clean_param("DP1", "k"),
                    _clean_param("DP1", "k", name="Duplicate"),
                ],
            ),
            "Parameters",
            3,
            "parameter_code",
        ),
        (
            "LOINC format",
            _workbook(tests=[_clean_test("LO1", loinc_code="NOTLOINC")]),
            "Tests",
            2,
            "loinc_code",
        ),
        (
            "unknown panel member",
            _workbook(
                panels=[
                    {
                        "panel_code": "P1",
                        "name": "Panel",
                        "department": "BIOCHEM",
                        "specimen_type": "SERUM",
                        "member_test_code": "MISSING",
                        "differential": "",
                    }
                ]
            ),
            "Panels",
            2,
            "member_test_code",
        ),
    ]
    for name, data, sheet, row, column in cases:
        report = preview(data)
        matching = [
            item
            for item in report["errors"]
            if item["sheet"] == sheet and item["row"] == row and item["column"] == column
        ]
        assert matching, (name, report["errors"])
        assert all(item["message"] for item in matching)

    # Gaps are warnings, not errors.
    gap = preview(
        _workbook(
            tests=[_clean_test("GAP")],
            parameters=[_clean_param("GAP", "k")],
            ranges=[_clean_range("GAP", "k", age_from=18)],
        )
    )
    assert gap["errors"] == []
    assert any(
        item["sheet"] == "Ranges" and "no male range from 0" in item["message"]
        for item in gap["warnings"]
    )

    # Formula columns are rejected; formulas are never imported.
    formula_sheets = [
        ("Tests", _rows(HEADERS["Tests"], [_clean_test("F1")])),
        (
            "Parameters",
            [
                HEADERS["Parameters"] + ["formula"],
                [_clean_param("F1", "k").get(header, "") for header in HEADERS["Parameters"]]
                + ["k * 2"],
            ],
        ),
    ]
    formula_file = write_xlsx(formula_sheets)
    formula_report = preview(formula_file)
    assert any(
        item["sheet"] == "Parameters"
        and item["row"] == 1
        and item["column"] == "formula"
        and "Formulas are not accepted" in item["message"]
        for item in formula_report["errors"]
    )

    # Valid rows can be imported when the manager explicitly chooses valid rows only.
    mixed = _workbook(
        tests=[
            _clean_test("GOOD1"),
            _clean_test("BAD1", department="NOPE"),
        ],
        parameters=[_clean_param("GOOD1", "k")],
    )
    mixed_preview = preview(mixed)
    assert mixed_preview["errors"] and mixed_preview["counts"]["new"] >= 1
    blocked = _upload(client, manager, "/lab/catalog/import/confirm", mixed)
    assert blocked.status_code == 409
    assert blocked.get_json()["error"]["code"] == "IMPORT_HAS_ERRORS"
    assert LabTest.query.count() == 0
    allowed = _upload(client, manager, "/lab/catalog/import/confirm", mixed, valid_only=True)
    assert allowed.status_code == 200, allowed.get_json()
    assert {test.code for test in LabTest.query.all()} == {"GOOD1"}


def test_import_is_idempotent_and_existing_approved_gets_a_draft_only(client, ltokens):
    manager = ltokens["lab_manager"]
    data = _clean_file()
    for _ in range(2):
        response = _upload(client, manager, "/lab/catalog/import/confirm", data)
        assert response.status_code == 200, response.get_json()
    assert LabTest.query.count() == 1
    test = LabTest.query.filter_by(code="T1").one()
    assert LabParameter.query.filter_by(test_id=test.id).count() == 1
    assert LabReferenceRange.query.filter_by(parameter_id=test.parameters[0].id).count() == 1
    second = _upload(client, manager, "/lab/catalog/import/preview", data).get_json()["data"]
    assert second["counts"]["new"] == 0 and second["counts"]["changed"] == 0
    assert second["counts"]["unchanged"] > 0

    # Approve, then import a changed row: approved snapshot is untouched and a draft starts.
    response, _ = _call(client, manager, "post", f"/lab/tests/{test.id}/submit")
    assert response.status_code == 200
    response, version = _call(client, manager, "post", f"/lab/tests/{test.id}/approve")
    assert response.status_code == 201, response.get_json()
    assert version["version_number"] == 1
    old_snapshot = LabCatalogVersion.query.filter_by(version_number=1).one().snapshot
    changed_file = _workbook(
        tests=[_clean_test("T1", name="Renamed by import")],
        parameters=[_clean_param("T1", "k")],
        ranges=[_clean_range("T1", "k")],
    )
    preview = _upload(client, manager, "/lab/catalog/import/preview", changed_file).get_json()[
        "data"
    ]
    assert preview["errors"] == [] and preview["counts"]["changed"] == 1
    response = _upload(client, manager, "/lab/catalog/import/confirm", changed_file)
    assert response.status_code == 200, response.get_json()
    db.session.expire_all()
    test = LabTest.query.filter_by(code="T1").one()
    assert test.name == "Renamed by import"
    assert test.workflow_status == WorkflowStatus.DRAFT
    assert test.current_version_number == 1
    assert LabCatalogVersion.query.filter_by(version_number=1).one().snapshot == old_snapshot
    assert LabTest.query.count() == 1
    assert LabParameter.query.filter_by(test_id=test.id).count() == 1
    latest_import = (
        AuditLog.query.filter_by(action="lab.catalog.import")
        .order_by(AuditLog.created_at.desc())
        .first()
    )
    assert latest_import.after["updated"][0]["approved_version"] == 1
    assert latest_import.after["updated"][0]["working_status"] == "draft"


def test_round_trip_export_then_import_is_identical(client, ltokens):
    manager = ltokens["lab_manager"]
    data = _workbook(
        tests=[
            _clean_test("RT1"),
            _clean_test("RT2", name="Coded test", loinc_code=""),
        ],
        parameters=[
            _clean_param("RT1", "k"),
            _clean_param(
                "RT2",
                "strip",
                name="Dipstick",
                unit="",
                result_type="coded",
                decimals=0,
                coded_values="Negative:normal;Positive:abnormal",
                plausibility_low="",
                plausibility_high="",
                better_direction="none",
            ),
            _clean_param(
                "RT2",
                "alt",
                name="ALT",
                unit="U/L",
                plausibility_low="",
                plausibility_high="",
                better_direction="higher",
            ),
        ],
        ranges=[_clean_range("RT1", "k")],
        interpretations=[
            {
                "test_code": "RT1",
                "parameter_code": "k",
                "condition": "flag_k == 'high'",
                "text": "High potassium",
                "severity": "abnormal",
            }
        ],
        panels=[
            {
                "panel_code": "RPAN",
                "name": "Round trip panel",
                "department": "BIOCHEM",
                "specimen_type": "SERUM",
                "member_test_code": "RT1",
                "differential": '{"codes":["k","alt"],"total":100,"tolerance":2}',
            },
            {
                "panel_code": "RPAN",
                "name": "Round trip panel",
                "department": "BIOCHEM",
                "specimen_type": "SERUM",
                "member_test_code": "RT2",
                "differential": "",
            },
        ],
    )
    assert _upload(client, manager, "/lab/catalog/import/confirm", data).status_code == 200
    for test in LabTest.query.order_by(LabTest.code).all():
        response, _ = _call(client, manager, "post", f"/lab/tests/{test.id}/submit")
        assert response.status_code == 200, response.get_json()
        response, _ = _call(client, manager, "post", f"/lab/tests/{test.id}/approve")
        assert response.status_code == 201, response.get_json()
    panel = LabPanel.query.filter_by(code="RPAN").one()
    response, _ = _call(client, manager, "post", f"/lab/panels/{panel.id}/submit")
    assert response.status_code == 200, response.get_json()
    response, _ = _call(client, manager, "post", f"/lab/panels/{panel.id}/approve")
    assert response.status_code == 201, response.get_json()

    exported = client.get(f"{API}/lab/catalog/export?scope=approved", headers=auth(manager))
    assert exported.status_code == 200
    assert exported.data.startswith(b"PK")
    exported_sheets = read_xlsx_numbered(exported.data)
    original = {
        name: [values for _, values in exported_sheets[name]]
        for name in ("Tests", "Parameters", "Ranges", "Interpretations", "Panels")
    }
    assert AuditLog.query.filter_by(action="lab.catalog.export").count() == 1

    # Clear catalog content and import the exported workbook into the empty catalog.
    # LabCatalogVersion is append-only, so its old rows stay as history and do not
    # point at the new working-copy rows by foreign key.
    LabPanelTest.query.delete()
    LabInterpretationRule.query.delete()
    LabFormulaTestCase.query.delete()
    LabFormula.query.delete()
    LabReferenceRange.query.delete()
    LabParameter.query.delete()
    LabPanel.query.delete()
    LabTest.query.delete()
    db.session.commit()
    assert LabTest.query.count() == 0

    restored_preview = _upload(
        client, manager, "/lab/catalog/import/preview", exported.data, filename="export.xlsx"
    ).get_json()["data"]
    assert restored_preview["errors"] == []
    restored = _upload(
        client, manager, "/lab/catalog/import/confirm", exported.data, filename="export.xlsx"
    )
    assert restored.status_code == 200, restored.get_json()
    re_exported = client.get(f"{API}/lab/catalog/export?scope=drafts", headers=auth(manager))
    assert re_exported.status_code == 200
    restored_sheets = read_xlsx_numbered(re_exported.data)
    resulting = {
        name: [values for _, values in restored_sheets[name]]
        for name in ("Tests", "Parameters", "Ranges", "Interpretations", "Panels")
    }
    assert resulting == original


def test_spreadsheet_injection_cells_are_neutralized_on_export_and_text_on_import(client, ltokens):
    manager = ltokens["lab_manager"]
    dangerous = "=cmd|' /C calc'!A0"
    data = _workbook(
        tests=[_clean_test("INJ1", name=dangerous)],
        parameters=[_clean_param("INJ1", "k")],
    )
    response = _upload(client, manager, "/lab/catalog/import/confirm", data)
    assert response.status_code == 200, response.get_json()
    test = LabTest.query.filter_by(code="INJ1").one()
    # Treated as literal text, never evaluated.
    assert test.name == dangerous
    exported = client.get(f"{API}/lab/catalog/export?scope=drafts", headers=auth(manager))
    assert exported.status_code == 200
    sheets = read_xlsx_numbered(exported.data)
    rows = [values for _, values in sheets["Tests"]]
    header = rows[0]
    name_index = header.index("name")
    raw_name = rows[1][name_index]
    assert raw_name.startswith("'=")
    assert raw_name != dangerous
    # CSV export uses the same neutralization.
    exported_csv = client.get(
        f"{API}/lab/catalog/export?scope=drafts&format=csv", headers=auth(manager)
    )
    assert exported_csv.status_code == 200
    csv_sheets = read_csv_files([("catalog.csv", exported_csv.data)])
    csv_rows = [values for _, values in csv_sheets["Tests"]]
    csv_header = csv_rows[0]
    assert csv_rows[1][csv_header.index("name")].startswith("'=")


def test_formula_cells_are_treated_as_plain_text_not_evaluated(client, ltokens):
    import re
    import zipfile

    manager = ltokens["lab_manager"]
    data = write_xlsx([("Tests", _rows(HEADERS["Tests"], [_clean_test("FORM1")]))])
    with zipfile.ZipFile(io.BytesIO(data)) as package:
        files = {name: package.read(name) for name in package.namelist()}
    xml = files["xl/worksheets/sheet1.xml"].decode("utf-8")
    # Replace the name cell with a spreadsheet formula carrying a cached value.
    xml = re.sub(
        r'<c r="B2"[^>]*>.*?</c>',
        '<c r="B2"><f>1+1</f><v>999</v></c>',
        xml,
        count=1,
    )
    files["xl/worksheets/sheet1.xml"] = xml.encode("utf-8")
    patched = io.BytesIO()
    with zipfile.ZipFile(patched, "w", zipfile.ZIP_DEFLATED) as package:
        for name, content in files.items():
            package.writestr(name, content)
    response = _upload(
        client,
        manager,
        "/lab/catalog/import/confirm",
        patched.getvalue(),
        filename="formula.xlsx",
    )
    assert response.status_code == 200, response.get_json()
    test = LabTest.query.filter_by(code="FORM1").one()
    # Formula source is text; the cached 999 is never trusted/evaluated.
    assert test.name == "=1+1"


def test_csv_import_supports_set_of_files_and_sheet_column(client, ltokens):
    manager = ltokens["lab_manager"]
    sheets = [
        ("Tests", _rows(HEADERS["Tests"], [_clean_test("CSV1")])),
        ("Parameters", _rows(HEADERS["Parameters"], [_clean_param("CSV1", "k")])),
        ("Ranges", _rows(HEADERS["Ranges"], [_clean_range("CSV1", "k")])),
        ("Interpretations", _rows(HEADERS["Interpretations"], [])),
        ("Panels", _rows(HEADERS["Panels"], [])),
    ]
    combined = write_csv_sheets(sheets)
    response = _upload(
        client,
        manager,
        "/lab/catalog/import/confirm",
        combined,
        filename="catalog.csv",
    )
    assert response.status_code == 200, response.get_json()
    assert LabTest.query.filter_by(code="CSV1").count() == 1

    # A set of one CSV per sheet also works.
    files = {
        "files": [
            (
                io.BytesIO(
                    "\n".join(
                        ",".join(str(cell) for cell in row)
                        for row in _rows(HEADERS["Tests"], [_clean_test("CSV2")])
                    ).encode()
                ),
                "Tests.csv",
                "text/csv",
            ),
            (
                io.BytesIO(
                    "\n".join(
                        ",".join(str(cell) for cell in row)
                        for row in _rows(HEADERS["Parameters"], [_clean_param("CSV2", "k")])
                    ).encode()
                ),
                "Parameters.csv",
                "text/csv",
            ),
        ]
    }
    response = client.post(
        f"{API}/lab/catalog/import/confirm",
        data=files,
        content_type="multipart/form-data",
        headers=auth(manager),
    )
    assert response.status_code == 200, response.get_json()
    assert LabTest.query.filter_by(code="CSV2").count() == 1


def test_bulk_approval_skips_errors_and_approves_rest(client, ltokens):
    manager = ltokens["lab_manager"]
    ref = client.get(f"{API}/lab/reference-data", headers=auth(manager)).get_json()["data"]
    dept = next(d for d in ref["departments"] if d["code"] == "BIOCHEM")
    specimen = next(s for s in ref["specimen_types"] if s["code"] == "SERUM")

    def create(code):
        response, data = _call(
            client,
            manager,
            "post",
            "/lab/tests",
            {
                "code": code,
                "name": f"Bulk {code}",
                "department_id": dept["id"],
                "specimen_type_id": specimen["id"],
            },
        )
        assert response.status_code == 201, response.get_json()
        return data

    valid = create("BULKOK")
    invalid = create("BULKBAD")
    response, _ = _call(
        client,
        manager,
        "post",
        f"/lab/tests/{valid['id']}/parameters",
        {"code": "k", "name": "Potassium", "unit": "mmol/L"},
    )
    assert response.status_code == 201
    response, _ = _call(
        client,
        manager,
        "post",
        f"/lab/parameters/{response.get_json()['data']['id']}/ranges",
        {"low": 3.5, "high": 5.1},
    )
    assert response.status_code == 201
    response, result = _call(
        client,
        manager,
        "post",
        "/lab/catalog/bulk-approve",
        {
            "items": [
                {"kind": "test", "id": valid["id"]},
                {"kind": "test", "id": invalid["id"]},
            ]
        },
    )
    assert response.status_code == 200, response.get_json()
    assert [item["code"] for item in result["approved"]] == ["BULKOK"]
    assert result["approved"][0]["version"] == 1
    assert len(result["skipped"]) == 1
    assert result["skipped"][0]["code"] == "BULKBAD"
    assert "Add at least one parameter" in result["skipped"][0]["reason"]
    assert AuditLog.query.filter_by(action="lab.test.approve").count() == 1
    assert LabCatalogVersion.query.count() == 1

    # Needs attention filter lists invalid drafts and approved-but-unpriced tests.
    response, catalog = _call(client, manager, "get", "/lab/catalog?status=needs_attention")
    codes = {item["code"] for item in catalog["items"]}
    assert "BULKBAD" in codes and "BULKOK" in codes
    response, errors_only = _call(client, manager, "get", "/lab/catalog?status=validation_errors")
    assert {item["code"] for item in errors_only["items"]} == {"BULKBAD"}


def test_bulk_price_import_creates_effective_dated_prices_and_keeps_invoices(client, ltokens, ids):
    admin = ltokens["admin"]
    manager = ltokens["lab_manager"]
    department = Department(name="Laboratory", code="LAB", description="Lab billing")
    db.session.add(department)
    db.session.commit()

    ref = client.get(f"{API}/lab/reference-data", headers=auth(manager)).get_json()["data"]
    lab_dept = next(d for d in ref["departments"] if d["code"] == "BIOCHEM")
    specimen = next(s for s in ref["specimen_types"] if s["code"] == "SERUM")

    def make_test(code):
        response, data = _call(
            client,
            manager,
            "post",
            "/lab/tests",
            {
                "code": code,
                "name": f"Price {code}",
                "department_id": lab_dept["id"],
                "specimen_type_id": specimen["id"],
            },
        )
        assert response.status_code == 201, response.get_json()
        response, _ = _call(
            client,
            manager,
            "post",
            f"/lab/tests/{data['id']}/parameters",
            {"code": "res", "name": "Result", "result_type": "text"},
        )
        assert response.status_code == 201
        response, _ = _call(client, manager, "post", f"/lab/tests/{data['id']}/submit")
        assert response.status_code == 200
        response, _ = _call(client, manager, "post", f"/lab/tests/{data['id']}/approve")
        assert response.status_code == 201
        return data

    priced_test = make_test("PRICE1")
    other_test = make_test("PRICE2")

    # Existing billing service, with an initial price.
    response, service_data = _call(
        client,
        admin,
        "post",
        "/admin/services",
        {
            "department_id": str(department.id),
            "name": "Existing lab service",
            "code": "LAB-EXIST",
            "amount_minor": 30000,
        },
    )
    assert response.status_code == 201, response.get_json()
    service_id = service_data["id"]

    # Link a test to an existing service by code (admin only).
    response, linked = _call(
        client,
        admin,
        "put",
        f"/lab/tests/{priced_test['id']}/billing",
        {"service_code": "LAB-EXIST", "department_id": str(department.id)},
    )
    assert response.status_code == 200, response.get_json()
    assert linked["billing_service"]["code"] == "LAB-EXIST"

    # A finalized lab order invoice records the old price.
    _, visit = create_visit_flow(client, ltokens, ids)
    response, order = _call(
        client,
        ltokens["doctor"],
        "post",
        "/lab/orders",
        {
            "visit_id": visit["id"],
            "items": [{"kind": "test", "id": priced_test["id"]}],
        },
    )
    assert response.status_code == 201, response.get_json()
    response, signed = _call(client, ltokens["doctor"], "post", f"/lab/orders/{order['id']}/sign")
    assert response.status_code == 200, response.get_json()
    invoice_id = signed["invoice"]["id"]
    before_invoice = db.session.get(Invoice, __import__("uuid").UUID(invoice_id))
    assert before_invoice.total_minor == 30000
    line = before_invoice.lines[0]
    assert line.unit_price_minor == 30000

    price_file = write_xlsx(
        [
            (
                "Prices",
                _rows(
                    PRICE_HEADERS,
                    [
                        {
                            "code": "PRICE1",
                            "billing_service_name": "Existing lab service",
                            "department": "LAB",
                            "price": "350.00",
                        },
                        {
                            "code": "PRICE2",
                            "billing_service_name": "New lab service",
                            "department": "",
                            "price": "250.50",
                        },
                    ],
                ),
            ),
        ]
    )
    preview = _upload(client, admin, "/lab/catalog/prices/import/preview", price_file)
    assert preview.status_code == 200, preview.get_json()
    report = preview.get_json()["data"]
    assert report["errors"] == []
    assert report["counts"]["new"] == 1 and report["counts"]["changed"] == 1
    response = _upload(client, admin, "/lab/catalog/prices/import/confirm", price_file)
    assert response.status_code == 200, response.get_json()
    applied = response.get_json()["data"]["applied"]
    assert len(applied["created_prices"]) == 2
    assert len(applied["created_services"]) == 1
    assert applied["created_services"][0]["name"] == "New lab service"

    db.session.expire_all()
    service = db.session.get(Service, __import__("uuid").UUID(service_id))
    prices = (
        ServicePrice.query.filter_by(service_id=service.id)
        .order_by(ServicePrice.effective_from)
        .all()
    )
    assert len(prices) == 2
    assert prices[0].amount_minor == 30000 and prices[0].effective_to is not None
    assert prices[1].amount_minor == 35000 and prices[1].effective_to is None
    new_service = Service.query.filter_by(name="New lab service").one()
    assert new_service.department_id == department.id
    new_price = ServicePrice.query.filter_by(service_id=new_service.id).one()
    assert new_price.amount_minor == 25050
    assert (
        db.session.get(LabTest, __import__("uuid").UUID(other_test["id"])).service_id
        == new_service.id
    )
    assert (
        db.session.get(LabTest, __import__("uuid").UUID(priced_test["id"])).service_id == service.id
    )

    db.session.expire_all()
    after_invoice = db.session.get(Invoice, before_invoice.id)
    assert after_invoice.total_minor == 30000
    assert after_invoice.lines[0].unit_price_minor == 30000
    audit = AuditLog.query.filter_by(action="lab.catalog.price_import").one()
    assert audit.after["sha256"] == hashlib.sha256(price_file).hexdigest()
    assert audit.actor_user_id == ids["admin_id"]

    # Second import is idempotent.
    again = _upload(client, admin, "/lab/catalog/prices/import/confirm", price_file)
    assert again.status_code == 200, again.get_json()
    assert again.get_json()["data"]["counts"]["changed"] == 0
    assert ServicePrice.query.filter_by(service_id=service.id).count() == 2

    # Invalid rows report sheet/row/column errors.
    bad = write_xlsx(
        [
            (
                "Prices",
                _rows(
                    PRICE_HEADERS,
                    [
                        {
                            "code": "MISSING",
                            "billing_service_name": "X",
                            "department": "",
                            "price": "100",
                        }
                    ],
                ),
            )
        ]
    )
    bad_preview = _upload(client, admin, "/lab/catalog/prices/import/preview", bad)
    assert bad_preview.status_code == 200
    bad_errors = bad_preview.get_json()["data"]["errors"]
    assert any(
        item["sheet"] == "Prices" and item["row"] == 2 and item["column"] == "code"
        for item in bad_errors
    )


def test_bulk_endpoint_authorization(client, ltokens):
    endpoints = [
        ("get", "/lab/catalog/template", ["lab_manager"]),
        ("post", "/lab/catalog/import/preview", ["lab_manager"]),
        ("post", "/lab/catalog/import/confirm", ["lab_manager"]),
        ("get", "/lab/catalog/export", ["lab_manager", "admin"]),
        ("post", "/lab/catalog/bulk-approve", ["lab_manager"]),
        ("get", "/lab/catalog/prices/template", ["admin"]),
        ("post", "/lab/catalog/prices/import/preview", ["admin"]),
        ("post", "/lab/catalog/prices/import/confirm", ["admin"]),
    ]
    roles = [
        "lab_manager",
        "admin",
        "senior",
        "technician",
        "doctor",
        "reception",
        "cashier",
        "patient",
    ]
    for method, url, allowed in endpoints:
        for role in roles:
            response = getattr(client, method)(
                f"{API}{url}",
                data={},
                headers=auth(ltokens[role]),
                content_type="multipart/form-data",
            )
            if role in allowed:
                assert response.status_code != 403, (method, url, role, response.status_code)
            else:
                assert response.status_code == 403, (method, url, role, response.status_code)
            db.session.rollback()
        anonymous = getattr(client, method)(f"{API}{url}", data={})
        assert anonymous.status_code == 401, (method, url, anonymous.status_code)


def test_large_file_500_tests_imports_in_reasonable_time(client, ltokens):
    manager = ltokens["lab_manager"]
    tests = [_clean_test(f"BIG{i:03d}", name=f"Bulk test {i}") for i in range(500)]
    parameters = [
        _clean_param(
            f"BIG{i:03d}",
            "res",
            name="Result",
            result_type="text",
            unit="",
            plausibility_low="",
            plausibility_high="",
            better_direction="none",
        )
        for i in range(500)
    ]
    data = _workbook(tests=tests, parameters=parameters)
    started = time.monotonic()
    response = _upload(
        client, manager, "/lab/catalog/import/confirm", data, filename="bulk500.xlsx"
    )
    elapsed = time.monotonic() - started
    assert response.status_code == 200, response.get_json()
    result = response.get_json()["data"]
    assert result["counts"]["errors"] == 0
    assert len(result["applied"]["created"]) == 500
    assert LabTest.query.count() == 500
    assert LabParameter.query.count() == 500
    assert elapsed < 30, f"500-test import took {elapsed:.1f}s"


def test_catalog_bulk_migration_columns_round_trip(tmp_path):
    from app import create_app
    from app.config import TestConfig

    path = tmp_path / "mediflow.db"

    class MigrationConfig(TestConfig):
        SQLALCHEMY_DATABASE_URI = f"sqlite+pysqlite:///{path}"

    runner = create_app(MigrationConfig).test_cli_runner()
    up = runner.invoke(args=["db", "upgrade"])
    assert up.exit_code == 0, up.output
    import sqlalchemy as sa

    engine = sa.create_engine(f"sqlite+pysqlite:///{path}")

    def columns(table):
        return {column["name"] for column in sa.inspect(engine).get_columns(table)}

    assert "display_order" in columns("lab_tests")
    assert {"display_order", "specimen_type_id", "differential"} <= columns("lab_panels")
    assert "better_direction" in columns("lab_parameters")
    with engine.connect() as connection:
        assert (
            connection.execute(sa.text("SELECT version_num FROM alembic_version")).scalar()
            == "0022_covering_doctor_escalation"
        )
    down = runner.invoke(args=["db", "downgrade", "0020_panel_superseded"])
    assert down.exit_code == 0, down.output
    assert "display_order" not in columns("lab_tests")
    assert "better_direction" not in columns("lab_parameters")
    again = runner.invoke(args=["db", "upgrade"])
    assert again.exit_code == 0, again.output
    assert "better_direction" in columns("lab_parameters")
