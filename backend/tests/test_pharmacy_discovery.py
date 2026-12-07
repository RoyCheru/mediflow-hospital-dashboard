"""Step 1 of the pharmacy task: what prices, prescriptions, roles and secrets do today.

Guards (passing) record behaviour that must not change. Strict xfail tests
record what is missing; they are switched on as the features land.
"""

from datetime import timedelta

import pytest
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError, StatementError

from app.common.base import utcnow
from app.extensions import db
from tests.helpers import auth, create_invoice_flow, create_visit_flow


def _change_service_price(client, tokens, service_id, amount_minor, reason=None):
    body = {"amount_minor": amount_minor}
    if reason is not None:
        body["reason"] = reason
    return client.post(
        f"/api/v1/admin/services/{service_id}/prices", json=body, headers=auth(tokens["admin"])
    )


def test_finalized_invoice_keeps_its_prices_after_a_price_change(client, tokens, ids):
    """Guard: invoice lines copy name, quantity and unit price (no live join)."""
    _, _, invoice = create_invoice_flow(client, tokens, ids)
    before = client.get(f"/api/v1/invoices/{invoice['id']}", headers=auth(tokens["admin"]))
    before = before.get_json()["data"]

    changed = _change_service_price(
        client, tokens, ids["service_id"], 999900, reason="Annual price review"
    )
    assert changed.status_code == 201, changed.get_json()

    after = client.get(f"/api/v1/invoices/{invoice['id']}", headers=auth(tokens["admin"]))
    after = after.get_json()["data"]
    assert after["total_minor"] == before["total_minor"]
    assert [(line["description"], line["unit_price_minor"]) for line in after["lines"]] == [
        (line["description"], line["unit_price_minor"]) for line in before["lines"]
    ]


def test_prescription_items_keep_their_own_copy_of_the_drug(client, tokens, ids):
    """Guard (updated with PHM-1): items reference the catalog and keep a copy of
    its name, so a later catalog change never alters a written prescription."""
    drug = client.post(
        "/api/v1/pharmacy/drugs",
        json={
            "generic_name": "Paracetamol",
            "strength": "500 mg",
            "dosage_form": "tablet",
            "price_minor": 500,
        },
        headers=auth(tokens["admin"]),
    ).get_json()["data"]
    _, visit = create_visit_flow(client, tokens, ids)
    response = client.post(
        f"/api/v1/visits/{visit['id']}/prescriptions",
        json={
            "items": [
                {
                    "drug_id": drug["id"],
                    "dose": "1 tablet",
                    "frequency": "Three times daily",
                    "duration": "3 days",
                    "quantity": 9,
                }
            ]
        },
        headers=auth(tokens["doctor"]),
    )
    assert response.status_code == 201, response.get_json()
    item = response.get_json()["data"]["items"][0]
    assert item["drug_name"] == "Paracetamol 500 mg tablet"


def test_a_service_price_change_requires_a_reason(client, tokens, ids):
    missing = _change_service_price(client, tokens, ids["service_id"], 600000)
    assert missing.status_code == 422


def test_only_one_current_price_per_service(app, ids):
    from app.scheduling.models import ServicePrice

    db.session.add(
        ServicePrice(
            service_id=ids["service_id"],
            amount_minor=1,
            effective_from=utcnow() - timedelta(days=2),
        )
    )
    with pytest.raises(IntegrityError):
        db.session.flush()
    db.session.rollback()


def test_a_pharmacist_role_exists():
    from app.common.enums import Role

    assert Role("PHARMACIST")


def test_prescription_items_can_reference_a_catalog_drug(app):
    from app.clinical_records.models import PrescriptionItem

    assert hasattr(PrescriptionItem, "drug_id")


def test_pharmacy_endpoints_exist(client, tokens):
    response = client.get("/api/v1/pharmacy/drugs", headers=auth(tokens["admin"]))
    assert response.status_code == 200


def test_storage_settings_exist_and_mask_secrets(client, tokens):
    response = client.get("/api/v1/admin/integrations/storage", headers=auth(tokens["admin"]))
    assert response.status_code == 200
    assert "secret_key" not in response.get_json()["data"]


def test_secrets_are_never_stored_in_plaintext_without_a_key(app):
    """EncryptedText falls back to plaintext when ENCRYPTION_KEY is unset."""
    from app.notifications.models import ChannelConfig

    app.config["ENCRYPTION_KEY"] = ""
    config = ChannelConfig.query.filter_by(channel="SMS").one()
    config.secrets = '{"auth_token": "plain-secret"}'
    with pytest.raises(StatementError):
        db.session.flush()
    db.session.rollback()
    stored = db.session.execute(text("SELECT secrets FROM channel_configs WHERE channel='SMS'"))
    assert "plain-secret" not in str(stored.scalar())
