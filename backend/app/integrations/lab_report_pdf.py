"""Official A4 laboratory report layout (LAB-15).

The renderer is deliberately pure: it receives a payload assembled from the
immutable release snapshots and hospital settings, and never reads the live
catalog. Reportlab handles pagination, repeated table headers and wrapping.
"""

import re
from io import BytesIO
from xml.sax.saxutils import escape

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.pdfgen import canvas as pdf_canvas
from reportlab.platypus import (
    Image,
    LongTable,
    Paragraph,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
)

from app.integrations.base import ProviderRejected

PAGE_WIDTH, PAGE_HEIGHT = A4
MARGIN_X = 38
MARGIN_TOP = 88
MARGIN_BOTTOM = 66
CONTENT_WIDTH = PAGE_WIDTH - MARGIN_X * 2


class NumberedCanvas(pdf_canvas.Canvas):
    """Draws "Page X of Y" after all pages are known."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._saved_page_states = []

    def showPage(self):
        self._saved_page_states.append(dict(self.__dict__))
        self._startPage()

    def save(self):
        total = len(self._saved_page_states)
        for state in self._saved_page_states:
            self.__dict__.update(state)
            self.setFont("Helvetica", 7)
            self.setFillColor(colors.black)
            self.drawRightString(
                PAGE_WIDTH - MARGIN_X,
                20,
                f"Page {self._pageNumber} of {total}",
            )
            pdf_canvas.Canvas.showPage(self)
        pdf_canvas.Canvas.save(self)


def _text(value):
    return escape("" if value is None else str(value))


def _date(value):
    if not value:
        return "—"
    text = str(value).replace("T", " ")
    return text[:16] + " UTC" if text.endswith("Z") else text[:16]


def _styles():
    sample = getSampleStyleSheet()
    return {
        "title": ParagraphStyle(
            "ReportTitle",
            parent=sample["Title"],
            fontName="Helvetica-Bold",
            fontSize=14,
            leading=17,
            spaceAfter=4,
        ),
        "small": ParagraphStyle(
            "Small",
            parent=sample["BodyText"],
            fontName="Helvetica",
            fontSize=7.5,
            leading=9,
        ),
        "body": ParagraphStyle(
            "Body",
            parent=sample["BodyText"],
            fontName="Helvetica",
            fontSize=9,
            leading=11,
        ),
        "section": ParagraphStyle(
            "Section",
            parent=sample["Heading2"],
            fontName="Helvetica-Bold",
            fontSize=10,
            leading=12,
            spaceBefore=8,
            spaceAfter=4,
        ),
        "test": ParagraphStyle(
            "Test",
            parent=sample["Heading3"],
            fontName="Helvetica-Bold",
            fontSize=9,
            leading=11,
            spaceBefore=6,
            spaceAfter=3,
        ),
        "cell": ParagraphStyle(
            "Cell",
            parent=sample["BodyText"],
            fontName="Helvetica",
            fontSize=7.5,
            leading=9,
        ),
        "cell_bold": ParagraphStyle(
            "CellBold",
            parent=sample["BodyText"],
            fontName="Helvetica-Bold",
            fontSize=7.5,
            leading=9,
        ),
    }


def _paragraph(value, style):
    return Paragraph(_text(value or ""), style)


def _header_footer(payload, logo_bytes):
    report = payload["report"]
    hospital = payload["hospital"]

    def draw(canvas, doc):
        canvas.saveState()
        canvas.setFillColor(colors.black)
        canvas.setStrokeColor(colors.black)
        x = MARGIN_X
        top = PAGE_HEIGHT - 30
        if logo_bytes:
            try:
                image = Image(BytesIO(logo_bytes), width=70, height=34)
                image.preserveAspectRatio = True
                image.drawOn(canvas, x, top - 34)
                x = MARGIN_X + 80
            except Exception:  # noqa: BLE001 - a bad logo must not block the report
                x = MARGIN_X
        canvas.setFont("Helvetica-Bold", 12)
        canvas.drawString(x, top, hospital.get("name") or "Laboratory Report")
        canvas.setFont("Helvetica", 7.5)
        lines = [hospital.get("address"), hospital.get("phone"), hospital.get("email")]
        for index, line in enumerate([line for line in lines if line][:3]):
            canvas.drawString(x, top - 12 - index * 9, str(line))
        canvas.setFont("Helvetica-Bold", 9)
        canvas.drawRightString(PAGE_WIDTH - MARGIN_X, top, "LABORATORY REPORT")
        canvas.setFont("Helvetica", 7.5)
        label = "AMENDED REPORT" if report.get("kind") == "amended" else "Official report"
        canvas.drawRightString(PAGE_WIDTH - MARGIN_X, top - 12, label)
        canvas.drawRightString(
            PAGE_WIDTH - MARGIN_X, top - 22, f"Report {report.get('reference') or '—'}"
        )
        canvas.drawRightString(
            PAGE_WIDTH - MARGIN_X,
            top - 31,
            f"Version {report.get('version_number') or '—'}",
        )
        canvas.setFont("Helvetica", 7)
        patient = payload.get("patient") or {}
        order = payload.get("order") or {}
        canvas.drawString(
            MARGIN_X,
            PAGE_HEIGHT - MARGIN_TOP + 8,
            f"Patient: {patient.get('name') or '—'} ({patient.get('patient_number') or '—'})"
            f"   ·   Visit {order.get('visit_reference') or '—'}"
            f"   ·   Order {order.get('reference') or '—'}",
        )
        canvas.setLineWidth(0.7)
        canvas.line(
            MARGIN_X,
            PAGE_HEIGHT - MARGIN_TOP + 3,
            PAGE_WIDTH - MARGIN_X,
            PAGE_HEIGHT - MARGIN_TOP + 3,
        )
        canvas.setFont("Helvetica", 7)
        canvas.drawString(
            MARGIN_X,
            28,
            "This report is valid only if it was released by the laboratory. "
            "Report content is the released snapshot; later catalog edits do not change it.",
        )
        canvas.restoreState()

    return draw


def _patient_block(payload, styles):
    patient = payload["patient"]
    order = payload["order"]
    hospital = payload["hospital"]
    rows = [
        [
            _paragraph("Patient", styles["cell_bold"]),
            _paragraph(patient.get("name"), styles["cell"]),
            _paragraph("Patient ID", styles["cell_bold"]),
            _paragraph(patient.get("patient_number"), styles["cell"]),
        ],
        [
            _paragraph("Date of birth", styles["cell_bold"]),
            _paragraph(_date(patient.get("date_of_birth")), styles["cell"]),
            _paragraph("Sex / age", styles["cell_bold"]),
            _paragraph(
                f"{patient.get('sex') or '—'} / {patient.get('age') or '—'}", styles["cell"]
            ),
        ],
        [
            _paragraph("Visit", styles["cell_bold"]),
            _paragraph(order.get("visit_reference"), styles["cell"]),
            _paragraph("Ordering doctor", styles["cell_bold"]),
            _paragraph(order.get("ordering_doctor"), styles["cell"]),
        ],
    ]
    rows.append(
        [
            _paragraph("Report date", styles["cell_bold"]),
            _paragraph(_date(payload["report"].get("generated_at")), styles["cell"]),
            _paragraph("Verification code", styles["cell_bold"]),
            _paragraph(payload["report"].get("verification_code"), styles["cell"]),
        ]
    )
    if patient.get("pregnancy") not in (None, "", "not_applicable"):
        rows.append(
            [
                _paragraph("Pregnancy status used", styles["cell_bold"]),
                _paragraph(patient.get("pregnancy"), styles["cell"]),
                _paragraph("Report version", styles["cell_bold"]),
                _paragraph(payload["report"].get("version_number"), styles["cell"]),
            ]
        )
    table = Table(rows, colWidths=[96, 180, 96, 123], hAlign="LEFT")
    table.setStyle(
        TableStyle(
            [
                ("BOX", (0, 0), (-1, -1), 0.5, colors.black),
                ("INNERGRID", (0, 0), (-1, -1), 0.25, colors.grey),
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("LEFTPADDING", (0, 0), (-1, -1), 4),
                ("RIGHTPADDING", (0, 0), (-1, -1), 4),
                ("TOPPADDING", (0, 0), (-1, -1), 2),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 2),
            ]
        )
    )
    elements = [Spacer(1, 4)]
    if hospital.get("name"):
        elements.append(Paragraph(_text(hospital["name"]), styles["title"]))
    elements.append(table)
    return elements


def _specimen_block(payload, styles):
    specimens = payload.get("specimens") or []
    if not specimens:
        return []
    rows = [
        [
            _paragraph("Accession", styles["cell_bold"]),
            _paragraph("Specimen", styles["cell_bold"]),
            _paragraph("Collected", styles["cell_bold"]),
            _paragraph("Collector", styles["cell_bold"]),
            _paragraph("Received", styles["cell_bold"]),
        ]
    ]
    for specimen in specimens:
        rows.append(
            [
                _paragraph(specimen.get("accession_id"), styles["cell"]),
                _paragraph(
                    " · ".join(
                        part
                        for part in (specimen.get("specimen_type"), specimen.get("container"))
                        if part
                    ),
                    styles["cell"],
                ),
                _paragraph(_date(specimen.get("collected_at")), styles["cell"]),
                _paragraph(specimen.get("collector"), styles["cell"]),
                _paragraph(_date(specimen.get("received_at")), styles["cell"]),
            ]
        )
    table = LongTable(rows, colWidths=[90, 135, 100, 100, 70], repeatRows=1, hAlign="LEFT")
    table.setStyle(_table_style())
    return [Paragraph("Specimen", styles["section"]), table]


def _table_style():
    return TableStyle(
        [
            ("BOX", (0, 0), (-1, -1), 0.5, colors.black),
            ("INNERGRID", (0, 0), (-1, -1), 0.25, colors.grey),
            ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#eeeeee")),
            ("VALIGN", (0, 0), (-1, -1), "TOP"),
            ("LEFTPADDING", (0, 0), (-1, -1), 3),
            ("RIGHTPADDING", (0, 0), (-1, -1), 3),
            ("TOPPADDING", (0, 0), (-1, -1), 2),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 2),
        ]
    )


def _range_text(row):
    text = row.get("range") or "—"
    if row.get("critical"):
        text = f"{text}; critical {row['critical']}"
    return text


def _results_elements(payload, styles):
    elements = []
    for department in payload.get("departments") or []:
        elements.append(Paragraph(_text(department.get("name") or "Laboratory"), styles["section"]))
        for test in department.get("tests") or []:
            meta = " · ".join(
                part
                for part in (
                    f"Catalog v{test.get('version_number')}"
                    if test.get("version_number")
                    else None,
                    "AMENDED" if test.get("amended") else None,
                    f"Panel: {test.get('panel_name')}" if test.get("panel_name") else None,
                )
                if part
            )
            elements.append(
                Paragraph(
                    _text(f"{test.get('name') or 'Test'}" + (f" ({meta})" if meta else "")),
                    styles["test"],
                )
            )
            rows = [
                [
                    _paragraph("Parameter", styles["cell_bold"]),
                    _paragraph("Result", styles["cell_bold"]),
                    _paragraph("Unit", styles["cell_bold"]),
                    _paragraph("Reference range", styles["cell_bold"]),
                    _paragraph("Flag", styles["cell_bold"]),
                ]
            ]
            for row in test.get("rows") or []:
                rows.append(
                    [
                        _paragraph(row.get("parameter"), styles["cell"]),
                        _paragraph(row.get("result"), styles["cell"]),
                        _paragraph(row.get("unit"), styles["cell"]),
                        _paragraph(_range_text(row), styles["cell"]),
                        _paragraph(row.get("flag_text"), styles["cell_bold"]),
                    ]
                )
            table = LongTable(rows, colWidths=[148, 78, 48, 151, 70], repeatRows=1, hAlign="LEFT")
            table.setStyle(_table_style())
            elements.append(table)
            for row in test.get("rows") or []:
                if row.get("comment"):
                    elements.append(
                        Paragraph(
                            _text(f"{row.get('parameter')}: {row['comment']}"),
                            styles["small"],
                        )
                    )
            for line in (test.get("interpretation"), test.get("comment")):
                if line:
                    elements.append(Paragraph(_text(line), styles["small"]))
            signoff = (
                "Performed by {performed} {performed_at}; verified by {verified} {verified_at}"
            ).format(
                performed=test.get("performed_by") or "—",
                performed_at=_date(test.get("performed_at")),
                verified=test.get("verified_by") or "—",
                verified_at=_date(test.get("verified_at")),
            )
            if test.get("self_verified"):
                signoff += " · SELF-VERIFIED"
            elements.append(Paragraph(_text(signoff), styles["small"]))
            elements.append(Spacer(1, 3))
    return elements


def build_lab_report(payload, logo_bytes=None):
    """Return (pdf_bytes, page_count). Raises ProviderRejected on a failed build."""
    try:
        buffer = BytesIO()
        styles = _styles()
        doc = SimpleDocTemplate(
            buffer,
            pagesize=A4,
            leftMargin=MARGIN_X,
            rightMargin=MARGIN_X,
            topMargin=MARGIN_TOP,
            bottomMargin=MARGIN_BOTTOM,
            pageCompression=0,
            title=f"Laboratory report {payload['report'].get('reference') or ''}",
            author=payload.get("hospital", {}).get("name") or "MediFlow",
        )
        draw = _header_footer(payload, logo_bytes)
        story = _patient_block(payload, styles)
        story.extend(_specimen_block(payload, styles))
        story.extend(_results_elements(payload, styles))
        story.append(
            Paragraph(
                _text(f"Verification code: {payload['report'].get('verification_code') or '—'}"),
                styles["small"],
            )
        )
        doc.build(story, onFirstPage=draw, onLaterPages=draw, canvasmaker=NumberedCanvas)
        pdf = buffer.getvalue()
        pages = len(re.findall(rb"/Type\s*/Page\b(?!s)", pdf))
        return pdf, max(pages, 1)
    except ProviderRejected:
        raise
    except Exception as exc:  # noqa: BLE001 - map renderer failures to a provider error
        raise ProviderRejected(f"Could not build the laboratory report: {exc}") from exc
