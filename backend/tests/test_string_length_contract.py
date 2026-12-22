"""String-column length contract and model-layer validation (fix batch 1, D-01).

PostgreSQL enforces VARCHAR(n) while SQLite silently accepts overlong values.
This suite enumerates every model String(length) column and the app constants /
event names / outcomes / delivery states that are written to them, so an
overlong literal fails on either database and in CI.
"""

from __future__ import annotations

import ast
from pathlib import Path
from uuid import uuid4

import pytest
from sqlalchemy import String

from app.common.base import utcnow
from app.extensions import db
from app.lab.alert_constants import (
    AlertDeliveryState,
    EscalationOutcome,
    EscalationRecipientRule,
)
from app.lab.delegation_models import DELEGATION_STATUSES, LabCriticalAlertEscalation
from app.lab.stage_constants import EventSource, Stage

APP_DIR = Path(__file__).resolve().parents[1] / "app"


def _string_columns():
    columns = {}
    for table in db.metadata.tables.values():
        for column in table.columns:
            if isinstance(column.type, String) and column.type.length:
                columns[(table.name, column.name)] = column.type.length
    return columns


def _literal_keyword_values(paths, keyword_name):
    values = []
    for path in paths:
        tree = ast.parse(path.read_text())
        for node in ast.walk(tree):
            if isinstance(node, ast.keyword) and node.arg == keyword_name:
                if isinstance(node.value, ast.Constant) and isinstance(node.value.value, str):
                    values.append((path.name, node.value.value))
            elif isinstance(node, ast.Assign):
                if isinstance(node.value, ast.Constant) and isinstance(node.value.value, str):
                    for target in node.targets:
                        if isinstance(target, ast.Attribute) and target.attr == keyword_name:
                            values.append((path.name, node.value.value))
    return values


def test_all_model_string_columns_have_lengths_and_are_enumerated():
    columns = _string_columns()
    assert len(columns) > 100, "model string-column sweep did not enumerate the schema"
    for (table, column), length in columns.items():
        assert table
        assert column
        assert length > 0


def test_alert_constants_fit_their_database_columns():
    columns = _string_columns()
    outcome_length = columns[("lab_critical_alert_escalations", "outcome")]
    delivery_length = columns[("lab_critical_alerts", "delivery_state")]
    recipient_rule_length = columns[("lab_critical_alert_escalations", "recipient_rule")]
    delegation_length = columns[("doctor_delegations", "status")]
    assert outcome_length >= 64
    assert delivery_length >= 16
    assert recipient_rule_length >= 80
    assert delegation_length >= 12
    for value in EscalationOutcome.ALL:
        assert len(value) <= outcome_length, (value, outcome_length)
    for value in AlertDeliveryState.ALL:
        assert len(value) <= delivery_length, (value, delivery_length)
    for value in EscalationRecipientRule.ALL:
        assert len(value) <= recipient_rule_length, (value, recipient_rule_length)
    for value in DELEGATION_STATUSES:
        assert len(value) <= delegation_length, (value, delegation_length)


def test_source_literals_assigned_to_alert_columns_fit():
    columns = _string_columns()
    paths = list((APP_DIR / "lab").glob("*.py"))
    for source, value in _literal_keyword_values(paths, "outcome"):
        assert len(value) <= columns[("lab_critical_alert_escalations", "outcome")], (
            source,
            value,
        )
    for source, value in _literal_keyword_values(paths, "delivery_state"):
        assert len(value) <= columns[("lab_critical_alerts", "delivery_state")], (
            source,
            value,
        )


def test_notification_catalog_event_types_template_keys_and_channels_fit():
    from app.notifications.catalog import DEFAULT_RULES, DEFAULT_TEMPLATES

    columns = _string_columns()
    event_limits = [
        columns[("notification_rules", "event_type")],
        columns[("notifications", "event_type")],
        columns[("outbox_events", "event_type")],
    ]
    template_limits = [
        columns[("notification_rules", "template_key")],
        columns[("notifications", "template_key")],
        columns[("notification_deliveries", "template_key")],
        columns[("notification_templates", "key")],
    ]
    channel_limits = [
        columns[("notification_deliveries", "channel")],
        columns[("notification_templates", "channel")],
        columns[("channel_configs", "channel")],
    ]
    for rule in DEFAULT_RULES:
        assert len(rule["event_type"]) <= min(event_limits)
        assert len(rule["template_key"]) <= min(template_limits)
    for key, name, _body in DEFAULT_TEMPLATES:
        assert len(key) <= min(template_limits)
        assert len(name) <= columns[("notification_templates", "name")]
    for value in ("IN_APP", "WHATSAPP", "SMS", "EMAIL", "in_app", "whatsapp", "sms", "email"):
        assert len(value) <= min(channel_limits), value


def test_audit_action_and_entity_literals_fit_audit_columns():
    columns = _string_columns()
    action_limit = columns[("audit_logs", "action")]
    entity_limit = columns[("audit_logs", "entity_type")]
    actions = set()
    entities = set()
    for path in APP_DIR.rglob("*.py"):
        tree = ast.parse(path.read_text())
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            func = node.func
            name = (
                func.id
                if isinstance(func, ast.Name)
                else func.attr
                if isinstance(func, ast.Attribute)
                else None
            )
            if name != "record_audit":
                continue
            if (
                node.args
                and isinstance(node.args[0], ast.Constant)
                and isinstance(node.args[0].value, str)
            ):
                actions.add((path.name, node.args[0].value))
            if (
                len(node.args) > 1
                and isinstance(node.args[1], ast.Constant)
                and isinstance(node.args[1].value, str)
            ):
                entities.add((path.name, node.args[1].value))
            for keyword in node.keywords:
                if keyword.arg == "action" and isinstance(keyword.value, ast.Constant):
                    actions.add((path.name, keyword.value.value))
                if keyword.arg == "entity_type" and isinstance(keyword.value, ast.Constant):
                    entities.add((path.name, keyword.value.value))
    assert actions and entities
    for source, value in actions:
        assert len(value) <= action_limit, (source, value)
    for source, value in entities:
        assert len(value) <= entity_limit, (source, value)


def test_model_layer_refuses_overlong_strings_on_sqlite_and_postgres(app):
    with app.app_context():
        row = LabCriticalAlertEscalation(
            alert_id=uuid4(),
            level=1,
            channels=[],
            notified_at=utcnow(),
            outcome="x" * 65,
        )
        db.session.add(row)
        with pytest.raises(
            ValueError, match=r"LabCriticalAlertEscalation\.outcome exceeds String\(64\)"
        ):
            db.session.flush()
        db.session.rollback()


def test_stage_constants_fit_their_database_columns():
    columns = _string_columns()
    assert columns[("lab_order_item_events", "stage")] >= max(len(value) for value in Stage.ALL)
    assert columns[("lab_order_item_events", "source")] >= max(
        len(value) for value in EventSource.ALL
    )
    assert columns[("lab_order_item_events", "reason_code")] >= 64
    assert columns[("lab_order_item_events", "idempotency_key")] >= 64
