"""Minimal, safe XLSX/CSV helpers for catalog bulk import/export.

Pure standard library: xlsx files are read/written as OOXML zip packages.
Spreadsheet cells are treated as plain text: formulas are never evaluated and
macros are never executed. Text cells are neutralized against spreadsheet
formula injection on export and restored to plain text on import.
"""

from __future__ import annotations

import csv
import io
import posixpath
import re
import zipfile
from xml.etree import ElementTree as ET
from xml.sax.saxutils import escape

DANGEROUS_PREFIXES = ("=", "+", "-", "@")
_CELL_REF = re.compile(r"([A-Za-z]+)([0-9]+)")
ILLEGAL_XML = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f]")


class SpreadsheetError(Exception):
    """A malformed or unsupported spreadsheet file."""


def safe_export_text(value) -> str:
    """Neutralize spreadsheet formula injection for every exported text cell."""
    if value is None:
        return ""
    text = ILLEGAL_XML.sub("", str(value))
    if text.startswith(DANGEROUS_PREFIXES):
        return "'" + text
    return text


def clean_import_text(value) -> str:
    """Treat imported cells as plain text; reverse our export neutralization."""
    if value is None:
        return ""
    text = str(value).strip()
    if len(text) > 1 and text[0] == "'" and text[1] in DANGEROUS_PREFIXES:
        return text[1:]
    return text


def _column_letters(index: int) -> str:
    letters = ""
    while index > 0:
        index, remainder = divmod(index - 1, 26)
        letters = chr(65 + remainder) + letters
    return letters


def _column_index(letters: str) -> int:
    number = 0
    for char in letters.upper():
        number = number * 26 + (ord(char) - 64)
    return number


def _clean_xml_text(value) -> str:
    return ILLEGAL_XML.sub("", str(value or ""))


def _cell_xml(ref: str, value) -> str:
    if value is None:
        return ""
    if isinstance(value, bool):
        value = "yes" if value else "no"
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return f'<c r="{ref}"><v>{value}</v></c>'
    text = escape(safe_export_text(value), {'"': "&quot;"})
    return f'<c r="{ref}" t="inlineStr"><is><t xml:space="preserve">{text}</t></is></c>'


def _sheet_xml(rows: list[list]) -> bytes:
    parts = [
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>',
        '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">',
        "<sheetData>",
    ]
    for row_index, row in enumerate(rows, start=1):
        cells = []
        for column_index, value in enumerate(row or [], start=1):
            if value is None:
                continue
            ref = f"{_column_letters(column_index)}{row_index}"
            cell = _cell_xml(ref, value)
            if cell:
                cells.append(cell)
        if cells:
            parts.append(f'<row r="{row_index}">{"".join(cells)}</row>')
    parts.append("</sheetData></worksheet>")
    return "".join(parts).encode("utf-8")


def _sanitize_sheet_name(name: str) -> str:
    cleaned = re.sub(r"[\[\]:*?/\\]", "_", str(name)).strip() or "Sheet"
    return cleaned[:31]


def write_xlsx(sheets: list[tuple[str, list[list]]]) -> bytes:
    """Build a minimal multi-sheet .xlsx workbook from plain rows."""
    names = [_sanitize_sheet_name(name) for name, _ in sheets]
    if len(set(names)) != len(names):
        raise SpreadsheetError("Sheet names must be unique")
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as package:
        content_types = [
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>',
            '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">',
            '<Default Extension="rels" '
            'ContentType="application/vnd.openxmlformats-package.relationships+xml"/>',
            '<Default Extension="xml" ContentType="application/xml"/>',
            '<Override PartName="/xl/workbook.xml" '
            'ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>',
            '<Override PartName="/xl/styles.xml" '
            'ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml"/>',
        ]
        for index in range(1, len(sheets) + 1):
            content_types.append(
                f'<Override PartName="/xl/worksheets/sheet{index}.xml" '
                'ContentType="application/vnd.openxmlformats-officedocument.'
                'spreadsheetml.worksheet+xml"/>'
            )
        content_types.append("</Types>")
        package.writestr("[Content_Types].xml", "".join(content_types))

        package.writestr(
            "_rels/.rels",
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Id="rId1" '
            'Type="http://schemas.openxmlformats.org/officeDocument/2006/'
            'relationships/officeDocument" '
            'Target="xl/workbook.xml"/></Relationships>',
        )

        workbook = [
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>',
            '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
            'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">',
            "<sheets>",
        ]
        for index, name in enumerate(names, start=1):
            workbook.append(f'<sheet name="{escape(name)}" sheetId="{index}" r:id="rId{index}"/>')
        workbook.append("</sheets></workbook>")
        package.writestr("xl/workbook.xml", "".join(workbook))

        rels = [
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>',
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">',
        ]
        for index in range(1, len(sheets) + 1):
            rels.append(
                f'<Relationship Id="rId{index}" '
                'Type="http://schemas.openxmlformats.org/officeDocument/2006/'
                'relationships/worksheet" '
                f'Target="worksheets/sheet{index}.xml"/>'
            )
        rels.append(
            f'<Relationship Id="rId{len(sheets) + 1}" '
            'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" '
            'Target="styles.xml"/>'
        )
        rels.append("</Relationships>")
        package.writestr("xl/_rels/workbook.xml.rels", "".join(rels))

        package.writestr(
            "xl/styles.xml",
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<styleSheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
            '<fonts count="1"><font><sz val="11"/><name val="Calibri"/></font></fonts>'
            '<fills count="2"><fill><patternFill patternType="none"/></fill>'
            '<fill><patternFill patternType="gray125"/></fill></fills>'
            '<borders count="1"><border/></borders>'
            '<cellStyleXfs count="1"><xf/></cellStyleXfs>'
            '<cellXfs count="1"><xf/></cellXfs>'
            "</styleSheet>",
        )

        for index, (_, rows) in enumerate(sheets, start=1):
            package.writestr(f"xl/worksheets/sheet{index}.xml", _sheet_xml(rows))
    return buffer.getvalue()


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def _shared_strings(package: zipfile.ZipFile) -> list[str]:
    try:
        raw = package.read("xl/sharedStrings.xml")
    except KeyError:
        return []
    root = ET.fromstring(raw)
    strings = []
    for item in root:
        if _local(item.tag) != "si":
            continue
        strings.append("".join(node.text or "" for node in item.iter() if _local(node.tag) == "t"))
    return strings


def _sheet_targets(package: zipfile.ZipFile) -> list[tuple[str, str]]:
    try:
        workbook_xml = package.read("xl/workbook.xml")
        rels_xml = package.read("xl/_rels/workbook.xml.rels")
    except KeyError as exc:
        raise SpreadsheetError("Not a valid XLSX workbook") from exc
    rels = {}
    rels_root = ET.fromstring(rels_xml)
    for rel in rels_root:
        if _local(rel.tag) != "Relationship":
            continue
        rels[rel.attrib.get("Id")] = rel.attrib.get("Target", "")
    sheets = []
    workbook_root = ET.fromstring(workbook_xml)
    for node in workbook_root.iter():
        if _local(node.tag) != "sheet":
            continue
        name = node.attrib.get("name", "")
        rel_id = None
        for key, value in node.attrib.items():
            if key.endswith("}id"):
                rel_id = value
                break
        target = rels.get(rel_id)
        if not target:
            raise SpreadsheetError(f"Sheet {name} has no target")
        target = target.lstrip("/")
        if not target.startswith("xl/"):
            target = posixpath.normpath(posixpath.join("xl", target))
        sheets.append((name, target))
    return sheets


def _cell_text(cell, shared: list[str]) -> str:
    kind = cell.attrib.get("t", "")
    formula = None
    for child in cell:
        if _local(child.tag) == "f":
            formula = child.text or ""
            break
    if formula is not None:
        # Never evaluate formulas: keep the formula source as plain text.
        return "=" + _clean_xml_text(formula)
    if kind == "inlineStr":
        return "".join(node.text or "" for node in cell.iter() if _local(node.tag) == "t")
    value = None
    for child in cell:
        if _local(child.tag) == "v":
            value = child.text or ""
            break
    if value is None:
        return ""
    if kind == "s":
        try:
            return shared[int(value)]
        except (ValueError, IndexError) as exc:
            raise SpreadsheetError("Invalid shared string reference") from exc
    if kind == "b":
        return "TRUE" if value == "1" else "FALSE"
    return value


def read_xlsx_numbered(data: bytes) -> dict[str, list[tuple[int, list[str]]]]:
    """Read all sheets as plain text rows with their actual 1-based row numbers."""
    if not data.startswith(b"PK"):
        raise SpreadsheetError("Not a valid XLSX file")
    try:
        package = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile as exc:
        raise SpreadsheetError("Not a valid XLSX file") from exc
    with package:
        shared = _shared_strings(package)
        sheets: dict[str, list[tuple[int, list[str]]]] = {}
        for name, target in _sheet_targets(package):
            try:
                raw = package.read(target)
            except KeyError as exc:
                raise SpreadsheetError(f"Missing worksheet for {name}") from exc
            try:
                root = ET.fromstring(raw)
            except ET.ParseError as exc:
                raise SpreadsheetError(f"Invalid worksheet XML for {name}") from exc
            rows: list[tuple[int, list[str]]] = []
            next_row = 1
            for row in root.iter():
                if _local(row.tag) != "row":
                    continue
                try:
                    row_number = int(row.attrib.get("r", next_row))
                except ValueError:
                    row_number = next_row
                if row_number <= 0 or row_number > 1_000_000:
                    raise SpreadsheetError(f"Invalid row number in {name}")
                values: list[str] = []
                for cell in row:
                    if _local(cell.tag) != "c":
                        continue
                    ref = cell.attrib.get("r", "")
                    match = _CELL_REF.match(ref)
                    col = _column_index(match.group(1)) if match else len(values) + 1
                    if col > 200:
                        raise SpreadsheetError(f"Too many columns in {name}")
                    while len(values) < col - 1:
                        values.append("")
                    text = _cell_text(cell, shared)
                    if len(values) == col - 1:
                        values.append(text)
                    else:
                        values[col - 1] = text
                rows.append((row_number, values))
                next_row = row_number + 1
            sheets[name] = rows
        return sheets


def read_xlsx(data: bytes) -> dict[str, list[list[str]]]:
    """Read all sheets as plain text rows."""
    return {name: [values for _, values in rows] for name, rows in read_xlsx_numbered(data).items()}


def read_csv_files(files: list[tuple[str, bytes]]) -> dict[str, list[tuple[int, list[str]]]]:
    """Read a set of CSV files (named by sheet) or one CSV with a `sheet` column."""
    if len(files) > 1:
        sheets = {}
        for filename, data in files:
            text = _decode_csv(data)
            name = _sheet_from_filename(filename)
            rows = list(csv.reader(io.StringIO(text)))
            sheets[name] = [(index, row) for index, row in enumerate(rows, start=1)]
        return sheets
    if not files:
        raise SpreadsheetError("No CSV file was uploaded")
    filename, data = files[0]
    text = _decode_csv(data)
    rows = list(csv.reader(io.StringIO(text)))
    if not rows:
        raise SpreadsheetError("The CSV file is empty")
    header = [cell.strip() for cell in rows[0]]
    if header and header[0].lower() == "sheet":
        return _parse_single_csv_sheets(rows)
    stem = _sheet_from_filename(filename)
    return {stem: [(index, row) for index, row in enumerate(rows, start=1)]}


def _parse_single_csv_sheets(rows: list[list[str]]) -> dict[str, list[tuple[int, list[str]]]]:
    """Parse one CSV holding several sheets.

    Each sheet starts with a header row ``sheet,<sheet name>,__header__,<columns>``;
    subsequent rows start with ``sheet,<sheet name>,<cells>...``.
    """
    sheets: dict[str, list[tuple[int, list[str]]]] = {}
    for line_number, row in enumerate(rows, start=1):
        if not row or not row[0].strip():
            continue
        if row[0].strip().lower() != "sheet":
            raise SpreadsheetError(f"CSV row {line_number}: expected a leading 'sheet' column")
        name = row[1].strip() if len(row) > 1 else ""
        if not name:
            raise SpreadsheetError(f"CSV row {line_number}: missing sheet name")
        cells = row[3:] if len(row) > 2 and row[2] == "__header__" else row[2:]
        if len(row) > 2 and row[2] == "__header__":
            sheets[name] = [(line_number, cells)]
        else:
            if name not in sheets:
                raise SpreadsheetError(f"CSV row {line_number}: sheet {name} has no header row")
            sheets[name].append((line_number, cells))
    return sheets


def _decode_csv(data: bytes) -> str:
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise SpreadsheetError("CSV files must be UTF-8 text") from exc


def _sheet_from_filename(filename: str) -> str:
    base = posixpath.basename(filename or "")
    stem = base.rsplit(".", 1)[0]
    return stem.strip()


def write_csv_sheets(sheets: list[tuple[str, list[list]]]) -> bytes:
    """Write all sheets into one CSV with a leading `sheet` column.

    Header rows use ``sheet,<name>,__header__,<columns...>`` and data rows use
    ``sheet,<name>,<cells...>``. Text cells use the same injection protection.
    """
    buffer = io.StringIO()
    writer = csv.writer(buffer, lineterminator="\n")
    for name, rows in sheets:
        if not rows:
            continue
        writer.writerow(
            [
                "sheet",
                name,
                "__header__",
                *[
                    safe_export_text(value)
                    if isinstance(value, str) or value is None
                    else str(value)
                    for value in rows[0]
                ],
            ]
        )
        for row in rows[1:]:
            cells = [
                safe_export_text(value) if isinstance(value, str) or value is None else str(value)
                for value in row
            ]
            writer.writerow(["sheet", name, *cells])
    return buffer.getvalue().encode("utf-8")
