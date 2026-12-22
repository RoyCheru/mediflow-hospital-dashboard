"""Architecture guards for the fix batch 1 invariants."""

from __future__ import annotations

import ast
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
APP = BACKEND / "app"


def _function_name(node):
    if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
        return node.name
    return None


def _walk_with_functions(tree):
    """Yield (node, tuple_of_enclosing_function_names)."""

    def visit(node, parents):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            yield node, parents + (node.name,)
            for child in ast.iter_child_nodes(node):
                yield from visit(child, parents + (node.name,))
        else:
            yield node, parents
            for child in ast.iter_child_nodes(node):
                yield from visit(child, parents)

    yield from visit(tree, ())


def _call_name(node):
    if not isinstance(node, ast.Call):
        return None
    func = node.func
    if isinstance(func, ast.Name):
        return func.id
    if isinstance(func, ast.Attribute):
        return func.attr
    return None


def test_lab_critical_alert_is_constructed_only_by_open_critical_alert():
    sites = {}
    release_calls = set()
    for path in sorted(APP.rglob("*.py")):
        tree = ast.parse(path.read_text())
        rel = path.relative_to(BACKEND).as_posix()
        for node, parents in _walk_with_functions(tree):
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
                if node.func.id == "LabCriticalAlert":
                    owner = next((name for name in reversed(parents) if name), "<module>")
                    sites.setdefault((rel, owner), 0)
                    sites[(rel, owner)] += 1
                if rel == "app/lab/results.py" and node.func.id == "open_critical_alert":
                    owner = next(
                        (name for name in reversed(parents) if name),
                        "<module>",
                    )
                    if owner == "_release":
                        release_calls.add(owner)
    assert sites == {("app/lab/alert_lifecycle.py", "open_critical_alert"): 1}
    assert release_calls == {"_release"}


ROUTE_MODULES = (
    "app/lab/order_routes.py",
    "app/lab/result_routes.py",
    "app/lab/report_routes.py",
    "app/lab/covering_routes.py",
)

NAMED_ACTION_ROUTES = {
    "list_orders": "view",
    "get_order": "view",
    "recent_results": "view",
    "list_critical_alerts": "view",
    "list_order_reports": "view",
    "latest_order_report": "view",
    "get_report": "view",
    "critical_admin_closures": "view",
    "awaiting_review": "view",
    "order_report_pdf": "print",
    "report_pdf": "export",
    "share_order": "share",
    "unshare_order": "unshare",
    "resend_report_notice": "resend",
    "acknowledge_critical": "acknowledge",
    "review_order": "review",
    "review_result": "review",
    "update_order": "manage",
    "add_order_items": "manage",
    "remove_order_item": "manage",
    "sign_order": "manage",
    "cancel_order": "manage",
    "cancel_order_item": "manage",
    "change_pregnancy_status": "manage",
    "override_order": "manage",
}

DOCUMENTED_ROUTE_EXCEPTIONS = {
    "create_order": "role-gated order creation; visit ownership checked in service",
    "order_context": "role-gated order creation visit context; no existing order",
    "collect_specimen": "lab-role specimen worklist action",
    "receive_specimen": "lab-role specimen worklist action",
    "process_specimen": "lab-role specimen worklist action",
    "reject_specimen": "lab-role specimen worklist action",
    "specimen_label": "lab/admin label lookup; no result values",
    "rejection_reasons": "static enum lookup",
    "worklist_summary": "role-gated worklist aggregate counts",
    "worklist_incoming": "role-gated lab worklist",
    "worklist_processing": "role-gated lab worklist",
    "link_billing": "admin-only catalog billing link",
    "get_worksheet": "lab-side worksheet; sensitive helper",
    "save_results": "lab-side result entry; sensitive helper",
    "submit_results": "lab-side result submit; sensitive helper",
    "add_attachment": "lab-side attachment; sensitive helper",
    "get_attachment": "lab-side attachment; sensitive helper",
    "amendment_reasons": "static enum lookup",
    "list_amendments": "lab-side amendment list; sensitive helper",
    "start_amendment": "lab-side amendment start; sensitive helper",
    "result_versions": "lab-side versions; sensitive helper",
    "amendment_worksheet": "lab-side amendment worksheet; sensitive helper",
    "save_amendment": "lab-side amendment entry; sensitive helper",
    "submit_amendment": "lab-side amendment submit; sensitive helper",
    "verify_amendment": "lab-side amendment verify; sensitive helper",
    "cancel_amendment": "lab-side amendment cancel; sensitive helper",
    "amendment_communication": "lab-side critical communication; sensitive helper",
    "verify_item": "lab-side verify; sensitive helper",
    "verify_order": "lab-side verify; sensitive helper",
    "bulk_verify": "lab-side verify; sensitive helper",
    "return_results": "lab-side return; sensitive helper",
    "record_communication": "lab-side critical communication; sensitive helper",
    "worklist_verification": "lab-role worklist view",
    "worklist_completed": "lab-role worklist view",
    "verify_report": "public-safe report verification code",
    "my_lab_reports": "patient portal own shared reports",
    "my_lab_report_pdf": "patient portal own shared report PDF",
    "list_delegations": "delegation management/list scope",
    "doctor_list_delegations": "delegation management/list scope alias",
    "create_delegation": "delegation management",
    "doctor_create_delegation": "delegation management alias",
    "revoke_delegation": "delegation management",
    "doctor_revoke_delegation": "delegation management alias",
    "delegation_candidates": "delegation management directory",
    "covering_delegations": "covering delegation list",
    "doctor_covering": "covering delegation list alias",
    "get_escalation_settings": "escalation settings admin/lab-manager role gate",
    "update_escalation_settings": "escalation settings admin/lab-manager role gate",
    "admin_get_escalation_settings": "escalation settings alias",
    "admin_update_escalation_settings": "escalation settings alias",
    "overdue_review": "admin/lab-manager aggregate overdue list",
}

REQUIRED_NAMED_ACTIONS = {
    "view",
    "review",
    "acknowledge",
    "share",
    "unshare",
    "resend",
    "print",
    "export",
    "add_note",
}


def _route_handlers():
    handlers = set()
    for name in ROUTE_MODULES:
        tree = ast.parse((BACKEND / name).read_text())
        for node in tree.body:
            if not isinstance(node, ast.FunctionDef):
                continue
            for decorator in node.decorator_list:
                if (
                    isinstance(decorator, ast.Call)
                    and isinstance(decorator.func, ast.Attribute)
                    and decorator.func.attr in {"get", "post", "put", "patch", "delete"}
                ):
                    handlers.add(node.name)
                    break
    return handlers


def _function_string_literals(relative_path, function_name):
    tree = ast.parse((BACKEND / relative_path).read_text())
    for node in tree.body:
        if isinstance(node, ast.FunctionDef) and node.name == function_name:
            return {
                child.value
                for child in ast.walk(node)
                if isinstance(child, ast.Constant) and isinstance(child.value, str)
            }
    raise AssertionError(f"{function_name} not found in {relative_path}")


def test_lab_routes_have_explicit_named_access_actions():
    handlers = _route_handlers()
    assert handlers == set(NAMED_ACTION_ROUTES) | set(DOCUMENTED_ROUTE_EXCEPTIONS)
    assert REQUIRED_NAMED_ACTIONS <= set(NAMED_ACTION_ROUTES.values()) | {"add_note"}

    # Named actions are enforced in the one access function/service paths.
    from app.lab import access

    assert REQUIRED_NAMED_ACTIONS - {"view"} <= set(access.SENSITIVE_SCOPED_ACTIONS)
    assert "view" in access.DELEGATE_ACTIONS
    assert "add_note" in access.DELEGATE_ACTIONS
    assert {"review", "add_note"} <= _function_string_literals("app/lab/results.py", "review_order")
    assert "acknowledge" in _function_string_literals("app/lab/results.py", "acknowledge_alert")
    assert "share" in _function_string_literals("app/lab/reports.py", "share_order")
    assert "unshare" in _function_string_literals("app/lab/reports.py", "unshare_order")
    assert "resend" in _function_string_literals("app/lab/reports.py", "resend_notice")
    assert "view" in _function_string_literals("app/lab/reports.py", "report_for_download")
    assert "print" in _function_string_literals("app/lab/report_routes.py", "order_report_pdf")
    assert "export" in _function_string_literals("app/lab/report_routes.py", "report_pdf")


def _function_def(path, name):
    tree = ast.parse(path.read_text())
    for node in tree.body:
        if isinstance(node, ast.FunctionDef) and node.name == name:
            return node
    raise AssertionError(f"{name} not found in {path}")


def _called_names(node):
    names = set()
    for child in ast.walk(node):
        if isinstance(child, ast.Call):
            func = child.func
            if isinstance(func, ast.Name):
                names.add(func.id)
            elif isinstance(func, ast.Attribute):
                names.add(func.attr)
    return names


def _direct_status_writers(path):
    tree = ast.parse(path.read_text())
    found = set()
    for node in ast.walk(tree):
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        for child in ast.walk(node):
            if isinstance(child, (ast.Assign, ast.AnnAssign, ast.AugAssign)):
                targets = child.targets if isinstance(child, ast.Assign) else [child.target]
                if any(
                    isinstance(target, ast.Attribute) and target.attr == "status"
                    for target in targets
                ):
                    found.add((path.name, node.name))
    return found


def test_every_lab_transition_writes_a_stage_event_or_uses_the_stage_helper():
    required = {
        ("orders.py", "_set_item_status"): "record_stage_event",
        ("orders.py", "_set_specimen_status"): "record_stage_event",
        ("orders.py", "sign_order"): "record_stage_event",
        ("orders.py", "reject_specimen"): "record_stage_event",
        ("results.py", "submit_item"): "_set_item_status",
        ("results.py", "return_item"): "_set_item_status",
        ("results.py", "start_amendment"): "record_stage_event",
        ("results.py", "submit_amendment"): "record_stage_event",
        ("results.py", "cancel_amendment"): "record_stage_event",
        ("results.py", "_release"): "record_stage_event",
        ("results.py", "acknowledge_alert"): "record_stage_event",
        ("results.py", "review_order"): "record_stage_event",
        ("reports.py", "share_order"): "record_stage_event",
        ("reports.py", "notify_amended"): "record_stage_event",
    }
    for (filename, function_name), expected_call in required.items():
        node = _function_def(APP / "lab" / filename, function_name)
        assert expected_call in _called_names(node), (filename, function_name, expected_call)
    # verify_amendment delegates its release event write to _release.
    verify_amendment = _function_def(APP / "lab" / "results.py", "verify_amendment")
    assert "_release" in _called_names(verify_amendment)

    allowed_direct = {
        ("orders.py", "_set_item_status"),
        ("orders.py", "_set_specimen_status"),
        ("orders.py", "refresh_order_status"),  # derived aggregate order status
        ("orders.py", "sign_order"),
        ("results.py", "_release"),
        ("results.py", "submit_amendment"),
        ("results.py", "cancel_amendment"),
        ("results.py", "verify_amendment"),
    }
    actual = _direct_status_writers(APP / "lab" / "orders.py") | _direct_status_writers(
        APP / "lab" / "results.py"
    )
    assert actual == allowed_direct

    # Only the stage helper constructs event rows in application code.
    constructor_sites = set()
    for path in sorted(APP.rglob("*.py")):
        tree = ast.parse(path.read_text())
        for node in ast.walk(tree):
            if (
                isinstance(node, ast.Call)
                and isinstance(node.func, ast.Name)
                and node.func.id == "LabOrderItemEvent"
            ):
                constructor_sites.add(path.relative_to(BACKEND).as_posix())
    assert constructor_sites == {"app/lab/stage_events.py"}


def test_stage_constants_cover_status_maps():
    from app.lab.stage_constants import (
        ITEM_STATUS_STAGE,
        METRIC_DEFINITIONS,
        SPECIMEN_STATUS_STAGE,
        Stage,
    )

    assert set(ITEM_STATUS_STAGE.values()) <= set(Stage.ALL)
    assert set(SPECIMEN_STATUS_STAGE.values()) <= set(Stage.ALL)
    for definition in METRIC_DEFINITIONS.values():
        assert definition["start"] in Stage.ALL and definition["end"] in Stage.ALL
