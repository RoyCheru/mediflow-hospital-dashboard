"""PHM-1 to PHM-8, ADM-6, ADM-7: catalog, prices, stock, dispensing, alerts, secrets.

Row-locking and concurrency tests run only on Postgres
(MEDIFLOW_TEST_DATABASE_URL); SQLite ignores FOR UPDATE.
"""

import json
import os
import threading
import uuid
from datetime import timedelta

import pytest
from sqlalchemy import text

from app.common.enums import Role
from app.common.time import hospital_today
from app.extensions import db
from tests.conftest import login, make_user
from tests.helpers import auth, complete_visit, create_visit_flow

POSTGRES = "postgresql" in os.getenv("MEDIFLOW_TEST_DATABASE_URL", "")
needs_postgres = pytest.mark.skipif(not POSTGRES, reason="row locks need Postgres")


@pytest.fixture()
def pharmacist(app):
    user = make_user(
        "pharmacist@test.local",
        "0700000009",
        "Pharmacist12345!",
        Role.PHARMACIST,
        "Phil",
        "Pharmacist",
    )
    db.session.commit()
    return user


@pytest.fixture()
def ptokens(client, tokens, pharmacist):
    return {**tokens, "pharmacist": login(client, "pharmacist@test.local", "Pharmacist12345!")}


def _post(client, token, url, body=None, headers=None):
    return client.post(url, json=body or {}, headers={**auth(token), **(headers or {})})


def _drug(client, token, name="Amoxicillin", strength="500 mg", price=2500, reorder=10):
    response = _post(
        client,
        token,
        "/api/v1/pharmacy/drugs",
        {
            "generic_name": name,
            "strength": strength,
            "dosage_form": "capsule",
            "category": "Antibiotic",
            "reorder_level": reorder,
            "price_minor": price,
        },
    )
    assert response.status_code == 201, response.get_json()
    return response.get_json()["data"]


def _batch(client, token, drug_id, number, quantity, days=365, **extra):
    response = _post(
        client,
        token,
        "/api/v1/pharmacy/batches",
        {
            "drug_id": drug_id,
            "batch_number": number,
            "quantity": quantity,
            "expiry_date": (hospital_today() + timedelta(days=days)).isoformat(),
            "unit_cost_minor": 1000,
            "supplier": "Kenya Medical Supplies",
            **extra,
        },
    )
    assert response.status_code == 201, response.get_json()
    return response.get_json()["data"]


def _prescribe(client, tokens, ids, drug_id, quantity, visit=None):
    if visit is None:
        _, visit = create_visit_flow(client, tokens, ids)
    response = _post(
        client,
        tokens["doctor"],
        f"/api/v1/visits/{visit['id']}/prescriptions",
        {
            "items": [
                {
                    "drug_id": drug_id,
                    "dose": "1 capsule",
                    "frequency": "Three times daily",
                    "duration": "5 days",
                    "quantity": quantity,
                }
            ]
        },
    )
    assert response.status_code == 201, response.get_json()
    return visit, response.get_json()["data"]


def _dispense(client, token, item_id, quantity, key=None):
    return _post(
        client,
        token,
        "/api/v1/pharmacy/dispense",
        {"prescription_item_id": item_id, "quantity": quantity},
        {"Idempotency-Key": key or uuid.uuid4().hex},
    )


def _on_hand(batch_id):
    return db.session.execute(
        text("SELECT quantity_on_hand FROM stock_batches WHERE id = :id"),
        {"id": batch_id if POSTGRES else uuid.UUID(batch_id).hex},
    ).scalar()


def _count(table):
    return db.session.execute(text(f"SELECT count(*) FROM {table}")).scalar()


# --- catalog ----------------------------------------------------------------------


def test_drug_identity_is_locked_once_referenced(client, ptokens):
    drug = _drug(client, ptokens["pharmacist"])
    renamed = client.patch(
        f"/api/v1/pharmacy/drugs/{drug['id']}",
        json={"strength": "250 mg"},
        headers=auth(ptokens["pharmacist"]),
    )
    assert renamed.status_code == 200, renamed.get_json()

    _batch(client, ptokens["pharmacist"], drug["id"], "B-1", 5)
    locked = client.patch(
        f"/api/v1/pharmacy/drugs/{drug['id']}",
        json={"strength": "500 mg"},
        headers=auth(ptokens["pharmacist"]),
    )
    assert locked.status_code == 409
    assert locked.get_json()["error"]["code"] == "DRUG_IDENTITY_LOCKED"
    other = client.patch(
        f"/api/v1/pharmacy/drugs/{drug['id']}",
        json={"reorder_level": 3, "is_active": False},
        headers=auth(ptokens["pharmacist"]),
    )
    assert other.status_code == 200
    assert other.get_json()["data"]["is_active"] is False


def test_prescribing_requires_a_catalog_drug_and_snapshots_it(client, ptokens, ids):
    drug = _drug(client, ptokens["pharmacist"], price=2500)
    _, visit = create_visit_flow(client, ptokens, ids)
    free_text = _post(
        client,
        ptokens["doctor"],
        f"/api/v1/visits/{visit['id']}/prescriptions",
        {"items": [{"drug_name": "Panadol", "dose": "1", "frequency": "x", "duration": "y"}]},
    )
    assert free_text.status_code == 422

    _, prescription = _prescribe(client, ptokens, ids, drug["id"], 15, visit=visit)
    item = prescription["items"][0]
    assert item["drug_id"] == drug["id"]
    assert item["drug_name"] == "Amoxicillin 500 mg capsule"
    assert item["unit_price_minor"] == 2500


# --- prices ---------------------------------------------------------------------------


def test_price_changes_never_alter_history(client, ptokens, ids):
    from app.clinical_records.models import PrescriptionItem

    drug = _drug(client, ptokens["pharmacist"], price=2500)
    visit, prescription = _prescribe(client, ptokens, ids, drug["id"], 10)
    completed = complete_visit(client, ptokens, visit["id"])
    invoice = completed["invoice"]
    lines = {line["description"]: line["unit_price_minor"] for line in invoice["lines"]}
    assert lines["Amoxicillin 500 mg capsule"] == 2500
    assert invoice["total_minor"] == 500000 + 10 * 2500

    no_reason = _post(
        client,
        ptokens["admin"],
        f"/api/v1/pharmacy/drugs/{drug['id']}/prices",
        {"price_minor": 4000},
    )
    assert no_reason.status_code == 422
    drug_change = _post(
        client,
        ptokens["admin"],
        f"/api/v1/pharmacy/drugs/{drug['id']}/prices",
        {"price_minor": 4000, "reason": "Supplier price increase"},
    )
    assert drug_change.status_code == 201, drug_change.get_json()
    service_change = _post(
        client,
        ptokens["admin"],
        f"/api/v1/admin/services/{ids['service_id']}/prices",
        {"amount_minor": 650000, "reason": "Annual review"},
    )
    assert service_change.status_code == 201, service_change.get_json()

    after = client.get(f"/api/v1/invoices/{invoice['id']}", headers=auth(ptokens["admin"]))
    after = after.get_json()["data"]
    assert after["total_minor"] == invoice["total_minor"]
    assert {line["description"]: line["unit_price_minor"] for line in after["lines"]} == lines
    db.session.expire_all()
    item = db.session.get(PrescriptionItem, uuid.UUID(prescription["items"][0]["id"]))
    assert item.unit_price_minor == 2500

    # New prescriptions use the new price.
    _, newer = _prescribe(client, ptokens, ids, drug["id"], 1)
    assert newer["items"][0]["unit_price_minor"] == 4000

    history = client.get(
        f"/api/v1/pharmacy/drugs/{drug['id']}/prices", headers=auth(ptokens["admin"])
    ).get_json()["data"]["items"]
    assert [row["price_minor"] for row in history] == [4000, 2500]
    assert history[0]["effective_to"] is None and history[1]["effective_to"] is not None
    assert history[0]["reason"] == "Supplier price increase"


def test_price_rows_cannot_be_rewritten(client, ptokens):
    drug = _drug(client, ptokens["pharmacist"])
    _post(
        client,
        ptokens["admin"],
        f"/api/v1/pharmacy/drugs/{drug['id']}/prices",
        {"price_minor": 3000, "reason": "Supplier price increase"},
    )
    drug_key = drug["id"] if POSTGRES else uuid.UUID(drug["id"]).hex
    for statement in (
        "UPDATE drug_prices SET price_minor = 1 WHERE drug_id = :id AND effective_to IS NOT NULL",
        "UPDATE drug_prices SET price_minor = 1 WHERE drug_id = :id AND effective_to IS NULL",
        "DELETE FROM drug_prices WHERE drug_id = :id",
    ):
        with pytest.raises(Exception, match="append-only"):  # noqa: B017
            db.session.execute(text(statement), {"id": drug_key})
        db.session.rollback()


# --- stock ----------------------------------------------------------------------------


def test_receive_adjust_and_write_off(client, ptokens):
    token = ptokens["pharmacist"]
    drug = _drug(client, token)
    past = _post(
        client,
        token,
        "/api/v1/pharmacy/batches",
        {
            "drug_id": drug["id"],
            "batch_number": "OLD",
            "quantity": 5,
            "expiry_date": hospital_today().isoformat(),
        },
    )
    assert past.status_code == 422
    zero = _post(
        client,
        token,
        "/api/v1/pharmacy/batches",
        {
            "drug_id": drug["id"],
            "batch_number": "Z",
            "quantity": 0,
            "expiry_date": (hospital_today() + timedelta(days=30)).isoformat(),
        },
    )
    assert zero.status_code == 422
    batch = _batch(client, token, drug["id"], "B-1", 20)
    duplicate = _post(
        client,
        token,
        "/api/v1/pharmacy/batches",
        {
            "drug_id": drug["id"],
            "batch_number": "B-1",
            "quantity": 5,
            "expiry_date": (hospital_today() + timedelta(days=30)).isoformat(),
        },
    )
    assert duplicate.status_code == 409

    url = f"/api/v1/pharmacy/batches/{batch['id']}/adjust"
    assert _post(client, token, url, {"quantity_delta": -5}).status_code == 422
    too_much = _post(client, token, url, {"quantity_delta": -21, "reason": "Broken bottles"})
    assert too_much.status_code == 409
    adjusted = _post(client, token, url, {"quantity_delta": -5, "reason": "Broken bottles"})
    assert adjusted.status_code == 200
    assert adjusted.get_json()["data"]["quantity_on_hand"] == 15

    not_expired = _post(
        client, token, f"/api/v1/pharmacy/batches/{batch['id']}/write-off", {"reason": "Expired"}
    )
    assert not_expired.status_code == 409

    detail = client.get(f"/api/v1/pharmacy/drugs/{drug['id']}", headers=auth(token))
    movements = detail.get_json()["data"]["movements"]
    assert sorted(item["movement_type"] for item in movements) == ["ADJUSTMENT", "RECEIPT"]


# --- dispensing -----------------------------------------------------------------------


def test_dispense_first_expiry_first_out_across_batches(client, ptokens, ids):
    token = ptokens["pharmacist"]
    drug = _drug(client, token, reorder=0)
    late = _batch(client, token, drug["id"], "LATE", 10, days=300)
    early = _batch(client, token, drug["id"], "EARLY", 4, days=60)
    quarantined = _batch(client, token, drug["id"], "QUAR", 50, days=30)
    from app.pharmacy.models import StockBatch

    db.session.execute(
        text("UPDATE stock_batches SET status = 'QUARANTINED' WHERE id = :id"),
        {"id": quarantined["id"] if POSTGRES else uuid.UUID(quarantined["id"]).hex},
    )
    db.session.commit()
    assert StockBatch.query.count() == 3

    _, prescription = _prescribe(client, ptokens, ids, drug["id"], 7)
    item_id = prescription["items"][0]["id"]
    response = _dispense(client, token, item_id, 7)
    assert response.status_code == 201, response.get_json()
    body = response.get_json()["data"]
    assert [(a["batch_number"], a["quantity"]) for a in body["allocations"]] == [
        ("EARLY", 4),
        ("LATE", 3),
    ]
    assert _on_hand(early["id"]) == 0 and _on_hand(late["id"]) == 7
    assert _on_hand(quarantined["id"]) == 50
    assert body["remaining"] == 0

    from app.pharmacy.models import PharmacyDispensingAuditLog

    rows = PharmacyDispensingAuditLog.query.order_by(PharmacyDispensingAuditLog.qty).all()
    assert [(row.batch_number, row.qty) for row in rows] == [("LATE", 3), ("EARLY", 4)]
    for row in rows:
        assert row.dispensed_by is not None and row.timestamp is not None
        assert str(row.prescription_id) == prescription["id"]
        assert row.unit_price_snapshot == 2500


def test_dispense_rules_and_rollback(client, ptokens, ids):
    token = ptokens["pharmacist"]
    drug = _drug(client, token, reorder=0)
    batch = _batch(client, token, drug["id"], "B-1", 5)
    _, prescription = _prescribe(client, ptokens, ids, drug["id"], 8)
    item_id = prescription["items"][0]["id"]
    movements = _count("stock_movements")

    short = _dispense(client, token, item_id, 6)
    assert short.status_code == 409
    error = short.get_json()["error"]
    assert error["code"] == "INSUFFICIENT_STOCK" and error["details"]["available"] == 5
    assert _on_hand(batch["id"]) == 5
    assert _count("stock_movements") == movements
    assert _count("dispensing_records") == 0 and _count("pharmacy_dispensing_audit_log") == 0

    over = _dispense(client, token, item_id, 9)
    assert over.status_code == 409 and over.get_json()["error"]["code"] == "EXCEEDS_PRESCRIBED"

    key = "replay-key-1"
    first = _dispense(client, token, item_id, 3, key)
    assert first.status_code == 201
    replay = _dispense(client, token, item_id, 3, key)
    assert replay.status_code == 200 and replay.get_json()["data"]["replayed"] is True
    assert _on_hand(batch["id"]) == 2
    assert _count("dispensing_records") == 1
    mismatch = _dispense(client, token, item_id, 1, key)
    assert mismatch.status_code == 409

    no_key = _post(
        client,
        token,
        "/api/v1/pharmacy/dispense",
        {"prescription_item_id": item_id, "quantity": 1},
    )
    assert no_key.status_code == 400


def test_expired_batches_are_never_dispensed(client, ptokens, ids):
    token = ptokens["pharmacist"]
    drug = _drug(client, token, reorder=0)
    batch = _batch(client, token, drug["id"], "SOON", 10, days=2)
    _, prescription = _prescribe(client, ptokens, ids, drug["id"], 5)
    from app.pharmacy.service import run_expiry_check

    run_expiry_check(today=hospital_today() + timedelta(days=2))
    assert (
        client.get("/api/v1/pharmacy/batches", headers=auth(token)).get_json()["data"]["items"][0][
            "status"
        ]
        == "EXPIRED"
    )
    response = _dispense(client, token, prescription["items"][0]["id"], 1)
    assert response.status_code == 409
    assert response.get_json()["error"]["code"] == "INSUFFICIENT_STOCK"
    assert _on_hand(batch["id"]) == 10


def test_legacy_free_text_items_cannot_be_dispensed(client, ptokens, ids):
    from app.clinical_records.models import Prescription, PrescriptionItem

    _, visit = create_visit_flow(client, ptokens, ids)
    from app.scheduling.models import DoctorProfile

    prescription = Prescription(
        visit_id=uuid.UUID(visit["id"]),
        doctor_id=DoctorProfile.query.first().id,
    )
    prescription.items.append(
        PrescriptionItem(drug_name="Bruffen", dose="1", frequency="x", duration="y", quantity=2)
    )
    db.session.add(prescription)
    db.session.commit()
    response = _dispense(client, ptokens["pharmacist"], str(prescription.items[0].id), 1)
    assert response.status_code == 409
    assert response.get_json()["error"]["code"] == "NOT_IN_CATALOG"


def test_reverse_returns_stock_or_writes_it_off(client, ptokens, ids):
    token = ptokens["pharmacist"]
    drug = _drug(client, token, reorder=0)
    batch = _batch(client, token, drug["id"], "B-1", 10, days=10)
    _, prescription = _prescribe(client, ptokens, ids, drug["id"], 6)
    item_id = prescription["items"][0]["id"]
    body = _dispense(client, token, item_id, 3).get_json()["data"]
    record_id = body["allocations"][0]["dispensing_record_id"]

    url = f"/api/v1/pharmacy/dispensing/{record_id}/reverse"
    assert _post(client, token, url, {}).status_code == 422
    reversed_ = _post(client, ptokens["admin"], url, {"reason": "Wrong patient"})
    assert reversed_.status_code == 201, reversed_.get_json()
    assert reversed_.get_json()["data"]["written_off"] is False
    assert _on_hand(batch["id"]) == 10
    assert _post(client, token, url, {"reason": "Wrong patient"}).status_code == 409

    # Dispense again, then the batch expires: the return is written off.
    again = _dispense(client, token, item_id, 2).get_json()["data"]
    from app.pharmacy.service import run_expiry_check

    run_expiry_check(today=hospital_today() + timedelta(days=10))
    second = _post(
        client,
        token,
        f"/api/v1/pharmacy/dispensing/{again['allocations'][0]['dispensing_record_id']}/reverse",
        {"reason": "Patient returned it"},
    )
    assert second.status_code == 201
    assert second.get_json()["data"]["written_off"] is True
    assert _on_hand(batch["id"]) == 8
    from app.pharmacy.models import PharmacyDispensingAuditLog

    reversals = PharmacyDispensingAuditLog.query.filter(
        PharmacyDispensingAuditLog.reversal_of.isnot(None)
    ).all()
    assert sorted(row.qty for row in reversals) == [-3, -2]


# --- append-only ------------------------------------------------------------------------


def test_ledger_and_audit_log_are_append_only(client, ptokens, ids):
    token = ptokens["pharmacist"]
    drug = _drug(client, token, reorder=0)
    _batch(client, token, drug["id"], "B-1", 5)
    _, prescription = _prescribe(client, ptokens, ids, drug["id"], 2)
    assert _dispense(client, token, prescription["items"][0]["id"], 2).status_code == 201
    for statement in (
        "UPDATE pharmacy_dispensing_audit_log SET qty = 99",
        "DELETE FROM pharmacy_dispensing_audit_log",
        "UPDATE stock_movements SET quantity_delta = 99",
        "DELETE FROM stock_movements",
        "UPDATE dispensing_records SET quantity = 99",
        "DELETE FROM dispensing_records",
    ):
        with pytest.raises(Exception, match="append-only"):  # noqa: B017
            db.session.execute(text(statement))
        db.session.rollback()
    if POSTGRES:
        for table in ("pharmacy_dispensing_audit_log", "stock_movements", "drug_prices"):
            with pytest.raises(Exception, match="append-only"):  # noqa: B017
                db.session.execute(text(f"TRUNCATE {table} CASCADE"))
            db.session.rollback()


# --- alerts and jobs --------------------------------------------------------------------


def test_low_stock_alerts_once_per_crossing_and_clears(client, ptokens, ids):
    from app.notifications.models import Notification

    token = ptokens["pharmacist"]
    drug = _drug(client, token, reorder=5)
    _batch(client, token, drug["id"], "B-1", 8)
    _, prescription = _prescribe(client, ptokens, ids, drug["id"], 8)
    item_id = prescription["items"][0]["id"]
    _dispense(client, token, item_id, 3)  # 5 left: at the reorder level
    _dispense(client, token, item_id, 1)  # still low: no second alert

    def open_alerts():
        return client.get("/api/v1/pharmacy/alerts?kind=LOW_STOCK", headers=auth(token)).get_json()[
            "data"
        ]["items"]

    assert len(open_alerts()) == 1
    alerts = Notification.query.filter_by(event_type="pharmacy.low_stock").all()
    recipients = {item.recipient_user_id for item in alerts}
    assert recipients == {_user_id("pharmacist@test.local"), ids["admin_id"]}

    _batch(client, token, drug["id"], "B-2", 20)  # restocked: cleared
    assert open_alerts() == []
    _dispense(client, token, item_id, 4)  # 20 left: no new alert
    assert open_alerts() == []


def _user_id(email):
    from app.auth.models import User

    return User.query.filter_by(email=email).one().id


def test_expiry_windows(client, ptokens):
    token = ptokens["pharmacist"]
    drug = _drug(client, token, reorder=0)
    _batch(client, token, drug["id"], "CRIT", 5, days=10)
    _batch(client, token, drug["id"], "WARN", 5, days=60)
    _batch(client, token, drug["id"], "FINE", 5, days=200)
    from app.pharmacy.service import run_expiry_check

    run_expiry_check()
    run_expiry_check()  # idempotent
    items = client.get("/api/v1/pharmacy/alerts", headers=auth(token)).get_json()["data"]["items"]
    kinds = sorted((item["kind"], item["detail"]["batch_number"]) for item in items)
    assert kinds == [("EXPIRY_CRITICAL", "CRIT"), ("EXPIRY_WARNING", "WARN")]


def test_reconciliation_detects_a_corrupted_cache(client, ptokens):
    token = ptokens["pharmacist"]
    drug = _drug(client, token, reorder=0)
    batch = _batch(client, token, drug["id"], "B-1", 10)
    clean = client.get("/api/v1/pharmacy/reconciliation", headers=auth(ptokens["admin"]))
    assert clean.get_json()["data"]["mismatches"] == []

    db.session.execute(
        text("UPDATE stock_batches SET quantity_on_hand = 7 WHERE id = :id"),
        {"id": batch["id"] if POSTGRES else uuid.UUID(batch["id"]).hex},
    )
    db.session.commit()
    report = client.get(
        "/api/v1/pharmacy/reconciliation", headers=auth(ptokens["admin"])
    ).get_json()["data"]
    assert report["mismatches"][0]["difference"] == -3
    from app.pharmacy.service import run_reconciliation

    assert run_reconciliation()["alerts_opened"] == 1
    assert _on_hand(batch["id"]) == 7  # never auto-corrected


# --- authorization ------------------------------------------------------------------------


ENDPOINTS = [
    ("get", "/api/v1/pharmacy/drugs", {"PHARMACIST", "ADMIN"}),
    ("post", "/api/v1/pharmacy/drugs", {"PHARMACIST", "ADMIN"}),
    ("get", "/api/v1/pharmacy/stock", {"PHARMACIST", "ADMIN"}),
    ("get", "/api/v1/pharmacy/batches", {"PHARMACIST", "ADMIN"}),
    ("post", "/api/v1/pharmacy/batches", {"PHARMACIST", "ADMIN"}),
    ("get", "/api/v1/pharmacy/queue", {"PHARMACIST", "ADMIN"}),
    ("post", "/api/v1/pharmacy/dispense", {"PHARMACIST"}),
    ("get", "/api/v1/pharmacy/dispensing-log", {"PHARMACIST", "ADMIN"}),
    ("get", "/api/v1/pharmacy/alerts", {"PHARMACIST", "ADMIN"}),
    ("get", "/api/v1/pharmacy/reconciliation", {"ADMIN"}),
    ("get", "/api/v1/pharmacy/availability", {"PHARMACIST", "ADMIN", "DOCTOR"}),
    ("get", "/api/v1/pharmacy/prices/export", {"PHARMACIST", "ADMIN"}),
    ("get", "/api/v1/admin/pharmacy-settings", {"ADMIN"}),
    ("get", "/api/v1/admin/integrations/storage", {"ADMIN"}),
    ("patch", "/api/v1/admin/integrations/storage", {"ADMIN"}),
    ("post", "/api/v1/admin/integrations/storage/test", {"ADMIN"}),
]
ROLE_TOKENS = {
    "PHARMACIST": "pharmacist",
    "ADMIN": "admin",
    "DOCTOR": "doctor",
    "RECEPTIONIST": "reception",
    "CASHIER": "cashier",
    "PATIENT": "patient",
}


def test_authorization_matrix(client, ptokens):
    for method, url, allowed in ENDPOINTS:
        for role, key in ROLE_TOKENS.items():
            response = getattr(client, method)(
                url, json={}, headers={**auth(ptokens[key]), "Idempotency-Key": "x"}
            )
            if role in allowed:
                assert response.status_code != 403, (method, url, role)
            else:
                assert response.status_code == 403, (method, url, role, response.status_code)


def test_admin_cannot_dispense_and_doctor_sees_no_quantities(client, ptokens, ids):
    drug = _drug(client, ptokens["admin"], reorder=2)
    _batch(client, ptokens["admin"], drug["id"], "B-1", 2)
    _, prescription = _prescribe(client, ptokens, ids, drug["id"], 1)
    response = _dispense(client, ptokens["admin"], prescription["items"][0]["id"], 1)
    assert response.status_code == 403

    found = client.get(
        "/api/v1/pharmacy/availability?q=amox", headers=auth(ptokens["doctor"])
    ).get_json()["data"]["items"]
    assert found[0]["availability"] == "LOW"
    assert "available" not in found[0] and "on_hand" not in found[0]


# --- storage secrets ----------------------------------------------------------------------


def test_storage_secrets_are_write_only_encrypted_and_audited(client, ptokens, app):
    from app.audit.models import AuditLog

    url = "/api/v1/admin/integrations/storage"
    headers = auth(ptokens["admin"])
    secret = "minio-secret-value-123"
    without_password = client.patch(
        url,
        json={
            "endpoint": "http://localhost:9000",
            "access_key": "minioadmin",
            "secret_key": secret,
        },
        headers=headers,
    )
    assert without_password.status_code == 403
    saved = client.patch(
        url,
        json={
            "endpoint": "http://localhost:9000",
            "bucket": "mediflow-test",
            "region": "us-east-1",
            "use_tls": False,
            "access_key": "minioadmin",
            "secret_key": secret,
            "password": "Admin12345!",
        },
        headers=headers,
    )
    assert saved.status_code == 200, saved.get_json()
    for response in (saved, client.get(url, headers=headers)):
        raw = json.dumps(response.get_json())
        assert secret not in raw and "minioadmin" not in raw
        data = response.get_json()["data"]
        assert data["secret_key_configured"] is True and data["configured"] is True

    stored = db.session.execute(text("SELECT secrets FROM storage_configs")).scalar()
    assert stored.startswith("enc:v1:") and secret not in stored
    entry = AuditLog.query.filter_by(action="integration.storage_update").one()
    assert secret not in json.dumps(entry.after)
    assert "secret_key" in entry.after["fields"]


def test_storage_errors_are_redacted(app):
    from app.integrations.models import StorageConfig
    from app.integrations.storage_settings import redact

    config = StorageConfig(secrets=json.dumps({"access_key": "AKIA123", "secret_key": "s3cr3t!"}))
    assert redact("auth failed for AKIA123 with s3cr3t!", config) == (
        "auth failed for [redacted] with [redacted]"
    )


@pytest.mark.skipif(not os.getenv("MEDIFLOW_TEST_MINIO_URL"), reason="needs a MinIO container")
def test_storage_connection_against_minio(client, ptokens):
    import boto3

    endpoint = os.environ["MEDIFLOW_TEST_MINIO_URL"]
    boto3.client(
        "s3",
        endpoint_url=endpoint,
        aws_access_key_id="minioadmin",
        aws_secret_access_key="minioadmin",
        region_name="us-east-1",
    ).create_bucket(Bucket="mediflow-ci")
    headers = auth(ptokens["admin"])
    client.patch(
        "/api/v1/admin/integrations/storage",
        json={
            "endpoint": endpoint,
            "bucket": "mediflow-ci",
            "use_tls": False,
            "enabled": True,
            "access_key": "minioadmin",
            "secret_key": "minioadmin",
            "password": "Admin12345!",
        },
        headers=headers,
    )
    result = client.post("/api/v1/admin/integrations/storage/test", headers=headers)
    assert result.get_json()["data"]["success"] is True, result.get_json()
    assert result.get_json()["data"]["status"] == "CONNECTED"


# --- concurrency (Postgres) -----------------------------------------------------------------


def _threads(app, count, target):
    barrier = threading.Barrier(count)
    outcomes = []

    def run(index):
        with app.app_context():
            barrier.wait()
            try:
                outcomes.append(target(index))
            finally:
                db.session.remove()

    threads = [threading.Thread(target=run, args=(index,)) for index in range(count)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    return outcomes


def _dispense_as(app, pharmacist_id, item_id, quantity, key):
    from app.auth.models import User
    from app.common.errors import ApiError
    from app.pharmacy.service import dispense

    try:
        dispense(
            {"prescription_item_id": item_id, "quantity": quantity},
            db.session.get(User, pharmacist_id),
            key,
        )
        return "ok"
    except ApiError as error:
        return error.code


@needs_postgres
def test_parallel_dispenses_never_oversell(app, client, ptokens, ids, pharmacist):
    token = ptokens["pharmacist"]
    drug = _drug(client, token, reorder=0)
    batch = _batch(client, token, drug["id"], "B-1", 10)
    items = []
    visit = None
    for _ in range(12):
        visit, prescription = _prescribe(client, ptokens, ids, drug["id"], 1, visit=visit)
        items.append(prescription["items"][0]["id"])
    pharmacist_id = pharmacist.id
    db.session.remove()

    outcomes = _threads(
        app, 12, lambda i: _dispense_as(app, pharmacist_id, items[i], 1, f"par-{i}")
    )
    assert outcomes.count("ok") == 10, outcomes
    assert outcomes.count("INSUFFICIENT_STOCK") == 2, outcomes
    assert _on_hand(batch["id"]) == 0
    assert _count("dispensing_records") == 10


@needs_postgres
def test_parallel_dispenses_of_one_item_never_exceed_the_prescription(
    app, client, ptokens, ids, pharmacist
):
    token = ptokens["pharmacist"]
    drug = _drug(client, token, reorder=0)
    _batch(client, token, drug["id"], "B-1", 100)
    _, prescription = _prescribe(client, ptokens, ids, drug["id"], 5)
    item_id = prescription["items"][0]["id"]
    pharmacist_id = pharmacist.id
    db.session.remove()

    outcomes = _threads(app, 4, lambda i: _dispense_as(app, pharmacist_id, item_id, 2, f"one-{i}"))
    assert outcomes.count("ok") == 2, outcomes
    assert outcomes.count("EXCEEDS_PRESCRIBED") == 2, outcomes


@needs_postgres
def test_replayed_key_in_parallel_creates_one_dispense(app, client, ptokens, ids, pharmacist):
    token = ptokens["pharmacist"]
    drug = _drug(client, token, reorder=0)
    batch = _batch(client, token, drug["id"], "B-1", 10)
    _, prescription = _prescribe(client, ptokens, ids, drug["id"], 5)
    item_id = prescription["items"][0]["id"]
    pharmacist_id = pharmacist.id
    db.session.remove()

    outcomes = _threads(app, 5, lambda i: _dispense_as(app, pharmacist_id, item_id, 3, "same-key"))
    assert outcomes.count("ok") == 5, outcomes
    assert _on_hand(batch["id"]) == 7
    assert _count("dispensing_records") == 1


@needs_postgres
def test_opposite_batch_orders_do_not_deadlock(app, client, ptokens, ids, pharmacist):
    """Two drugs, two prescriptions each needing both batches of one drug, while
    adjustments touch the batches in the reverse order: everything finishes."""
    token = ptokens["pharmacist"]
    drug = _drug(client, token, reorder=0)
    first = _batch(client, token, drug["id"], "A", 6, days=50)
    second = _batch(client, token, drug["id"], "B", 6, days=100)
    items = []
    visit = None
    for _ in range(3):
        visit, prescription = _prescribe(client, ptokens, ids, drug["id"], 4, visit=visit)
        items.append(prescription["items"][0]["id"])
    pharmacist_id = pharmacist.id
    db.session.remove()

    def work(index):
        if index < 3:
            return _dispense_as(app, pharmacist_id, items[index], 4, f"dl-{index}")
        from app.auth.models import User
        from app.pharmacy.service import adjust_batch

        batch_id = second["id"] if index == 3 else first["id"]
        adjust_batch(
            uuid.UUID(batch_id),
            {"quantity_delta": 1, "reason": "Found in store"},
            db.session.get(User, pharmacist_id),
        )
        return "adjusted"

    outcomes = _threads(app, 5, work)
    assert outcomes.count("adjusted") == 2, outcomes
    assert outcomes.count("ok") == 3, outcomes  # 12 + 2 on hand, 12 dispensed
    assert _on_hand(first["id"]) + _on_hand(second["id"]) == 2


def test_channel_errors_never_store_a_secret(app):
    from app.notifications.models import ChannelConfig
    from app.notifications.service import _set_channel_failure

    config = ChannelConfig.query.filter_by(channel="SMS").one()
    config.secrets = json.dumps({"auth_token": "tw-token-xyz"})
    db.session.commit()
    _set_channel_failure(config, RuntimeError("401 for token tw-token-xyz"))
    assert "tw-token-xyz" not in config.last_error
    assert "[redacted]" in config.last_error
