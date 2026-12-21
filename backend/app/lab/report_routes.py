"""Official lab report APIs, doctor sharing and the patient's lab-results view."""

from flask import Response

from app.common.decorators import auth_required, current_user
from app.common.enums import Role
from app.common.errors import not_found
from app.common.permissions import patient_profile_for_user
from app.common.responses import ok
from app.extensions import db
from app.lab import orders, reports
from app.lab import permissions as P
from app.lab.report_models import LabReport
from app.lab.routes import _body, bp


def _order(order_id):
    return orders.get_order_for(order_id, current_user(), "view")


def _report(report_id):
    report = db.session.get(LabReport, report_id)
    if report is None:
        raise not_found("Lab report not found")
    return report


def _pdf(report, user):
    data = reports.report_bytes(report)
    return Response(
        data,
        mimetype="application/pdf",
        headers={
            "Content-Disposition": f'inline; filename="{report.reference}.pdf"',
            "X-Content-Type-Options": "nosniff",
            "Cache-Control": "no-store",
        },
    )


# --- report metadata and download -------------------------------------------------------


@bp.get("/lab/orders/<uuid:order_id>/reports")
@auth_required(*P.REPORT_VIEW)
def list_order_reports(order_id):
    order = _order(order_id)
    return ok(
        {"items": [reports.serialize_report(item) for item in reports.reports_for_order(order.id)]}
    )


@bp.get("/lab/orders/<uuid:order_id>/report")
@auth_required(*P.REPORT_VIEW)
def latest_order_report(order_id):
    order = _order(order_id)
    report = reports.latest_report(order.id)
    if report is None:
        raise not_found("No report has been generated for this order yet")
    return ok(reports.serialize_report(report))


@bp.get("/lab/orders/<uuid:order_id>/report/pdf")
@auth_required(*P.REPORT_VIEW)
def order_report_pdf(order_id):
    order = _order(order_id)
    report = reports.ensure_report_for_order(order, current_user())
    allowed = reports.report_for_download(report.id, current_user(), action="print")
    from app.common.audit import record_audit

    record_audit("lab.report_download", "lab_report", allowed.id, actor=current_user())
    db.session.commit()
    return _pdf(allowed, current_user())


@bp.get("/lab/reports/<uuid:report_id>")
@auth_required(*P.REPORT_VIEW)
def get_report(report_id):
    report = reports.report_for_download(report_id, current_user())
    return ok(reports.serialize_report(report))


@bp.get("/lab/reports/<uuid:report_id>/pdf")
@auth_required(*P.REPORT_VIEW)
def report_pdf(report_id):
    report = reports.report_for_download(report_id, current_user(), action="export")
    from app.common.audit import record_audit

    record_audit("lab.report_download", "lab_report", report.id, actor=current_user())
    db.session.commit()
    return _pdf(report, current_user())


@bp.get("/lab/reports/verify/<string:code>")
def verify_report(code):
    # Public-safe: no patient data, only whether this printed code is valid.
    return ok(reports.verify_code(code))


# --- sharing ----------------------------------------------------------------------------


@bp.post("/lab/orders/<uuid:order_id>/share")
@auth_required(Role.DOCTOR, Role.ADMIN)
def share_order(order_id):
    order = _order(order_id)
    share = reports.share_order(order, _body(), current_user())
    return ok(reports.serialize_share(share))


@bp.post("/lab/orders/<uuid:order_id>/unshare")
@auth_required(Role.DOCTOR, Role.ADMIN)
def unshare_order(order_id):
    order = _order(order_id)
    return ok(reports.unshare_order(order, _body(), current_user()))


@bp.post("/lab/orders/<uuid:order_id>/report/resend")
@auth_required(Role.DOCTOR, Role.ADMIN)
def resend_report_notice(order_id):
    order = _order(order_id)
    report = reports.latest_report(order.id) or reports.ensure_report_for_order(
        order, current_user()
    )
    share = reports.resend_notice(order, report, current_user())
    return ok(reports.serialize_share(share))


# --- patient portal ---------------------------------------------------------------------


@bp.get("/patients/me/lab-reports")
@auth_required(Role.PATIENT)
def my_lab_reports():
    from app.common.audit import record_audit

    profile = patient_profile_for_user(current_user())
    if profile is None:
        raise not_found("Patient profile not found")
    record_audit(
        "lab.report_list_own",
        "patient",
        profile.id,
        actor=current_user(),
    )
    db.session.commit()
    return ok({"items": reports.patient_reports(profile.id)})


@bp.get("/patients/me/lab-reports/<uuid:report_id>/pdf")
@auth_required(Role.PATIENT)
def my_lab_report_pdf(report_id):
    from app.common.audit import record_audit

    report = reports.report_for_download(report_id, current_user())
    record_audit("lab.report_download_own", "lab_report", report.id, actor=current_user())
    db.session.commit()
    return _pdf(report, current_user())
