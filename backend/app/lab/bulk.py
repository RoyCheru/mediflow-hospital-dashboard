"""Lab catalog bulk import, export, review and price linking.

The import is a plan-first workflow: ``build_catalog_plan`` validates every
row against the same server rules used by the editor and returns errors,
warnings and counts without writing anything. ``apply_catalog_plan`` writes
new/changed items as drafts (never touching approved snapshots) and records
one audit entry with file name, SHA-256, actor, counts and created drafts.
"""

from __future__ import annotations

import hashlib
import json
import math
import re
from collections import defaultdict
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from types import SimpleNamespace

from app.common.audit import record_audit
from app.common.base import utcnow
from app.common.errors import ApiError, unprocessable
from app.extensions import db
from app.lab import engine
from app.lab import service as catalog_service
from app.lab.models import (
    LabDepartment,
    LabInterpretationRule,
    LabPanel,
    LabPanelTest,
    LabParameter,
    LabReferenceRange,
    LabSpecimenType,
    LabTest,
    LabUnit,
    LoincStatus,
    ResultType,
    WorkflowStatus,
)
from app.lab.spreadsheet import (
    SpreadsheetError,
    clean_import_text,
    read_csv_files,
    read_xlsx_numbered,
    write_csv_sheets,
    write_xlsx,
)
from app.scheduling.models import Department, Service, ServicePrice
from app.scheduling.service import current_price

MAX_IMPORT_BYTES = 5 * 1024 * 1024
MAX_ROWS_PER_SHEET = 6000
MAX_TOTAL_ROWS = 20000
XLSX_TYPES = {
    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    "application/zip",
    "application/x-zip-compressed",
    "application/octet-stream",
}
CSV_TYPES = {
    "text/csv",
    "application/csv",
    "text/plain",
    "text/x-csv",
    "application/octet-stream",
}

SHEETS = ("Tests", "Parameters", "Ranges", "Interpretations", "Panels")
HEADERS = {
    "Tests": [
        "code",
        "name",
        "department",
        "specimen_type",
        "tat_routine_minutes",
        "tat_stat_minutes",
        "loinc_code",
        "sensitive",
        "display_order",
        "active",
    ],
    "Parameters": [
        "test_code",
        "parameter_code",
        "name",
        "unit",
        "result_type",
        "decimals",
        "coded_values",
        "delta_mode",
        "delta_value",
        "delta_window_hours",
        "plausibility_low",
        "plausibility_high",
        "better_direction",
        "display_order",
    ],
    "Ranges": [
        "test_code",
        "parameter_code",
        "sex",
        "age_from",
        "age_to",
        "age_unit",
        "condition",
        "low",
        "high",
        "critical_low",
        "critical_high",
        "source_note",
    ],
    "Interpretations": [
        "test_code",
        "parameter_code",
        "condition",
        "text",
        "severity",
    ],
    "Panels": [
        "panel_code",
        "name",
        "department",
        "specimen_type",
        "member_test_code",
        "differential",
    ],
}
PRICE_HEADERS = ["code", "billing_service_name", "department", "price"]
ALIASES = {
    "Tests": {
        "test_code": "code",
        "department_code": "department",
        "department_name": "department",
        "specimen_type_code": "specimen_type",
        "specimen_type_name": "specimen_type",
        "turnaround_routine": "tat_routine_minutes",
        "turnaround_routine_minutes": "tat_routine_minutes",
        "routine_minutes": "tat_routine_minutes",
        "turnaround_stat": "tat_stat_minutes",
        "turnaround_stat_minutes": "tat_stat_minutes",
        "stat_minutes": "tat_stat_minutes",
        "loinc": "loinc_code",
        "is_sensitive": "sensitive",
        "is_active": "active",
    },
    "Parameters": {
        "parameter": "parameter_code",
        "code": "parameter_code",
        "result": "result_type",
        "value_set": "coded_values",
        "better": "better_direction",
        "delta_window": "delta_window_hours",
        "plausibility_low_value": "plausibility_low",
        "plausibility_high_value": "plausibility_high",
    },
    "Ranges": {
        "parameter": "parameter_code",
        "age_low_value": "age_from",
        "age_high_value": "age_to",
        "age_low": "age_from",
        "age_high": "age_to",
        "critical_low_value": "critical_low",
        "critical_high_value": "critical_high",
    },
    "Interpretations": {
        "expression": "condition",
        "condition_expression": "condition",
        "rule": "condition",
        "parameter": "parameter_code",
    },
    "Panels": {
        "code": "panel_code",
        "test_code": "member_test_code",
        "member_test_codes": "member_test_code",
        "member": "member_test_code",
        "differential_total_rule": "differential",
        "differential_rule": "differential",
    },
}
LOINC_RE = re.compile(r"^\d{1,7}-\d$")


class ImportLimitError(Exception):
    pass


def _err(sheet, row, column, message):
    return {"sheet": sheet, "row": row, "column": column, "message": message}


def _norm_header(value):
    return re.sub(r"[^a-z0-9]+", "_", str(value or "").strip().lower()).strip("_")


def _hash_and_name(files):
    digest = hashlib.sha256()
    if len(files) == 1:
        digest.update(files[0][2])
        name = files[0][0]
    else:
        for filename, _, data in files:
            digest.update(filename.encode("utf-8"))
            digest.update(b"\0")
            digest.update(data)
            digest.update(b"\0")
        name = ", ".join(filename for filename, _, _ in files)
    return name, digest.hexdigest()


def _load_uploads_to_numbered_sheets(files):
    """Validate extension/size/content type and read xlsx or csv files."""
    if not files:
        raise unprocessable("Upload a .xlsx or .csv file")
    total = 0
    xlsx_files = []
    csv_files = []
    for filename, content_type, data in files:
        lower = (filename or "").lower()
        if not (lower.endswith(".xlsx") or lower.endswith(".csv")):
            raise unprocessable(
                "Only .xlsx and .csv files are accepted",
                {"file": ["Unsupported file extension"]},
            )
        if len(data) == 0:
            raise unprocessable("The uploaded file is empty", {"file": ["Empty file"]})
        total += len(data)
        if total > MAX_IMPORT_BYTES:
            raise ApiError(
                413,
                "IMPORT_TOO_LARGE",
                f"The import file exceeds the {MAX_IMPORT_BYTES // (1024 * 1024)} MB limit",
            )
        mime = (content_type or "").split(";")[0].strip().lower()
        if lower.endswith(".xlsx"):
            if mime and mime not in XLSX_TYPES:
                raise unprocessable(
                    "Unexpected content type for an .xlsx file",
                    {"file": ["Use an Excel .xlsx workbook"]},
                )
            xlsx_files.append((filename, data))
        else:
            if mime and mime not in CSV_TYPES:
                raise unprocessable(
                    "Unexpected content type for a .csv file",
                    {"file": ["Use a UTF-8 CSV file"]},
                )
            csv_files.append((filename, data))
    if xlsx_files and csv_files:
        raise unprocessable("Upload one .xlsx workbook or a set of .csv files")
    try:
        if xlsx_files:
            if len(xlsx_files) != 1:
                raise unprocessable("Upload one .xlsx workbook at a time")
            return read_xlsx_numbered(xlsx_files[0][1])
        return read_csv_files(csv_files)
    except SpreadsheetError as exc:
        raise unprocessable(str(exc), {"file": [str(exc)]}) from exc


def _sheet_rows(numbered_sheets, canonical, errors):
    raw = None
    for name, rows in numbered_sheets.items():
        if name.strip().lower() == canonical.lower():
            raw = rows
            break
    if not raw:
        return []
    header_row, header_values = raw[0]
    normalized = [_norm_header(value) for value in header_values]
    aliases = ALIASES.get(canonical, {})
    column_map = {}
    for index, header in enumerate(normalized):
        field = aliases.get(header, header)
        if field in HEADERS[canonical] and field not in column_map:
            column_map[field] = index
    missing = [field for field in HEADERS[canonical] if field not in column_map]
    if missing:
        for field in missing:
            errors.append(_err(canonical, header_row, field, "Missing required column"))
        return []
    if canonical == "Parameters":
        for raw_header, normal in zip(header_values, normalized, strict=False):
            if normal in ("formula", "expression", "formula_expression"):
                errors.append(
                    _err(
                        canonical,
                        header_row,
                        raw_header or normal,
                        "Formulas are not accepted in the sheet; "
                        "configure calculated parameters in the editor",
                    )
                )
    rows = []
    for row_number, values in raw[1:]:
        if not any(str(cell).strip() for cell in values):
            continue
        if len(rows) >= MAX_ROWS_PER_SHEET:
            raise ImportLimitError(f"Sheet {canonical} exceeds the {MAX_ROWS_PER_SHEET} row limit")
        row = {"_row": row_number}
        for field in HEADERS[canonical]:
            index = column_map[field]
            cell = values[index] if index < len(values) else ""
            row[field] = clean_import_text(cell)
        rows.append(row)
    return rows


def _parse_rows(numbered_sheets, errors):
    result = {}
    total = 0
    for canonical in SHEETS:
        rows = _sheet_rows(numbered_sheets, canonical, errors)
        total += len(rows)
        if total > MAX_TOTAL_ROWS:
            raise ImportLimitError(f"The import exceeds the {MAX_TOTAL_ROWS} total row limit")
        result[canonical] = rows
    return result


def _float_cell(value, field):
    text = (value or "").strip()
    if text == "":
        return None
    try:
        number = float(text)
    except ValueError as exc:
        raise ValueError(f"{field} must be a number") from exc
    if not math.isfinite(number):
        raise ValueError(f"{field} must be a finite number")
    return number


def _int_cell(value, field, minimum=None, maximum=None):
    text = (value or "").strip()
    if text == "":
        return None
    try:
        if any(char in text.lower() for char in ".e"):
            raise ValueError
        number = int(text)
    except ValueError as exc:
        raise ValueError(f"{field} must be a whole number") from exc
    if minimum is not None and number < minimum:
        raise ValueError(f"{field} must be {minimum} or more")
    if maximum is not None and number > maximum:
        raise ValueError(f"{field} must be {maximum} or less")
    return number


def _bool_cell(value, field):
    text = (value or "").strip().lower()
    if text in ("yes", "true", "1", "y"):
        return True
    if text in ("no", "false", "0", "n"):
        return False
    raise ValueError(f"{field} must be yes or no")


def parse_coded_values(text):
    if not text:
        return None
    raw = text.strip()
    if raw.startswith("[") or raw.startswith("{"):
        try:
            data = json.loads(raw)
        except json.JSONDecodeError as exc:
            raise ValueError("coded_values is not valid JSON or value:normal pairs") from exc
        if isinstance(data, dict):
            data = [{"value": key, "normal": value} for key, value in data.items()]
        if not isinstance(data, list):
            raise ValueError("coded_values must list values")
        result = []
        for item in data:
            if not isinstance(item, dict) or not str(item.get("value") or "").strip():
                raise ValueError("Each coded value needs a value")
            normal = item.get("normal")
            if not isinstance(normal, bool):
                raise ValueError("Each coded value needs normal true/false")
            result.append({"value": str(item["value"]).strip(), "normal": normal})
        if not result:
            raise ValueError("List at least one coded value")
        return result
    result = []
    for part in re.split(r"[;\n]+", raw):
        part = part.strip()
        if not part:
            continue
        if ":" in part:
            value, flag = part.split(":", 1)
        elif "=" in part:
            value, flag = part.split("=", 1)
        else:
            raise ValueError("Use value:normal;value:abnormal for coded values")
        value, flag = value.strip(), flag.strip().lower()
        if not value:
            raise ValueError("Each coded value needs a value")
        if flag in ("normal", "true", "yes", "y", "1"):
            normal = True
        elif flag in ("abnormal", "false", "no", "n", "0"):
            normal = False
        else:
            raise ValueError("Coded value flag must be normal or abnormal")
        result.append({"value": value, "normal": normal})
    if not result:
        raise ValueError("List at least one coded value")
    return result


def _format_coded_values(value_set):
    if not value_set:
        return ""
    return ";".join(
        f"{item.get('value', '')}:{'normal' if item.get('normal') else 'abnormal'}"
        for item in value_set
    )


def parse_differential_text(text):
    if not text:
        return None
    raw = text.strip()
    if not raw:
        return None
    if raw.startswith("{"):
        try:
            value = json.loads(raw)
        except json.JSONDecodeError as exc:
            raise ValueError("differential is not valid JSON") from exc
    else:
        value = {}
        for part in re.split(r"[;,]+", raw):
            part = part.strip()
            if not part:
                continue
            if "=" not in part:
                raise ValueError("Use a JSON rule or total=100;tolerance=2;codes=a,b")
            key, item = part.split("=", 1)
            key = key.strip().lower()
            item = item.strip()
            if key == "codes":
                value["codes"] = [code.strip() for code in item.split("|") if code.strip()]
            elif key in ("total", "tolerance"):
                try:
                    value[key] = float(item)
                except ValueError as exc:
                    raise ValueError(f"differential {key} must be a number") from exc
        if "codes" not in value:
            raise ValueError("differential needs codes")
    return catalog_service._differential_shape(value)


def format_differential(value):
    if not value:
        return ""
    return json.dumps(value, sort_keys=True, ensure_ascii=False)


def _department_maps():
    by_code = {}
    by_name = {}
    for row in LabDepartment.query.all():
        by_code[row.code.lower()] = row
        by_name[row.name.lower()] = row
    return by_code, by_name


def _specimen_maps():
    by_code = {}
    by_name = {}
    for row in LabSpecimenType.query.all():
        by_code[row.code.lower()] = row
        by_name[row.name.lower()] = row
    return by_code, by_name


def _lookup(maps, value, active_only=True):
    by_code, by_name = maps
    text = (value or "").strip().lower()
    if not text:
        return None
    row = by_code.get(text) or by_name.get(text)
    if row is not None and active_only and not row.is_active:
        return None
    return row


def _active_unit_map():
    return {unit.code: unit for unit in LabUnit.query.filter_by(is_active=True).all()}


def _model_param_equal(existing, fields):
    for key in (
        "name",
        "unit",
        "decimals",
        "display_order",
        "result_type",
        "value_set",
        "plausibility_low",
        "plausibility_high",
        "delta_mode",
        "delta_value",
        "delta_window_hours",
        "better_direction",
    ):
        current = getattr(existing, key, None)
        wanted = fields.get(key)
        if key == "better_direction":
            current = current or "none"
            wanted = wanted or "none"
        if current != wanted:
            return False
    return True


def _model_range_equal(existing, fields):
    for key in (
        "sex",
        "age_unit",
        "age_low_value",
        "age_high_value",
        "age_low_days",
        "age_high_days",
        "condition",
        "low",
        "high",
        "critical_low",
        "critical_high",
        "source_note",
    ):
        if getattr(existing, key, None) != fields.get(key):
            return False
    return True


def _model_rule_equal(existing, fields):
    return (
        existing.condition == fields["condition"]
        and existing.text == fields["text"]
        and existing.severity == fields["severity"]
    )


def _range_object(row, fields):
    return SimpleNamespace(
        sex=fields["sex"],
        age_unit=fields["age_unit"],
        age_low_value=fields["age_low_value"],
        age_high_value=fields["age_high_value"],
        age_low_days=fields["age_low_days"],
        age_high_days=fields["age_high_days"],
        condition=fields["condition"],
        row=row.get("_row"),
        imported=True,
        is_active=True,
    )


def build_catalog_plan(numbered_sheets, *, file_name, sha256):
    errors = []
    warnings = []
    rows = _parse_rows(numbered_sheets, errors)
    departments = _department_maps()
    specimens = _specimen_maps()
    units = _active_unit_map()
    existing_tests = {test.code: test for test in LabTest.query.all()}
    existing_panels = {panel.code: panel for panel in LabPanel.query.all()}
    existing_params = {(param.test_id, param.code): param for param in LabParameter.query.all()}
    existing_ranges = defaultdict(list)
    for range_ in LabReferenceRange.query.all():
        existing_ranges[range_.parameter_id].append(range_)
    existing_rules = defaultdict(list)
    for rule in LabInterpretationRule.query.order_by(LabInterpretationRule.rule_order).all():
        owner = ("test", rule.test_id) if rule.test_id else ("panel", rule.panel_id)
        existing_rules[owner].append(rule)

    sheet_counts = {
        name: {"new": 0, "changed": 0, "unchanged": 0, "errors": 0, "warnings": 0}
        for name in SHEETS
    }
    changes = []

    def add_error(sheet, row, column, message):
        errors.append(_err(sheet, row, column, message))
        sheet_counts[sheet]["errors"] += 1

    def add_warning(sheet, row, column, message):
        warnings.append(_err(sheet, row, column, message))
        sheet_counts[sheet]["warnings"] += 1

    # Parse Tests rows.
    test_defs = {}
    invalid_test_codes = set()
    raw_test_codes = {row["code"] for row in rows["Tests"] if row.get("code")}
    raw_panel_codes = {row["panel_code"] for row in rows["Panels"] if row.get("panel_code")}
    invalid_panel_codes = set()
    for row in rows["Tests"]:
        row_number = row["_row"]
        code = row["code"]
        try:
            if not code:
                raise ValueError("Test code is required")
            if len(code) > 40:
                raise ValueError("Test code must be 40 characters or less")
            if code in raw_panel_codes or code in existing_panels:
                raise ValueError("This code is already used by a lab panel")
            if code in test_defs:
                raise ValueError("Duplicate test code in this sheet")
            name = row["name"]
            if not name:
                raise ValueError("Name is required")
            department = _lookup(departments, row["department"])
            if department is None:
                add_error("Tests", row_number, "department", "Unknown department")
                invalid_test_codes.add(code)
                continue
            specimen = _lookup(specimens, row["specimen_type"])
            if specimen is None:
                add_error("Tests", row_number, "specimen_type", "Unknown specimen type")
                invalid_test_codes.add(code)
                continue
            tat_routine = _int_cell(row["tat_routine_minutes"], "tat_routine_minutes", 1, 86400)
            tat_stat = _int_cell(row["tat_stat_minutes"], "tat_stat_minutes", 1, 86400)
            loinc_code = row["loinc_code"].strip() or None
            if loinc_code and not LOINC_RE.match(loinc_code):
                raise ValueError("loinc_code must have LOINC format, for example 2823-3")
            sensitive_given = bool(row["sensitive"].strip())
            sensitive = _bool_cell(row["sensitive"], "sensitive") if sensitive_given else None
            active_given = bool(row["active"].strip())
            active = _bool_cell(row["active"], "active") if active_given else None
            display_order = _int_cell(row["display_order"], "display_order", 0, 100000)
            if display_order is None:
                display_order = 0
        except ValueError as exc:
            message = str(exc)
            column = "code"
            for candidate in (
                "department",
                "specimen_type",
                "tat_routine_minutes",
                "tat_stat_minutes",
                "loinc_code",
                "sensitive",
                "active",
                "display_order",
                "name",
            ):
                if candidate in message:
                    column = candidate
                    break
            add_error("Tests", row_number, column, message)
            if code and code not in test_defs:
                invalid_test_codes.add(code)
            continue
        existing = existing_tests.get(code)
        fields = {
            "code": code,
            "name": name,
            "department_id": department.id,
            "specimen_type_id": specimen.id,
            "tat_routine_minutes": tat_routine,
            "tat_stat_minutes": tat_stat,
            "display_order": display_order,
            "loinc_code": loinc_code,
            "sensitive": sensitive
            if sensitive is not None
            else (existing.is_sensitive if existing else False),
            "is_active": active
            if active is not None
            else (existing.is_active if existing else True),
        }
        fields["loinc_given"] = bool(loinc_code)
        fields["sensitive_given"] = sensitive_given
        fields["active_given"] = active_given
        if existing is not None:
            changed = (
                existing.name != name
                or existing.department_id != department.id
                or existing.specimen_type_id != specimen.id
                or existing.tat_routine_minutes != tat_routine
                or existing.tat_stat_minutes != tat_stat
                or (existing.display_order or 0) != display_order
                or (bool(loinc_code) and existing.loinc_code != loinc_code)
                or (sensitive_given and existing.is_sensitive != sensitive)
                or (active_given and existing.is_active != active)
            )
            action = "changed" if changed else "unchanged"
        else:
            changed = True
            action = "new"
        test_defs[code] = {
            "code": code,
            "row": row_number,
            "fields": fields,
            "existing": existing,
            "fields_changed": changed,
            "params": [],
            "ranges": defaultdict(list),
            "rules": [],
            "new": existing is None,
        }
        sheet_counts["Tests"][action] += 1
        changes.append(
            {"sheet": "Tests", "row": row_number, "kind": "test", "code": code, "action": action}
        )

    # Parse Parameters rows.
    param_defs = {}
    invalid_param_pairs = set()
    param_index_by_test = defaultdict(int)
    for row in rows["Parameters"]:
        row_number = row["_row"]
        test_code = row["test_code"]
        param_code = row["parameter_code"]
        try:
            if not test_code:
                raise ValueError("test_code is required")
            if not param_code:
                raise ValueError("parameter_code is required")
            if test_code in invalid_test_codes:
                add_error(
                    "Parameters", row_number, "test_code", "The Tests row for this code has errors"
                )
                invalid_param_pairs.add((test_code, param_code))
                continue
            test_def = test_defs.get(test_code)
            existing_test = existing_tests.get(test_code)
            if test_def is None and existing_test is None:
                add_error("Parameters", row_number, "test_code", "Unknown test code")
                invalid_param_pairs.add((test_code, param_code))
                continue
            if (
                not param_code.isidentifier()
                or param_code.startswith("_")
                or param_code in catalog_service.CONTEXT_NAMES
            ):
                raise ValueError("parameter_code must be a formula variable name")
            if len(param_code) > 40:
                raise ValueError("parameter_code must be 40 characters or less")
            if (test_code, param_code) in param_defs:
                add_error(
                    "Parameters",
                    row_number,
                    "parameter_code",
                    "Duplicate parameter code for this test",
                )
                invalid_param_pairs.add((test_code, param_code))
                continue
            name = row["name"]
            if not name:
                raise ValueError("name is required")
            unit = row["unit"].strip() or None
            if unit is not None and unit not in units:
                add_error(
                    "Parameters",
                    row_number,
                    "unit",
                    f"Unit '{unit}' is not in the managed unit list",
                )
                invalid_param_pairs.add((test_code, param_code))
                continue
            result_type = row["result_type"].strip().lower() or ResultType.NUMERIC
            if result_type not in ResultType.ALL:
                raise ValueError(
                    "result_type must be numeric, coded, semi_quantitative, "
                    "titre, text or calculated"
                )
            decimals = _int_cell(row["decimals"], "decimals", 0, 6)
            if decimals is None:
                decimals = 1
            value_set = None
            if result_type in (ResultType.CODED, ResultType.SEMI_QUANTITATIVE, ResultType.TITRE):
                value_set = parse_coded_values(row["coded_values"])
                if not value_set:
                    add_error(
                        "Parameters",
                        row_number,
                        "coded_values",
                        "Coded values are required for this result type",
                    )
                    invalid_param_pairs.add((test_code, param_code))
                    continue
            elif row["coded_values"].strip():
                raise ValueError("coded_values only apply to coded or semi-quantitative results")
            delta_mode = row["delta_mode"].strip().lower() or None
            if delta_mode == "none":
                delta_mode = None
            if delta_mode is not None and delta_mode not in catalog_service.DELTA_MODES:
                raise ValueError("delta_mode must be blank, percent or absolute")
            delta_value = _float_cell(row["delta_value"], "delta_value")
            delta_window = _int_cell(row["delta_window_hours"], "delta_window_hours", 1, 24 * 365)
            if delta_mode:
                if delta_value is None or delta_value <= 0:
                    add_error(
                        "Parameters",
                        row_number,
                        "delta_value",
                        "A delta check needs a value above 0",
                    )
                    invalid_param_pairs.add((test_code, param_code))
                    continue
                if delta_window is None:
                    add_error(
                        "Parameters",
                        row_number,
                        "delta_window_hours",
                        "A delta check needs a window in hours",
                    )
                    invalid_param_pairs.add((test_code, param_code))
                    continue
            elif delta_value is not None or delta_window is not None:
                add_error(
                    "Parameters",
                    row_number,
                    "delta_mode",
                    "Set delta_mode (percent or absolute) with delta_value and delta_window_hours",
                )
                invalid_param_pairs.add((test_code, param_code))
                continue
            plausibility_low = _float_cell(row["plausibility_low"], "plausibility_low")
            plausibility_high = _float_cell(row["plausibility_high"], "plausibility_high")
            if (
                plausibility_low is not None
                and plausibility_high is not None
                and plausibility_low >= plausibility_high
            ):
                add_error(
                    "Parameters",
                    row_number,
                    "plausibility_low",
                    "plausibility_low must be below plausibility_high",
                )
                invalid_param_pairs.add((test_code, param_code))
                continue
            better_direction = row["better_direction"].strip().lower() or "none"
            if better_direction not in ("none", "lower", "higher", "band"):
                raise ValueError("better_direction must be none, lower, higher or band")
            display_order = _int_cell(row["display_order"], "display_order", 0, 100000)
            param_index_by_test[test_code] += 1
            if display_order is None:
                display_order = param_index_by_test[test_code] * 10
        except ValueError as exc:
            message = str(exc)
            column = "parameter_code"
            for candidate in HEADERS["Parameters"]:
                if candidate in message:
                    column = candidate
                    break
            add_error("Parameters", row_number, column, message)
            invalid_param_pairs.add((test_code, param_code))
            continue

        test_id = (
            test_def["existing"].id
            if test_def and test_def["existing"]
            else (existing_test.id if existing_test else None)
        )
        existing_param = existing_params.get((test_id, param_code)) if test_id is not None else None
        fields = {
            "code": param_code,
            "name": name,
            "unit": unit,
            "decimals": decimals,
            "display_order": display_order,
            "result_type": result_type,
            "value_set": value_set,
            "plausibility_low": plausibility_low,
            "plausibility_high": plausibility_high,
            "delta_mode": delta_mode,
            "delta_value": delta_value,
            "delta_window_hours": delta_window,
            "better_direction": better_direction,
        }
        is_new_test = test_def is not None and test_def["new"]
        if existing_param is not None:
            changed = not _model_param_equal(existing_param, fields)
            action = "changed" if changed else "unchanged"
        else:
            changed = True
            action = "new"
        if result_type == ResultType.CALCULATED and (
            existing_param is None or existing_param.formula is None
        ):
            add_warning(
                "Parameters",
                row_number,
                "result_type",
                "Calculated parameter imported as a placeholder: "
                "configure its formula in the editor",
            )
        param_def = {
            "test_code": test_code,
            "row": row_number,
            "fields": fields,
            "existing": existing_param,
            "changed": changed,
            "new": existing_param is None,
            "action": "new" if is_new_test else action,
        }
        param_defs[(test_code, param_code)] = param_def
        if test_def is not None:
            test_def["params"].append(param_def)
        else:
            # Existing test not mentioned in the Tests sheet: create a wrapper for apply.
            test_defs[test_code] = {
                "code": test_code,
                "row": None,
                "fields": None,
                "existing": existing_test,
                "fields_changed": False,
                "params": [],
                "ranges": defaultdict(list),
                "rules": [],
                "new": False,
            }
            test_def = test_defs[test_code]
            test_def["params"].append(param_def)
        sheet_counts["Parameters"][param_def["action"]] += 1
        changes.append(
            {
                "sheet": "Parameters",
                "row": row_number,
                "kind": "parameter",
                "code": f"{test_code}.{param_code}",
                "action": param_def["action"],
            }
        )

    # Existing parameters for tests not in the file are available by lookup.
    def parameter_existing(test_code, param_code):
        test_def = test_defs.get(test_code)
        test = test_def["existing"] if test_def else existing_tests.get(test_code)
        if test is None:
            return None
        return existing_params.get((test.id, param_code))

    def parameter_plausibility(test_code, param_code):
        param_def = param_defs.get((test_code, param_code))
        if param_def is not None:
            return param_def["fields"]["plausibility_low"], param_def["fields"]["plausibility_high"]
        existing = parameter_existing(test_code, param_code)
        if existing is not None:
            return existing.plausibility_low, existing.plausibility_high
        return None, None

    # Parse Ranges rows.
    range_keys = set()
    touched_range_params = set()
    for row in rows["Ranges"]:
        row_number = row["_row"]
        test_code = row["test_code"]
        param_code = row["parameter_code"]
        try:
            if not test_code or not param_code:
                raise ValueError("test_code and parameter_code are required")
            if (test_code, param_code) in invalid_param_pairs:
                add_error("Ranges", row_number, "parameter_code", "The Parameters row has errors")
                continue
            if (test_code, param_code) not in param_defs and parameter_existing(
                test_code, param_code
            ) is None:
                add_error("Ranges", row_number, "parameter_code", "Unknown parameter")
                continue
            sex = row["sex"].strip().lower() or "any"
            if sex not in catalog_service.SEX:
                raise ValueError("sex must be any, male or female")
            age_unit = row["age_unit"].strip().lower() or "years"
            if age_unit not in catalog_service.AGE_UNITS:
                raise ValueError("age_unit must be days, months or years")
            age_from = _int_cell(row["age_from"], "age_from", 0, 2000)
            if age_from is None:
                age_from = 0
            age_to = _int_cell(row["age_to"], "age_to", 1, 2000)
            if age_to is not None and age_to <= age_from:
                raise ValueError("age_to must be above age_from")
            condition = row["condition"].strip().lower() or None
            if condition not in (None, "pregnant"):
                raise ValueError("condition must be blank or pregnant")
            low = _float_cell(row["low"], "low")
            high = _float_cell(row["high"], "high")
            critical_low = _float_cell(row["critical_low"], "critical_low")
            critical_high = _float_cell(row["critical_high"], "critical_high")
            if low is not None and high is not None and low >= high:
                add_error("Ranges", row_number, "low", "low must be below high")
                continue
            if critical_low is not None and low is not None and critical_low >= low:
                add_error("Ranges", row_number, "critical_low", "critical_low must be below low")
                continue
            if critical_high is not None and high is not None and critical_high <= high:
                add_error("Ranges", row_number, "critical_high", "critical_high must be above high")
                continue
            if (
                critical_low is not None
                and critical_high is not None
                and critical_low >= critical_high
            ):
                add_error(
                    "Ranges",
                    row_number,
                    "critical_low",
                    "critical_low must be below critical_high",
                )
                continue
            key = (test_code, param_code, sex, age_unit, age_from, condition)
            if key in range_keys:
                add_error("Ranges", row_number, "age_from", "Duplicate range for this parameter")
                continue
            range_keys.add(key)
            age_low_days = engine.to_days(age_from, age_unit)
            age_high_days = engine.to_days(age_to, age_unit) if age_to is not None else None
            plausibility_low, plausibility_high = parameter_plausibility(test_code, param_code)
            temp_param = SimpleNamespace(
                code=param_code,
                plausibility_low=plausibility_low,
                plausibility_high=plausibility_high,
            )
            temp_range = SimpleNamespace(
                critical_low=critical_low,
                critical_high=critical_high,
                low=low,
                high=high,
            )
            order_errors = catalog_service._limit_order_errors(temp_param, temp_range)
            if order_errors:
                message = "; ".join(order_errors)
                column = "low"
                for candidate in ("plausibility_low", "critical_low", "critical_high", "low"):
                    if candidate in message:
                        column = candidate
                        break
                add_error("Ranges", row_number, column, message)
                continue
        except ValueError as exc:
            message = str(exc)
            column = "low"
            for candidate in HEADERS["Ranges"]:
                if candidate in message:
                    column = candidate
                    break
            add_error("Ranges", row_number, column, message)
            continue

        fields = {
            "sex": sex,
            "age_unit": age_unit,
            "age_low_value": age_from,
            "age_high_value": age_to,
            "age_low_days": age_low_days,
            "age_high_days": age_high_days,
            "condition": condition,
            "low": low,
            "high": high,
            "critical_low": critical_low,
            "critical_high": critical_high,
            "source_note": row["source_note"].strip() or None,
        }
        existing_param = parameter_existing(test_code, param_code)
        matched = None
        if existing_param is not None:
            for candidate in existing_ranges.get(existing_param.id, []):
                if (
                    candidate.is_active
                    and candidate.sex == sex
                    and candidate.age_unit == age_unit
                    and candidate.age_low_value == age_from
                    and (candidate.condition or None) == condition
                ):
                    matched = candidate
                    break
        if matched is not None:
            changed = not _model_range_equal(matched, fields)
            action = "changed" if changed else "unchanged"
        else:
            changed = True
            action = "new"
        range_def = {
            "test_code": test_code,
            "parameter_code": param_code,
            "row": row_number,
            "fields": fields,
            "existing": matched,
            "changed": changed,
            "new": matched is None,
            "action": action,
            "fields_compare": {
                **fields,
                "age_low_value": age_from,
                "age_high_value": age_to,
            },
        }
        # Register in test definition wrapper.
        if test_code not in test_defs:
            test_defs[test_code] = {
                "code": test_code,
                "row": None,
                "fields": None,
                "existing": existing_tests.get(test_code),
                "fields_changed": False,
                "params": [],
                "ranges": defaultdict(list),
                "rules": [],
                "new": False,
            }
        test_defs[test_code]["ranges"][param_code].append(range_def)
        touched_range_params.add((test_code, param_code))
        sheet_counts["Ranges"][action] += 1
        changes.append(
            {
                "sheet": "Ranges",
                "row": row_number,
                "kind": "range",
                "code": f"{test_code}.{param_code}",
                "action": action,
            }
        )

    # Overlap / gap validation for touched parameters.
    for test_code, param_code in touched_range_params:
        test_def = test_defs.get(test_code)
        existing_param = parameter_existing(test_code, param_code)
        imported = list(test_def["ranges"].get(param_code, [])) if test_def else []
        matched_ids = {each["existing"].id for each in imported if each["existing"] is not None}
        existing_active = (
            [
                range_
                for range_ in existing_ranges.get(existing_param.id, [])
                if range_.is_active and range_.id not in matched_ids
            ]
            if existing_param is not None
            else []
        )
        combined = []
        for range_ in existing_active:
            combined.append(
                SimpleNamespace(
                    sex=range_.sex,
                    age_unit=range_.age_unit,
                    age_low_value=range_.age_low_value,
                    age_high_value=range_.age_high_value,
                    age_low_days=range_.age_low_days,
                    age_high_days=range_.age_high_days,
                    condition=range_.condition,
                    row=None,
                    imported=False,
                    is_active=True,
                )
            )
        for item in imported:
            combined.append((item, _range_object(item, item["fields"])))
        plain_combined = [obj for obj in combined if not isinstance(obj, tuple)]
        imported_entries = [obj for obj in combined if isinstance(obj, tuple)]
        # Compare each imported range against existing and previous imported ranges.
        seen_ranges = [obj for obj in plain_combined]
        for item, obj in imported_entries:
            conflict = None
            for other in seen_ranges:
                if catalog_service._same_population(other, obj) and catalog_service._overlaps(
                    other, obj
                ):
                    conflict = other
                    break
            if conflict is not None:
                add_error(
                    "Ranges",
                    item["row"],
                    "age_from",
                    f"Overlaps another {obj.sex} range ({other_range(conflict)})",
                )
            seen_ranges.append(obj)
        # Gaps are warnings.
        all_ranges = plain_combined + [obj for _, obj in imported_entries]
        parameter_stub = SimpleNamespace(code=param_code, ranges=all_ranges)
        _, gaps = catalog_service.range_issues(parameter_stub)
        warning_row = imported[0]["row"] if imported else (test_def["row"] if test_def else 1)
        for gap in gaps:
            add_warning("Ranges", warning_row, "age_from", gap)

    # Interpretations.
    for row in rows["Interpretations"]:
        row_number = row["_row"]
        owner_code = row["test_code"]
        try:
            if not owner_code:
                raise ValueError("test_code is required")
            owner_kind = None
            owner_def = test_defs.get(owner_code)
            if owner_code in invalid_test_codes:
                raise ValueError("The Tests row for this code has errors")
            if owner_def is not None or owner_code in existing_tests:
                owner_kind = "test"
                owner_test = (
                    owner_def["existing"]
                    if owner_def and owner_def["existing"] is not None
                    else existing_tests.get(owner_code)
                )
                known_codes = {
                    code
                    for (test_code, code), param_def in param_defs.items()
                    if test_code == owner_code
                }
                if owner_test is not None:
                    known_codes |= {
                        param.code
                        for param in LabParameter.query.filter_by(
                            test_id=owner_test.id, is_active=True
                        ).all()
                    }
            elif owner_code in existing_panels or (
                owner_code in raw_panel_codes and owner_code not in invalid_panel_codes
            ):
                owner_kind = "panel"
                panel = existing_panels.get(owner_code)
                member_tests = (
                    [member.test for member in panel.members if member.is_active]
                    if panel
                    else [
                        existing_tests[code]
                        for code in raw_test_codes
                        if code in existing_tests
                        and any(
                            r.get("panel_code") == owner_code and r.get("member_test_code") == code
                            for r in rows["Panels"]
                        )
                    ]
                )
                known_codes = {
                    param.code
                    for test in member_tests
                    for param in LabParameter.query.filter_by(test_id=test.id, is_active=True).all()
                }
            else:
                raise ValueError("Unknown test or panel code")
            parameter_code = row["parameter_code"].strip() or None
            if parameter_code and parameter_code not in known_codes:
                add_error(
                    "Interpretations",
                    row_number,
                    "parameter_code",
                    "Parameter does not belong to this test",
                )
                continue
            condition = row["condition"].strip()
            if not condition:
                raise ValueError("condition is required")
            try:
                engine.validate_expression(condition, engine.rule_names_for(known_codes))
            except engine.ExpressionError as exc:
                add_error("Interpretations", row_number, "condition", str(exc))
                continue
            text = row["text"].strip()
            if not text:
                raise ValueError("text is required")
            severity = row["severity"].strip().lower() or "info"
            if severity not in ("info", "abnormal", "critical"):
                raise ValueError("severity must be info, abnormal or critical")
        except ValueError as exc:
            message = str(exc)
            column = "condition"
            for candidate in HEADERS["Interpretations"]:
                if candidate in message:
                    column = candidate
                    break
            add_error("Interpretations", row_number, column, message)
            continue
        fields = {"condition": condition, "text": text, "severity": severity}
        existing_candidates = []
        if owner_kind == "test":
            test = owner_def["existing"] if owner_def else existing_tests.get(owner_code)
            if test is not None:
                existing_candidates = list(existing_rules.get(("test", test.id), []))
        else:
            panel = existing_panels.get(owner_code)
            if panel is not None:
                existing_candidates = list(existing_rules.get(("panel", panel.id), []))
        matched = next(
            (
                candidate
                for candidate in existing_candidates
                if candidate.condition == condition and candidate.is_active
            ),
            None,
        )
        if matched is not None:
            changed = not _model_rule_equal(matched, fields)
            action = "changed" if changed else "unchanged"
        else:
            changed = True
            action = "new"
        rule_def = {
            "owner_kind": owner_kind,
            "owner_code": owner_code,
            "row": row_number,
            "fields": fields,
            "existing": matched,
            "changed": changed,
            "new": matched is None,
            "action": action,
        }
        if owner_kind == "test":
            if owner_code not in test_defs:
                existing_test = existing_tests.get(owner_code)
                test_defs[owner_code] = {
                    "code": owner_code,
                    "row": None,
                    "fields": None,
                    "existing": existing_test,
                    "fields_changed": False,
                    "params": [],
                    "ranges": defaultdict(list),
                    "rules": [],
                    "new": False,
                }
            test_defs[owner_code]["rules"].append(rule_def)
        sheet_counts["Interpretations"][action] += 1
        changes.append(
            {
                "sheet": "Interpretations",
                "row": row_number,
                "kind": "rule",
                "code": f"{owner_code}: {condition}",
                "action": action,
            }
        )

    # Panels.
    panel_rows = defaultdict(list)
    for row in rows["Panels"]:
        panel_code = row["panel_code"]
        if not panel_code:
            add_error("Panels", row["_row"], "panel_code", "panel_code is required")
            continue
        panel_rows[panel_code].append(row)
    panel_defs = []
    for panel_code, group in panel_rows.items():
        first = group[0]
        row_number = first["_row"]
        try:
            if panel_code in raw_test_codes or panel_code in existing_tests:
                add_error(
                    "Panels", row_number, "panel_code", "This code is already used by a lab test"
                )
                continue
            name = first["name"].strip()
            if not name:
                add_error("Panels", row_number, "name", "name is required")
                continue
            department = _lookup(departments, first["department"])
            if department is None:
                add_error("Panels", row_number, "department", "Unknown department")
                continue
            specimen_text = first["specimen_type"].strip()
            specimen = _lookup(specimens, specimen_text) if specimen_text else None
            if specimen_text and specimen is None:
                add_error("Panels", row_number, "specimen_type", "Unknown specimen type")
                continue
            differential = None
            differential_row = row_number
            for row in group:
                try:
                    current = parse_differential_text(row["differential"])
                except ValueError as exc:
                    add_error("Panels", row["_row"], "differential", str(exc))
                    differential_row = None
                    break
                if current is not None:
                    if differential is not None and current != differential:
                        add_error(
                            "Panels",
                            row["_row"],
                            "differential",
                            "Conflicting differential rule for this panel",
                        )
                        differential_row = None
                        break
                    differential = current
                    differential_row = row["_row"]
            if differential_row is None and differential is None:
                # Skip the panel when its differential rule is invalid.
                continue
            member_codes = []
            seen_members = set()
            valid_group_rows = []
            member_failed = False
            for row in group:
                row_error_count = len(errors)
                member_code = row["member_test_code"].strip()
                if not member_code:
                    add_error(
                        "Panels", row["_row"], "member_test_code", "member_test_code is required"
                    )
                    member_failed = True
                    continue
                if member_code in seen_members:
                    add_error("Panels", row["_row"], "member_test_code", "Duplicate member test")
                    member_failed = True
                    continue
                if member_code in invalid_test_codes:
                    add_error(
                        "Panels",
                        row["_row"],
                        "member_test_code",
                        "The Tests row for this member has errors",
                    )
                    member_failed = True
                    continue
                if member_code not in test_defs and member_code not in existing_tests:
                    add_error(
                        "Panels",
                        row["_row"],
                        "member_test_code",
                        "Unknown member test code",
                    )
                    member_failed = True
                    continue
                seen_members.add(member_code)
                member_codes.append(member_code)
                valid_group_rows.append(row)
                _ = row_error_count
            if member_failed and not member_codes:
                continue
            if not member_codes:
                add_error("Panels", row_number, "member_test_code", "Add at least one member test")
                continue
            if differential is not None:
                known_codes = set()
                for member_code in member_codes:
                    existing_test = (
                        test_defs[member_code]["existing"]
                        if member_code in test_defs
                        else existing_tests.get(member_code)
                    )
                    if existing_test is not None:
                        known_codes.update(
                            param.code
                            for param in LabParameter.query.filter_by(
                                test_id=existing_test.id, is_active=True
                            ).all()
                        )
                    known_codes.update(
                        code
                        for (test_code, code), param_def in param_defs.items()
                        if test_code == member_code
                    )
                missing = [code for code in differential["codes"] if code not in known_codes]
                if missing:
                    add_error(
                        "Panels",
                        differential_row or row_number,
                        "differential",
                        "Differential codes are not parameters of panel tests: "
                        + ", ".join(missing),
                    )
                    continue
        except ValueError as exc:
            add_error("Panels", row_number, "member_test_code", str(exc))
            continue
        existing = existing_panels.get(panel_code)
        order = [
            row["member_test_code"].strip() for row in group if row["member_test_code"].strip()
        ]
        if existing is not None:
            existing_members = [member.test.code for member in existing.members if member.is_active]
            changed = (
                existing.name != name
                or existing.department_id != department.id
                or existing.specimen_type_id != (specimen.id if specimen else None)
                or (existing.differential or None) != (differential or None)
                or existing_members != order
            )
            action = "changed" if changed else "unchanged"
        else:
            changed = True
            action = "new"
        panel_defs.append(
            {
                "code": panel_code,
                "row": row_number,
                "group_rows": [row["_row"] for row in group],
                "fields": {
                    "code": panel_code,
                    "name": name,
                    "department_id": department.id,
                    "specimen_type_id": specimen.id if specimen else None,
                    "differential": differential,
                    "member_codes": order,
                },
                "existing": existing,
                "changed": changed,
                "new": existing is None,
                "action": action,
            }
        )
        sheet_counts["Panels"][action] += 1
        changes.append(
            {
                "sheet": "Panels",
                "row": row_number,
                "kind": "panel",
                "code": panel_code,
                "action": action,
            }
        )

    # Include panels that only had errors? error counts already tracked.
    # A test item needs applying when its fields changed, it is new, or any
    # child row (parameter/range/rule) is new/changed or belongs to a new test.
    plan_tests = []
    for _code, test_def in test_defs.items():
        if test_def["row"] is None and test_def["existing"] is None:
            continue
        test_apply = test_def["new"] or test_def["fields_changed"]
        if test_def["new"]:
            for param in test_def["params"]:
                param["action"] = "new" if param["existing"] is None else param["action"]
            for range_list in test_def["ranges"].values():
                for item in range_list:
                    if item["existing"] is None:
                        item["action"] = "new"
        child_changed = any(
            item["action"] in ("new", "changed")
            for param in test_def["params"]
            for item in [param] + list(test_def["ranges"].get(param["fields"]["code"], []))
        ) or any(rule["action"] in ("new", "changed") for rule in test_def["rules"])
        if not test_apply and child_changed:
            test_apply = True
        # Ranges for parameters not listed in Parameters sheet still attach.
        if not test_apply:
            for range_list in test_def["ranges"].values():
                if any(item["action"] in ("new", "changed") for item in range_list):
                    test_apply = True
                    break
        if test_apply:
            plan_tests.append(test_def)
        elif test_def["existing"] is None:
            plan_tests.append(test_def)
    plan_panels = [item for item in panel_defs if item["action"] in ("new", "changed")]
    counts = {
        "new": sum(item["new"] for item in sheet_counts.values()),
        "changed": sum(item["changed"] for item in sheet_counts.values()),
        "unchanged": sum(item["unchanged"] for item in sheet_counts.values()),
        "errors": len(errors),
        "warnings": len(warnings),
    }
    return {
        "file_name": file_name,
        "sha256": sha256,
        "counts": counts,
        "sheets": sheet_counts,
        "errors": errors,
        "warnings": warnings,
        "changes": changes,
        "tests": plan_tests,
        "panels": plan_panels,
        "rows": rows,
    }


def other_range(range_obj):
    return f"{range_obj.age_low_value}-{range_obj.age_high_value or '∞'} {range_obj.age_unit}"


def _test_fields_changed(existing, fields):
    return (
        existing.name != fields["name"]
        or existing.department_id != fields["department_id"]
        or existing.specimen_type_id != fields["specimen_type_id"]
        or existing.tat_routine_minutes != fields["tat_routine_minutes"]
        or existing.tat_stat_minutes != fields["tat_stat_minutes"]
        or (existing.display_order or 0) != fields["display_order"]
        or (fields["loinc_given"] and existing.loinc_code != fields["loinc_code"])
        or (fields["sensitive_given"] and existing.is_sensitive != fields["sensitive"])
        or (fields["active_given"] and existing.is_active != fields["active"])
    )


def apply_catalog_plan(plan):
    """Write only new/changed draft work; approved snapshots remain untouched."""
    unit_map = _active_unit_map()
    created, updated = [], []
    for test_def in plan["tests"]:
        fields = test_def["fields"]
        existing = test_def["existing"]
        if existing is None:
            test = LabTest(
                code=fields["code"],
                name=fields["name"],
                department_id=fields["department_id"],
                specimen_type_id=fields["specimen_type_id"],
                tat_routine_minutes=fields["tat_routine_minutes"],
                tat_stat_minutes=fields["tat_stat_minutes"],
                display_order=fields["display_order"],
                is_sensitive=fields["sensitive"],
                is_active=fields["is_active"],
                loinc_code=fields["loinc_code"],
                loinc_status=LoincStatus.MANUAL if fields["loinc_code"] else LoincStatus.PENDING,
                workflow_status=WorkflowStatus.DRAFT,
                seed_touched=True,
            )
            db.session.add(test)
            db.session.flush()
            record_audit(
                "lab.test.create",
                "lab_test",
                test.id,
                actor=plan.get("actor"),
                after={"code": test.code, "name": test.name, "source": "catalog_import"},
            )
            created.append({"kind": "test", "code": test.code, "id": str(test.id)})
        else:
            test = existing
            changed = fields is not None and _test_fields_changed(existing, fields)
            if changed:
                test.name = fields["name"]
                test.department_id = fields["department_id"]
                test.specimen_type_id = fields["specimen_type_id"]
                test.tat_routine_minutes = fields["tat_routine_minutes"]
                test.tat_stat_minutes = fields["tat_stat_minutes"]
                test.display_order = fields["display_order"]
                if fields["sensitive_given"]:
                    test.is_sensitive = fields["sensitive"]
                if fields["active_given"]:
                    test.is_active = fields["is_active"]
                if fields["loinc_given"]:
                    test.loinc_code = fields["loinc_code"]
                    test.loinc_status = LoincStatus.MANUAL
            if (
                changed
                or test_def["new"]
                or any(param["changed"] for param in test_def["params"])
                or any(item["changed"] for items in test_def["ranges"].values() for item in items)
                or any(rule["changed"] for rule in test_def["rules"])
            ):
                before = {
                    "workflow_status": test.workflow_status,
                    "current_version_number": test.current_version_number,
                }
                test.workflow_status = WorkflowStatus.DRAFT
                test.submitted_at = None
                test.seed_touched = True
                test.updated_at = utcnow()
                record_audit(
                    "lab.test.update",
                    "lab_test",
                    test.id,
                    actor=plan.get("actor"),
                    before=before,
                    after={
                        "workflow_status": test.workflow_status,
                        "current_version_number": test.current_version_number,
                        "source": "catalog_import",
                    },
                )
                updated.append(
                    {
                        "kind": "test",
                        "code": test.code,
                        "id": str(test.id),
                        "approved_version": test.current_version_number,
                        "working_status": "draft",
                    }
                )
        db.session.flush()
        for param_def in test_def["params"]:
            if param_def["action"] == "unchanged":
                continue
            pfields = param_def["fields"]
            parameter = param_def["existing"]
            if parameter is None:
                parameter = LabParameter(
                    test_id=test.id,
                    code=pfields["code"],
                    name=pfields["name"],
                    unit=pfields["unit"],
                    decimals=pfields["decimals"],
                    display_order=pfields["display_order"],
                    result_type=pfields["result_type"],
                    value_set=pfields["value_set"],
                    plausibility_low=pfields["plausibility_low"],
                    plausibility_high=pfields["plausibility_high"],
                    delta_mode=pfields["delta_mode"],
                    delta_value=pfields["delta_value"],
                    delta_window_hours=pfields["delta_window_hours"],
                    better_direction=pfields["better_direction"],
                    ucum=unit_map.get(pfields["unit"]).ucum
                    if pfields["unit"] and pfields["unit"] in unit_map
                    else None,
                    is_active=True,
                )
                db.session.add(parameter)
            else:
                old_unit = parameter.unit
                for key in (
                    "name",
                    "unit",
                    "decimals",
                    "display_order",
                    "result_type",
                    "value_set",
                    "plausibility_low",
                    "plausibility_high",
                    "delta_mode",
                    "delta_value",
                    "delta_window_hours",
                    "better_direction",
                ):
                    setattr(parameter, key, pfields[key])
                parameter.is_active = True
                if old_unit != parameter.unit and parameter.unit in unit_map:
                    parameter.ucum = unit_map[parameter.unit].ucum
            db.session.flush()
        for param_code, range_items in test_def["ranges"].items():
            parameter = LabParameter.query.filter_by(test_id=test.id, code=param_code).first()
            if parameter is None:
                continue
            for range_def in range_items:
                if range_def["action"] == "unchanged":
                    continue
                rfields = range_def["fields"]
                range_ = range_def["existing"]
                if range_ is None:
                    range_ = LabReferenceRange(
                        parameter_id=parameter.id,
                        status="draft",
                        **rfields,
                    )
                    db.session.add(range_)
                else:
                    for key, value in rfields.items():
                        setattr(range_, key, value)
                    range_.status = "draft"
                    range_.approved_by_id = None
                    range_.approved_at = None
            db.session.flush()
        rule_order = max(
            [rule.rule_order for rule in test_def["rules"] if rule["existing"]], default=0
        )
        for rule_def in test_def["rules"]:
            if rule_def["action"] == "unchanged":
                continue
            rule = rule_def["existing"]
            if rule is None:
                rule_order += 1
                rule = LabInterpretationRule(
                    test_id=test.id,
                    rule_order=rule_order,
                    condition=rule_def["fields"]["condition"],
                    text=rule_def["fields"]["text"],
                    severity=rule_def["fields"]["severity"],
                    is_active=True,
                )
                db.session.add(rule)
            else:
                rule.condition = rule_def["fields"]["condition"]
                rule.text = rule_def["fields"]["text"]
                rule.severity = rule_def["fields"]["severity"]
                rule.is_active = True
        db.session.flush()
        # Invalidate relationship cache so serializers see new children.
        db.session.expire(test, ["parameters"])

    for panel_def in plan["panels"]:
        fields = panel_def["fields"]
        existing = panel_def["existing"]
        if existing is None:
            panel = LabPanel(
                code=fields["code"],
                name=fields["name"],
                department_id=fields["department_id"],
                specimen_type_id=fields["specimen_type_id"],
                differential=fields["differential"],
                workflow_status=WorkflowStatus.DRAFT,
                seed_touched=True,
            )
            db.session.add(panel)
            db.session.flush()
            record_audit(
                "lab.panel.create",
                "lab_panel",
                panel.id,
                actor=plan.get("actor"),
                after={"code": panel.code, "name": panel.name, "source": "catalog_import"},
            )
            created.append({"kind": "panel", "code": panel.code, "id": str(panel.id)})
        else:
            panel = existing
            before = {
                "workflow_status": panel.workflow_status,
                "current_version_number": panel.current_version_number,
            }
            panel.name = fields["name"]
            panel.department_id = fields["department_id"]
            panel.specimen_type_id = fields["specimen_type_id"]
            panel.differential = fields["differential"]
            panel.workflow_status = WorkflowStatus.DRAFT
            panel.submitted_at = None
            panel.seed_touched = True
            panel.updated_at = utcnow()
            record_audit(
                "lab.panel.update",
                "lab_panel",
                panel.id,
                actor=plan.get("actor"),
                before=before,
                after={
                    "workflow_status": panel.workflow_status,
                    "current_version_number": panel.current_version_number,
                    "source": "catalog_import",
                },
            )
            updated.append(
                {
                    "kind": "panel",
                    "code": panel.code,
                    "id": str(panel.id),
                    "approved_version": panel.current_version_number,
                    "working_status": "draft",
                }
            )
        db.session.flush()
        existing_members = {member.test_id: member for member in panel.members}
        order = fields["member_codes"]
        for index, member_code in enumerate(order, start=1):
            test = LabTest.query.filter_by(code=member_code).first()
            if test is None:
                continue
            member = existing_members.pop(test.id, None)
            if member is None:
                member = LabPanelTest(panel_id=panel.id, test_id=test.id)
                db.session.add(member)
            member.display_order = index
            member.is_active = True
        for member in existing_members.values():
            member.is_active = False
        db.session.flush()
        db.session.expire(panel, ["members"])

    counts = plan["counts"]
    created_drafts = created + updated
    record_audit(
        "lab.catalog.import",
        "lab_catalog",
        None,
        actor=plan.get("actor"),
        after={
            "file_name": plan["file_name"],
            "sha256": plan["sha256"],
            "counts": counts,
            "created": created,
            "updated": updated,
            "created_draft_versions": created_drafts,
        },
    )
    db.session.commit()
    return {"created": created, "updated": updated, "created_draft_versions": created_drafts}


def preview_catalog_import(uploads):
    files = uploads
    numbered = _load_uploads_to_numbered_sheets(files)
    name, sha256 = _hash_and_name(files)
    try:
        plan = build_catalog_plan(numbered, file_name=name, sha256=sha256)
    except ImportLimitError as exc:
        raise unprocessable(str(exc), {"file": [str(exc)]}) from exc
    return {
        key: plan[key]
        for key in (
            "file_name",
            "sha256",
            "counts",
            "sheets",
            "errors",
            "warnings",
            "changes",
        )
    }


def confirm_catalog_import(uploads, actor, valid_only=False):
    numbered = _load_uploads_to_numbered_sheets(uploads)
    name, sha256 = _hash_and_name(uploads)
    try:
        plan = build_catalog_plan(numbered, file_name=name, sha256=sha256)
    except ImportLimitError as exc:
        raise unprocessable(str(exc), {"file": [str(exc)]}) from exc
    if plan["errors"] and not valid_only:
        raise ApiError(
            409,
            "IMPORT_HAS_ERRORS",
            "Fix the reported errors or choose to import valid rows only",
            {
                "counts": plan["counts"],
                "errors": plan["errors"],
                "warnings": plan["warnings"],
            },
        )
    plan["actor"] = actor
    applied = apply_catalog_plan(plan)
    return {
        "file_name": name,
        "sha256": sha256,
        "counts": plan["counts"],
        "sheets": plan["sheets"],
        "errors": plan["errors"],
        "warnings": plan["warnings"],
        "applied": applied,
    }


# --- export / templates --------------------------------------------------------------


INSTRUCTIONS = [
    ["MediFlow lab catalog import template"],
    [
        "Use the Tests, Parameters, Ranges, Interpretations and Panels sheets. "
        "Rows need the listed column headers."
    ],
    ["Everything imported lands as DRAFT; nothing is orderable until approved."],
    [
        "Existing approved tests are never overwritten: changes create a draft "
        "working copy; unchanged rows are ignored."
    ],
    [
        "Forms are not accepted in this workbook; calculated parameters are "
        "created as placeholders needing a formula in the editor."
    ],
    [
        "CSV imports may be one file per sheet (Tests.csv, Parameters.csv, ...) "
        "or one CSV with a leading sheet column."
    ],
    [
        "Tests: code, name, department (code or name), specimen_type (code or "
        "name), turnaround minutes, LOINC code (format 1234-5), sensitive yes/no, "
        "display_order, active yes/no."
    ],
    [
        "Parameters: test_code, parameter_code (formula variable), name, unit "
        "(managed list), result_type (numeric, coded, semi_quantitative, titre, "
        "text, calculated), decimals, coded_values (value:normal;value:abnormal "
        "or JSON), delta_mode/value/window_hours, plausibility low/high, "
        "better_direction (none/lower/higher/band), display_order."
    ],
    [
        "Ranges: test_code, parameter_code, sex (any/male/female), age_from, "
        "age_to, age_unit (days/months/years), condition (blank/pregnant), low, "
        "high, critical_low, critical_high, source_note. Limits must be in order: "
        "plausibility low < critical low < reference low < reference high < "
        "critical high < plausibility high."
    ],
    [
        "Interpretations: test_code, parameter_code, condition expression, text, "
        "severity (info/abnormal/critical)."
    ],
    [
        "Panels: panel_code, name, department, specimen_type, member_test_code "
        "(one row per member), differential (optional JSON rule)."
    ],
    [
        "Cells starting with =, +, - or @ are exported with a leading apostrophe "
        "and treated as plain text on import; formulas are never executed."
    ],
]

PRICE_INSTRUCTIONS = [
    ["MediFlow lab bulk price linking template"],
    ["Sheet Prices columns: code, billing_service_name, department, price."],
    ["code is an existing lab test or panel code. department defaults to Laboratory when blank."],
    [
        "billing_service_name matches an existing service name (or code) in that "
        "department; otherwise a service is created."
    ],
    ["price is the KES amount, for example 300 or 300.50. Existing invoices are never changed."],
    [
        "Everything is previewed before confirmation; blank or erroneous rows are "
        "skipped when importing valid rows only."
    ],
]


def export_catalog(scope, actor, fmt="xlsx"):
    if scope not in ("approved", "drafts", "all"):
        raise unprocessable("Choose approved or drafts export", {"scope": ["approved or drafts"]})
    normalized_scope = "drafts" if scope in ("drafts", "all") else "approved"
    sheets = _export_sheets_from_models(normalized_scope)
    if fmt == "csv":
        data = write_csv_sheets(sheets)
        content_type = "text/csv"
        filename = f"lab-catalog-{normalized_scope}.csv"
    else:
        data = write_xlsx(sheets)
        content_type = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
        filename = f"lab-catalog-{normalized_scope}.xlsx"
    record_audit(
        "lab.catalog.export",
        "lab_catalog",
        None,
        actor=actor,
        after={
            "scope": normalized_scope,
            "format": fmt,
            "sha256": hashlib.sha256(data).hexdigest(),
        },
    )
    db.session.commit()
    return data, content_type, filename


def _export_sheets_from_models(scope):
    test_rows = [HEADERS["Tests"]]
    parameter_rows = [HEADERS["Parameters"]]
    range_rows = [HEADERS["Ranges"]]
    interpretation_rows = [HEADERS["Interpretations"]]
    panel_rows = [HEADERS["Panels"]]
    dept_by_name = {dept.name: dept for dept in LabDepartment.query.all()}
    specimen_by_name = {specimen.name: specimen for specimen in LabSpecimenType.query.all()}
    tests = LabTest.query.order_by(LabTest.code).all()
    panels = LabPanel.query.order_by(LabPanel.code).all()
    if scope == "approved":
        tests = [test for test in tests if test.current_version_number is not None]
        panels = [panel for panel in panels if panel.current_version_number is not None]
    for test in tests:
        if scope == "approved":
            data = catalog_service.get_version("test", test.id, test.current_version_number)[
                "snapshot"
            ]
            dept = dept_by_name.get((data.get("department") or {}).get("name"))
            specimen = specimen_by_name.get((data.get("specimen_type") or {}).get("name"))
            parameters = data.get("parameters", [])
            rules = data.get("rules", [])
            test_rows.append(
                [
                    test.code,
                    data["name"],
                    dept.code if dept else "",
                    specimen.code if specimen else "",
                    data.get("tat_routine_minutes")
                    if data.get("tat_routine_minutes") is not None
                    else "",
                    data.get("tat_stat_minutes")
                    if data.get("tat_stat_minutes") is not None
                    else "",
                    data.get("loinc_code") or "",
                    "yes" if data.get("is_sensitive") else "no",
                    data.get("display_order", 0),
                    "yes" if data.get("is_active") else "no",
                ]
            )
        else:
            parameters = [
                catalog_service.serialize_parameter(p) for p in test.parameters if p.is_active
            ]
            rules = [
                catalog_service.serialize_rule(r)
                for r in catalog_service._rules_for("test", test.id)
                if r.is_active
            ]
            test_rows.append(
                [
                    test.code,
                    test.name,
                    test.department.code if test.department else "",
                    test.specimen_type.code if test.specimen_type else "",
                    test.tat_routine_minutes if test.tat_routine_minutes is not None else "",
                    test.tat_stat_minutes if test.tat_stat_minutes is not None else "",
                    test.loinc_code or "",
                    "yes" if test.is_sensitive else "no",
                    test.display_order or 0,
                    "yes" if test.is_active else "no",
                ]
            )
        for param in parameters:
            if not param.get("is_active", True):
                continue
            parameter_rows.append(
                [
                    test.code,
                    param["code"],
                    param["name"],
                    param.get("unit") or "",
                    param.get("result_type") or ResultType.NUMERIC,
                    param.get("decimals", 1),
                    _format_coded_values(param.get("value_set")),
                    param.get("delta_mode") or "",
                    param.get("delta_value") if param.get("delta_value") is not None else "",
                    param.get("delta_window_hours")
                    if param.get("delta_window_hours") is not None
                    else "",
                    param.get("plausibility_low")
                    if param.get("plausibility_low") is not None
                    else "",
                    param.get("plausibility_high")
                    if param.get("plausibility_high") is not None
                    else "",
                    param.get("better_direction") or "none",
                    param.get("display_order", 0),
                ]
            )
            for range_ in param.get("ranges", []):
                if not range_.get("is_active", True):
                    continue
                range_rows.append(
                    [
                        test.code,
                        param["code"],
                        range_.get("sex") or "any",
                        range_.get("age_low_value", 0),
                        range_.get("age_high_value")
                        if range_.get("age_high_value") is not None
                        else "",
                        range_.get("age_unit") or "years",
                        range_.get("condition") or "",
                        range_.get("low") if range_.get("low") is not None else "",
                        range_.get("high") if range_.get("high") is not None else "",
                        range_.get("critical_low")
                        if range_.get("critical_low") is not None
                        else "",
                        range_.get("critical_high")
                        if range_.get("critical_high") is not None
                        else "",
                        range_.get("source_note") or "",
                    ]
                )
        for rule in rules:
            if not rule.get("is_active", True):
                continue
            interpretation_rows.append(
                [
                    test.code,
                    "",
                    rule.get("condition") or "",
                    rule.get("text") or "",
                    rule.get("severity") or "info",
                ]
            )
    for panel in panels:
        if scope == "approved":
            data = catalog_service.get_version("panel", panel.id, panel.current_version_number)[
                "snapshot"
            ]
            dept = dept_by_name.get((data.get("department") or {}).get("name"))
            specimen = specimen_by_name.get((data.get("specimen_type") or {}).get("name"))
            members = [member["code"] for member in data.get("members", [])]
            differential = data.get("differential")
            panel_name = data["name"]
        else:
            dept = panel.department
            specimen = panel.specimen_type
            members = [member.test.code for member in panel.members if member.is_active]
            differential = panel.differential
            panel_name = panel.name
        if not members:
            panel_rows.append(
                [
                    panel.code,
                    panel_name,
                    dept.code if dept else "",
                    specimen.code if specimen else "",
                    "",
                    format_differential(differential),
                ]
            )
        for index, code in enumerate(members):
            panel_rows.append(
                [
                    panel.code,
                    panel_name,
                    dept.code if dept else "",
                    specimen.code if specimen else "",
                    code,
                    format_differential(differential) if index == 0 else "",
                ]
            )
    return [
        ("Instructions", INSTRUCTIONS),
        ("Tests", test_rows),
        ("Parameters", parameter_rows),
        ("Ranges", range_rows),
        ("Interpretations", interpretation_rows),
        ("Panels", panel_rows),
    ]


def catalog_template(format="xlsx"):
    sheets = [
        ("Instructions", INSTRUCTIONS),
        ("Tests", [HEADERS["Tests"]]),
        ("Parameters", [HEADERS["Parameters"]]),
        ("Ranges", [HEADERS["Ranges"]]),
        ("Interpretations", [HEADERS["Interpretations"]]),
        ("Panels", [HEADERS["Panels"]]),
    ]
    if format == "csv":
        return write_csv_sheets(sheets), "text/csv", "lab-catalog-template.csv"
    return (
        write_xlsx(sheets),
        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        "lab-catalog-template.xlsx",
    )


def price_template(format="xlsx"):
    sheets = [
        ("Instructions", PRICE_INSTRUCTIONS),
        ("Prices", [PRICE_HEADERS]),
    ]
    if format == "csv":
        return write_csv_sheets(sheets), "text/csv", "lab-price-template.csv"
    return (
        write_xlsx(sheets),
        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        "lab-price-template.xlsx",
    )


# --- bulk price linking ---------------------------------------------------------------


def _price_sheets(uploads):
    numbered = _load_uploads_to_numbered_sheets(uploads)
    raw = None
    for name, rows in numbered.items():
        if name.strip().lower() in ("prices", "price linking", "price_linking"):
            raw = rows
            break
    if raw is None:
        if len(numbered) == 1:
            raw = next(iter(numbered.values()))
        else:
            raise unprocessable("Include a Prices sheet")
    if not raw:
        raise unprocessable("The Prices sheet is empty")
    header_row, header_values = raw[0]
    normalized = [_norm_header(value) for value in header_values]
    aliases = {
        "test_or_panel_code": "code",
        "item_code": "code",
        "service_name": "billing_service_name",
        "billing_service": "billing_service_name",
        "service": "billing_service_name",
        "department_code": "department",
        "department_name": "department",
        "price_kes": "price",
        "amount": "price",
    }
    colmap = {}
    errors = []
    for index, header in enumerate(normalized):
        field = aliases.get(header, header)
        if field in PRICE_HEADERS and field not in colmap:
            colmap[field] = index
    missing = [field for field in PRICE_HEADERS if field not in colmap]
    if missing:
        for field in missing:
            errors.append(_err("Prices", header_row, field, "Missing required column"))
        return [], errors, header_row
    rows = []
    for row_number, values in raw[1:]:
        if not any(str(cell).strip() for cell in values):
            continue
        if len(rows) >= MAX_ROWS_PER_SHEET:
            raise unprocessable(f"Sheet Prices exceeds the {MAX_ROWS_PER_SHEET} row limit")
        row = {"_row": row_number}
        for field in PRICE_HEADERS:
            index = colmap[field]
            row[field] = clean_import_text(values[index] if index < len(values) else "")
        rows.append(row)
    return rows, errors, header_row


def build_price_plan(uploads, actor=None):
    rows, errors, _ = _price_sheets(uploads)
    departments = {dept.code.lower(): dept for dept in Department.query.all()}
    departments.update({dept.name.lower(): dept for dept in Department.query.all()})
    counts = {"new": 0, "changed": 0, "unchanged": 0, "errors": 0, "warnings": 0}
    plan_rows = []
    changes = []
    for row in rows:
        row_number = row["_row"]
        try:
            code = row["code"].strip()
            if not code:
                raise ValueError("code is required")
            item = LabTest.query.filter_by(code=code).first()
            kind = "test"
            if item is None:
                item = LabPanel.query.filter_by(code=code).first()
                kind = "panel"
            if item is None:
                raise ValueError("Unknown test or panel code")
            service_name = row["billing_service_name"].strip()
            if not service_name:
                raise ValueError("billing_service_name is required")
            dept_text = row["department"].strip() or "Laboratory"
            department = departments.get(dept_text.lower())
            if department is None:
                raise ValueError(f"Unknown department '{dept_text}'")
            price_text = row["price"].strip()
            if not price_text:
                raise ValueError("price is required")
            try:
                amount = Decimal(price_text)
            except InvalidOperation as exc:
                raise ValueError("price must be a non-negative number") from exc
            if amount < 0:
                raise ValueError("price must be a non-negative number")
            amount_minor = int((amount * 100).quantize(Decimal("1"), rounding=ROUND_HALF_UP))
        except ValueError as exc:
            message = str(exc)
            column = "code"
            for candidate in PRICE_HEADERS:
                if candidate in message:
                    column = candidate
                    break
            errors.append(_err("Prices", row_number, column, message))
            counts["errors"] += 1
            continue
        services = Service.query.filter_by(department_id=department.id).all()
        matched = next(
            (
                service
                for service in services
                if service.name.lower() == service_name.lower()
                or service.code.lower() == service_name.lower()
            ),
            None,
        )
        new_service = matched is None
        if new_service:
            base = re.sub(r"[^A-Za-z0-9]+", "-", code.upper()).strip("-") or "LAB"
            base_code = f"LAB-{base}"[:32]
            existing_codes = {service.code.upper() for service in services}
            service_code = base_code
            suffix = 2
            while service_code.upper() in existing_codes:
                tail = f"-{suffix}"
                service_code = f"{base_code[: 32 - len(tail)]}{tail}"
                suffix += 1
        else:
            service_code = matched.code
        current = current_price(matched.id) if matched is not None else None
        price_changed = current is None or int(current.amount_minor) != amount_minor
        link_changed = item.service_id != (matched.id if matched is not None else None)
        changed = new_service or price_changed or link_changed
        action = (
            "new"
            if new_service and item.service_id is None
            else ("changed" if changed else "unchanged")
        )
        if new_service and item.service_id is not None:
            action = "changed"
        counts[action] += 1
        plan_row = {
            "row": row_number,
            "code": code,
            "kind": kind,
            "item_id": item.id,
            "item_name": item.name,
            "department_id": department.id,
            "service_name": service_name,
            "service_id": matched.id if matched is not None else None,
            "service_code": service_code,
            "amount_minor": amount_minor,
            "existing_service": matched,
            "new_service": new_service,
            "price_changed": price_changed,
            "link_changed": link_changed,
            "changed": changed,
            "action": action,
        }
        plan_rows.append(plan_row)
        changes.append(
            {
                "sheet": "Prices",
                "row": row_number,
                "kind": kind,
                "code": code,
                "action": action,
                "service": service_name,
                "price_minor": amount_minor,
            }
        )
    return {
        "rows": plan_rows,
        "counts": counts,
        "errors": errors,
        "changes": changes,
    }


def _price_file_meta(uploads):
    return _hash_and_name(uploads)


def preview_price_import(uploads):
    plan = build_price_plan(uploads)
    name, sha256 = _price_file_meta(uploads)
    return {
        "file_name": name,
        "sha256": sha256,
        "counts": plan["counts"],
        "errors": plan["errors"],
        "warnings": [],
        "changes": plan["changes"],
    }


def confirm_price_import(uploads, actor, valid_only=False):
    plan = build_price_plan(uploads, actor)
    name, sha256 = _price_file_meta(uploads)
    if plan["errors"] and not valid_only:
        raise ApiError(
            409,
            "IMPORT_HAS_ERRORS",
            "Fix the reported errors or choose to import valid rows only",
            {"counts": plan["counts"], "errors": plan["errors"]},
        )
    from app.common.locking import lock_row

    created_services, created_prices, linked = [], [], []
    for row in plan["rows"]:
        if row["action"] == "unchanged":
            continue
        service = row["existing_service"]
        effective_from = utcnow()
        if service is None:
            service = Service(
                department_id=row["department_id"],
                name=row["service_name"],
                code=row["service_code"],
                is_active=True,
            )
            db.session.add(service)
            db.session.flush()
            record_audit(
                "service.create",
                "service",
                service.id,
                actor=actor,
                after={"name": service.name, "code": service.code, "source": "price_import"},
            )
            created_services.append(
                {
                    "id": str(service.id),
                    "name": service.name,
                    "code": service.code,
                    "department_id": str(service.department_id),
                }
            )
        previous = current_price(service.id)
        if previous is None or int(previous.amount_minor) != row["amount_minor"]:
            lock_row(Service, service.id)
            previous = current_price(service.id)
            if previous is not None:
                previous.effective_to = effective_from
                db.session.flush()
            price = ServicePrice(
                service_id=service.id,
                amount_minor=row["amount_minor"],
                currency="KES",
                effective_from=effective_from,
                reason="Bulk catalog price import",
                changed_by_id=getattr(actor, "id", None),
            )
            db.session.add(price)
            db.session.flush()
            record_audit(
                "service.price_change",
                "service_price",
                price.id,
                actor=actor,
                before={"amount_minor": previous.amount_minor if previous else None},
                after={
                    "amount_minor": price.amount_minor,
                    "reason": price.reason,
                    "source": "price_import",
                },
            )
            created_prices.append(
                {
                    "service_id": str(service.id),
                    "amount_minor": price.amount_minor,
                    "effective_from": price.effective_from.isoformat(),
                }
            )
        model = LabTest if row["kind"] == "test" else LabPanel
        item = db.session.get(model, row["item_id"])
        before = str(item.service_id) if item.service_id else None
        item.service_id = service.id
        record_audit(
            f"lab.{row['kind']}_billing_link",
            f"lab_{row['kind']}",
            item.id,
            actor=actor,
            before={"service_id": before},
            after={"service_id": str(service.id), "source": "price_import"},
        )
        linked.append({"kind": row["kind"], "code": row["code"], "service_id": str(service.id)})
    record_audit(
        "lab.catalog.price_import",
        "lab_catalog",
        None,
        actor=actor,
        after={
            "file_name": name,
            "sha256": sha256,
            "counts": plan["counts"],
            "created_services": created_services,
            "created_prices": created_prices,
            "linked": linked,
        },
    )
    db.session.commit()
    return {
        "file_name": name,
        "sha256": sha256,
        "counts": plan["counts"],
        "errors": plan["errors"],
        "warnings": [],
        "applied": {
            "created_services": created_services,
            "created_prices": created_prices,
            "linked": linked,
        },
    }
