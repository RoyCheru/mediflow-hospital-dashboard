"""Lab phase 4: official reports, sharing, patient access and amendments."""

import hashlib
import uuid

import pytest
from sqlalchemy.exc import SQLAlchemyError

from app.audit.models import AuditLog
from app.common.enums import Role
from app.extensions import db
from app.lab.order_models import ItemStatus
from app.lab.report_models import LabReport
from app.lab.result_models import LabResult, ResultStatus
from app.notifications.models import Notification
from tests.test_lab_orders import _pay
from tests.test_lab_results import (
    _call,
    _complete,
    _in_processing,
    _ok,
    _post,
    _release,
    _save,
)
from tests.test_lab_results import lab as _lab_fixture

# Make the shared phase 3 lab fixture available to this module without importing
# the name ``lab`` (which would read as a redefinition of every test parameter).
globals()["lab"] = _lab_fixture


def _order(client, token, order_id):
    return _ok(*_call(client, token, "get", f"/lab/orders/{order_id}"))


def _patient_reports(client, token):
    return _ok(*_call(client, token, "get", "/patients/me/lab-reports"))


def _share(client, token, order_id, body=None, status=200):
    return _post(client, token, f"/lab/orders/{order_id}/share", body or {}, status=status)


def _unshare(client, token, order_id, reason):
    return _post(client, token, f"/lab/orders/{order_id}/unshare", {"reason": reason})


def _download(client, token, path):
    response = client.get(path, headers={"Authorization": f"Bearer {token}"})
    return response


def test_release_generates_an_immutable_report_from_snapshots(client, lab):
    from app.lab import reports
    from app.lab.models import LabParameter, LabReferenceRange

    token = lab["tokens"]["doctor"]
    order, item_id = _in_processing(client, lab)
    _release(client, lab, item_id, k=4.2)
    order = _order(client, token, order["id"])
    report = order["report"]
    assert report and report["version_number"] == 1
    stored = db.session.get(LabReport, uuid.UUID(report["id"]))
    assert stored.sha256 == report["sha256"]
    assert stored.byte_size > 1000
    assert stored.page_count >= 1
    data = reports.report_bytes(stored)
    assert hashlib.sha256(data).hexdigest() == stored.sha256
    assert data.startswith(b"%PDF-")
    assert b"Potassium" in data
    assert b"Page 1 of" in data

    # The live catalog can be edited; a regenerated payload still uses the
    # release snapshot stored on the result rows.
    parameter = LabParameter.query.filter_by(code="k").order_by(LabParameter.id).first()
    range_ = LabReferenceRange.query.filter_by(parameter_id=parameter.id).first()
    range_.low = 99
    range_.high = 100
    parameter.unit = "wrong-unit"
    db.session.commit()
    payload = reports.build_payload(db.session.get(reports.LabOrder, uuid.UUID(order["id"])))
    result = payload["departments"][0]["tests"][0]["rows"][0]
    assert result["unit"] == "mmol/L"
    assert "3.5" in result["range"]
    assert "99" not in result["range"]

    # Existing report bytes are not touched by another generation.
    before = reports.report_bytes(stored)
    second = reports.generate_for_order(
        db.session.get(reports.LabOrder, uuid.UUID(order["id"])), None
    )
    assert second.version_number == 2
    assert reports.report_bytes(stored) == before
    assert second.storage_key != stored.storage_key

    stored.reference = "CHANGED"
    with pytest.raises(SQLAlchemyError):
        db.session.commit()
    db.session.rollback()


def test_report_verification_endpoint_returns_no_patient_data(client, lab):
    token = lab["tokens"]["doctor"]
    order, item_id = _in_processing(client, lab)
    _release(client, lab, item_id)
    report = _order(client, token, order["id"])["report"]
    valid = client.get(f"/api/v1/lab/reports/verify/{report['verification_code']}")
    assert valid.status_code == 200
    payload = valid.get_json()["data"]
    assert payload["valid"] is True
    assert payload["report_id"] == report["reference"]
    assert set(payload) == {"valid", "report_id", "released_at"}
    invalid = client.get("/api/v1/lab/reports/verify/NOT-A-CODE")
    assert invalid.get_json()["data"] == {"valid": False}


def test_doctor_shares_own_report_and_patient_can_download(client, lab):
    doctor = lab["tokens"]["doctor"]
    patient = lab["tokens"]["patient"]
    order, item_id = _in_processing(client, lab)
    _release(client, lab, item_id)
    report = _order(client, doctor, order["id"])["report"]
    assert _patient_reports(client, patient)["items"] == []
    denied = _download(client, patient, f"/api/v1/patients/me/lab-reports/{report['id']}/pdf")
    assert denied.status_code == 403

    share = _share(
        client,
        doctor,
        order["id"],
        {"comment": "Please review these results with me at the next visit."},
    )
    assert share["on_behalf"] is False
    items = _patient_reports(client, patient)["items"]
    assert len(items) == 1
    assert items[0]["current"] is True and items[0]["superseded"] is False
    assert items[0]["comment"].startswith("Please review")
    downloaded = _download(client, patient, f"/api/v1/patients/me/lab-reports/{report['id']}/pdf")
    assert downloaded.status_code == 200 and downloaded.data.startswith(b"%PDF-")

    # A second patient's token cannot see it.
    from tests.conftest import make_user

    other = make_user(
        "other.patient@test.local",
        "0700000099",
        "OtherPatient123!",
        Role.PATIENT,
        "Other",
        "Patient",
    )
    db.session.commit()
    from tests.conftest import login

    other_token = login(client, "other.patient@test.local", "OtherPatient123!")
    assert _download(
        client, other_token, f"/api/v1/lab/reports/{report['id']}/pdf"
    ).status_code in (403, 404)

    # The patient notice contains no test name or value.
    note = Notification.query.filter_by(
        recipient_user_id=other.id, event_type="lab.report_shared"
    ).first()
    assert note is None
    patient_note = Notification.query.filter_by(
        recipient_user_id=lab["ids"]["patient_user_id"], event_type="lab.report_shared"
    ).first()
    assert patient_note is not None
    assert "Potassium" not in patient_note.body and "4.2" not in patient_note.body

    _unshare(client, doctor, order["id"], "Patient asked to review with the doctor first")
    assert _patient_reports(client, patient)["items"] == []
    assert (
        _download(
            client, patient, f"/api/v1/patients/me/lab-reports/{report['id']}/pdf"
        ).status_code
        == 403
    )
    assert AuditLog.query.filter_by(action="lab.report_unshared").count() >= 1


def test_sensitive_report_requires_explicit_names_and_admin_cannot_share(client, lab):
    doctor = lab["tokens"]["doctor"]
    admin = lab["tokens"]["admin"]
    order, item_id = _in_processing(client, lab, key="hiv")
    _release(client, lab, item_id)
    item = db.session.get(
        __import__("app.lab.order_models", fromlist=["LabOrderItem"]).LabOrderItem,
        uuid.UUID(item_id),
    )
    _share(client, doctor, order["id"], status=422)
    _share(
        client, admin, order["id"], {"reason": "Admin cannot share restricted tests"}, status=403
    )
    shared = _post(
        client,
        doctor,
        f"/lab/orders/{order['id']}/share",
        {"sensitive_item_ids": [str(item.id)]},
        status=200,
    )
    assert shared["sensitive_item_ids"] == [str(item.id)]


def test_critical_report_sharing_requires_contact_confirmation(client, lab):
    doctor = lab["tokens"]["doctor"]
    order, item_id = _in_processing(client, lab)
    _complete(client, lab["tokens"]["technician"], item_id, k=7.2)
    _post(client, lab["tokens"]["technician"], f"/lab/items/{item_id}/submit")
    _post(
        client,
        lab["tokens"]["technician"],
        f"/lab/items/{item_id}/communications",
        {
            "notified_name": "Dr Demo",
            "notified_role": "ordering doctor",
            "method": "phone",
            "read_back_confirmed": True,
        },
        status=201,
    )
    _post(client, lab["tokens"]["senior"], f"/lab/items/{item_id}/verify")
    _share(client, doctor, order["id"], status=422)
    # The critical confirmation alone is enough for a non-sensitive report.
    _share(client, doctor, order["id"], {"critical_contact_confirmed": True})


def test_amendment_requires_a_senior_and_a_different_verifier(client, lab):
    doctor = lab["tokens"]["doctor"]
    patient = lab["tokens"]["patient"]
    senior = lab["tokens"]["senior"]
    senior2 = lab["tokens"]["senior2"]
    order, item_id = _in_processing(client, lab)
    _release(client, lab, item_id, k=4.2)
    first_report = _order(client, doctor, order["id"])["report"]
    _share(client, doctor, order["id"], {"comment": "Original report"})

    _post(
        client,
        lab["tokens"]["technician"],
        f"/lab/items/{item_id}/amendments",
        {"reason_code": "transcription_error", "reason": "The value was transcribed incorrectly"},
        status=403,
    )
    _post(
        client,
        senior,
        f"/lab/items/{item_id}/amendments",
        {"reason_code": "not-a-code", "reason": "The value was transcribed incorrectly"},
        status=422,
    )
    amendment = _post(
        client,
        senior,
        f"/lab/items/{item_id}/amendments",
        {"reason_code": "transcription_error", "reason": "The value was transcribed incorrectly"},
        status=201,
    )
    assert amendment["to_version"] == 2
    _ok(
        *_call(
            client,
            lab["tokens"]["technician"],
            "put",
            f"/lab/amendments/{amendment['id']}/results",
            {"results": [{"code": "k", "value": 4.4}]},
        )
    )
    _post(client, lab["tokens"]["technician"], f"/lab/amendments/{amendment['id']}/submit")
    response, _ = _call(client, senior, "post", f"/lab/amendments/{amendment['id']}/verify", {})
    assert response.status_code == 403
    assert response.get_json()["error"]["code"] == "LAB_SELF_VERIFICATION"
    verified = _post(client, senior2, f"/lab/amendments/{amendment['id']}/verify")
    assert verified["amendment"]["status"] == "verified"
    item = db.session.get(
        __import__("app.lab.order_models", fromlist=["LabOrderItem"]).LabOrderItem,
        uuid.UUID(item_id),
    )
    assert item.status == ItemStatus.AMENDED
    versions = LabResult.query.filter_by(item_id=item.id, status=ResultStatus.RELEASED).all()
    assert {row.version_number for row in versions} == {1, 2}
    old = next(row for row in versions if row.version_number == 1 and row.parameter_code == "k")
    assert old.snapshot["display_value"] == "4.2"
    new = next(row for row in versions if row.version_number == 2 and row.parameter_code == "k")
    assert new.snapshot["display_value"] == "4.4"

    history = _ok(*_call(client, senior, "get", f"/lab/items/{item_id}/result-versions"))
    assert [entry["version_number"] for entry in history["items"]] == [2, 1]
    assert history["items"][0]["amendment"]["reason_code"] == "transcription_error"

    order_after = _order(client, doctor, order["id"])
    assert order_after["report"]["version_number"] == 2
    assert order_after["report"]["amended"] is True
    assert order_after["report"]["supersedes"] == first_report["reference"]
    reports = _patient_reports(client, patient)["items"]
    assert len(reports) == 2
    assert reports[0]["amended"] is True and reports[0]["current"] is True
    assert reports[1]["superseded"] is True
    amended_note = Notification.query.filter_by(
        recipient_user_id=lab["ids"]["doctor_user_id"], event_type="lab.report_amended"
    ).first()
    assert amended_note is not None
    assert "Potassium" not in amended_note.body and "4.4" not in amended_note.body


def test_pdf_layout_handles_one_and_eighty_results():
    from app.integrations.lab_report_pdf import build_lab_report

    def payload(rows):
        return {
            "hospital": {
                "name": "Test Hospital",
                "address": "Road",
                "phone": "1",
                "email": "a@b.c",
            },
            "report": {
                "reference": "LAB-RPT-2026-000001",
                "verification_code": "ABCDEF",
                "version_number": 1,
                "kind": "original",
                "generated_at": "2026-12-10T10:00:00Z",
            },
            "patient": {
                "name": "Patient One",
                "patient_number": "MF-1",
                "date_of_birth": "1990-01-01",
                "sex": "FEMALE",
                "age": "36 y",
            },
            "order": {
                "reference": "ORDER1",
                "visit_reference": "VISIT1",
                "ordering_doctor": "Dr Demo",
            },
            "specimens": [
                {
                    "accession_id": "LAB-20261210-0001",
                    "specimen_type": "Serum",
                    "collected_at": "2026-12-10T09:00:00Z",
                    "collector": "Tech",
                    "received_at": "2026-12-10T09:10:00Z",
                }
            ],
            "departments": [
                {
                    "name": "Biochemistry",
                    "tests": [
                        {
                            "name": "Long panel",
                            "version_number": 1,
                            "rows": rows,
                            "performed_by": "Tech",
                            "verified_by": "Senior",
                            "performed_at": "2026-12-10T09:20:00Z",
                            "verified_at": "2026-12-10T09:30:00Z",
                        }
                    ],
                }
            ],
        }

    row = {
        "parameter": "Potassium",
        "result": "4.2",
        "unit": "mmol/L",
        "range": "3.5 – 5.1",
        "flag": "normal",
        "flag_text": "Normal",
    }
    one, one_pages = build_lab_report(payload([row]))
    assert one.startswith(b"%PDF-") and one_pages == 1
    many_rows = [{**row, "parameter": f"Parameter {index}"} for index in range(80)]
    many, many_pages = build_lab_report(payload(many_rows))
    assert many_pages > 1
    assert b"Page 1 of" in many and b"Reference range" in many


def test_staggered_release_creates_a_new_report_version(client, lab):
    doctor = lab["tokens"]["doctor"]
    technician = lab["tokens"]["technician"]
    senior = lab["tokens"]["senior"]
    chem = lab["tests"]["chem"]["id"]
    diff = lab["tests"]["diff"]["id"]
    order = _post(
        client,
        doctor,
        "/lab/orders",
        {
            "visit_id": lab["visit"]["id"],
            "priority": "routine",
            "items": [{"kind": "test", "id": chem}, {"kind": "test", "id": diff}],
        },
        status=201,
    )
    order = _post(client, doctor, f"/lab/orders/{order['id']}/sign")
    invoice = order["invoice"]
    _pay(client, lab, invoice["id"], invoice["total_minor"])
    specimen = order["specimens"][0]["id"]
    for step in ("collect", "receive", "process"):
        _post(client, technician, f"/lab/specimens/{specimen}/{step}")
    chem_item = next(item["id"] for item in order["items"] if item["code"] == "CHEM1")
    diff_item = next(item["id"] for item in order["items"] if item["code"] == "DIFF1")

    _release(client, lab, chem_item)
    first = _order(client, doctor, order["id"])["report"]
    assert first["version_number"] == 1

    _save(
        client,
        technician,
        diff_item,
        [
            {"code": "n_pct", "value": 60},
            {"code": "l_pct", "value": 30},
            {"code": "m_pct", "value": 10},
        ],
    )
    _post(client, technician, f"/lab/items/{diff_item}/submit")
    _post(client, senior, f"/lab/items/{diff_item}/verify")
    second = _order(client, doctor, order["id"])["report"]
    assert second["version_number"] == 2
    assert second["supersedes"] == first["reference"]
    assert second["id"] != first["id"]


def test_admin_can_share_non_sensitive_on_behalf_and_cannot_download_sensitive(client, lab):
    doctor = lab["tokens"]["doctor"]
    admin = lab["tokens"]["admin"]
    order, item_id = _in_processing(client, lab)
    _release(client, lab, item_id)
    report = _order(client, doctor, order["id"])["report"]
    admin_share = _share(
        client,
        admin,
        order["id"],
        {"reason": "Doctor is unavailable and asked the desk to release it"},
    )
    assert admin_share["on_behalf"] is True
    assert admin_share["reason"].startswith("Doctor is unavailable")
    # Admin may read a non-restricted report PDF.
    assert _download(client, admin, f"/api/v1/lab/reports/{report['id']}/pdf").status_code == 200

    sensitive_order, sensitive_item = _in_processing(client, lab, key="hiv")
    _release(client, lab, sensitive_item)
    sensitive_report = _order(client, doctor, sensitive_order["id"])["report"]
    assert (
        _download(client, admin, f"/api/v1/lab/reports/{sensitive_report['id']}/pdf").status_code
        == 403
    )


def test_admin_hospital_profile_sets_the_report_letterhead(client, lab):
    from io import BytesIO

    from PIL import Image

    admin = lab["tokens"]["admin"]
    blank = _ok(*_call(client, admin, "get", "/admin/hospital-profile"))
    assert blank["name"] == "" and blank["address"] == ""
    updated = _ok(
        *_call(
            client,
            admin,
            "patch",
            "/admin/hospital-profile",
            {"name": "Test Hospital", "address": "1 Example Road", "phone": "0700000000"},
        )
    )
    assert updated["name"] == "Test Hospital"
    denied, _ = _call(
        client, lab["tokens"]["doctor"], "patch", "/admin/hospital-profile", {"name": "No"}
    )
    assert denied.status_code == 403

    image = BytesIO()
    Image.new("RGB", (120, 40), "white").save(image, format="PNG")
    image.seek(0)
    response = client.post(
        "/api/v1/admin/hospital-profile/logo",
        data={"file": (image, "logo.png")},
        headers={"Authorization": f"Bearer {admin}"},
        content_type="multipart/form-data",
    )
    assert response.status_code == 200, response.get_json()
    assert response.get_json()["data"]["logo_configured"] is True
    from app.lab import reports

    order, item_id = _in_processing(client, lab)
    _release(client, lab, item_id)
    payload = reports.build_payload(db.session.get(reports.LabOrder, uuid.UUID(order["id"])))
    assert payload["hospital"]["name"] == "Test Hospital"
    assert payload["hospital"]["address"] == "1 Example Road"
