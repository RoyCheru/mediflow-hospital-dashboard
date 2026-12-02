"""LOINC import and mapping (LAB-5). No LOINC content ships with MediFlow.

The user downloads the official table (free LOINC account) and runs
``flask lab-import-loinc /path/to/Loinc.csv``. Seed definitions carry lookup
hints, never LOINC numbers; ``flask lab-map-loinc`` resolves them: exactly one
match sets ``mapped``, none leaves ``pending``, several set ``ambiguous`` with
the candidates reported.

Rows with an EXTERNAL_COPYRIGHT_NOTICE are imported (read-only) but never
offered in the picker or chosen by the mapper, and their count is logged.
"""

import csv
from datetime import datetime, timezone

from sqlalchemy import func

from app.common.audit import record_audit
from app.extensions import db
from app.lab.models import LabPanel, LabParameter, LabTest, LoincStatus, LoincTerm

COLUMNS = {
    "loinc_num": "LOINC_NUM",
    "component": "COMPONENT",
    "property": "PROPERTY",
    "time_aspect": "TIME_ASPCT",
    "system": "SYSTEM",
    "scale": "SCALE_TYP",
    "method": "METHOD_TYP",
    "loinc_class": "CLASS",
    "status": "STATUS",
    "long_common_name": "LONG_COMMON_NAME",
    "short_name": "SHORTNAME",
    "external_copyright_notice": "EXTERNAL_COPYRIGHT_NOTICE",
}
LIMITS = {
    "loinc_num": 10,
    "component": 255,
    "property": 30,
    "time_aspect": 30,
    "system": 100,
    "scale": 30,
    "method": 100,
    "loinc_class": 40,
    "status": 20,
    "long_common_name": 400,
    "short_name": 80,
}
BATCH = 2000


def _row(record):
    row = {}
    for field, column in COLUMNS.items():
        value = (record.get(column) or "").strip() or None
        if value is not None and field in LIMITS:
            value = value[: LIMITS[field]]
        row[field] = value
    return row


def _upsert(rows):
    dialect = db.engine.dialect.name
    if dialect == "postgresql":
        from sqlalchemy.dialects.postgresql import insert
    else:
        from sqlalchemy.dialects.sqlite import insert
    statement = insert(LoincTerm.__table__).values(rows)
    updates = {name: statement.excluded[name] for name in COLUMNS if name != "loinc_num"}
    db.session.execute(statement.on_conflict_do_update(index_elements=["loinc_num"], set_=updates))


def import_loinc(path, version=None):
    """Load (or refresh) the LOINC table from the standard Loinc.csv. Idempotent."""
    with open(path, newline="", encoding="utf-8-sig") as handle:
        reader = csv.DictReader(handle)
        missing = {"LOINC_NUM", "COMPONENT", "LONG_COMMON_NAME"} - set(reader.fieldnames or [])
        if missing:
            raise ValueError(f"Not a LOINC table: missing columns {', '.join(sorted(missing))}")
        total, excluded, seen_versions, batch = 0, 0, set(), []
        for record in reader:
            row = _row(record)
            if not row["loinc_num"]:
                continue
            total += 1
            if row["external_copyright_notice"]:
                excluded += 1
            if record.get("VersionLastChanged"):
                seen_versions.add(record["VersionLastChanged"].strip())
            batch.append(row)
            if len(batch) >= BATCH:
                _upsert(batch)
                batch = []
        if batch:
            _upsert(batch)
    version = version or (max(seen_versions, key=_version_key) if seen_versions else "unknown")
    info = {
        "version": version,
        "imported_at": datetime.now(timezone.utc).isoformat(),
        "rows": total,
        "excluded_copyright_rows": excluded,
        "source": str(path),
    }
    from app.notifications.models import SystemSetting

    meta = SystemSetting.query.filter_by(key="lab.loinc_import").first()
    if meta is None:
        db.session.add(SystemSetting(key="lab.loinc_import", value=info))
    else:
        meta.value = info
    record_audit("lab.loinc.import", "lab_loinc", None, actor_role="SYSTEM", after=info)
    db.session.commit()
    return {**info, "table_count": LoincTerm.query.count()}


def _version_key(value):
    return tuple(int(part) if part.isdigit() else 0 for part in value.split("."))


def candidates(hint, limit=10):
    """LOINC terms matching a hint. A hint without a method only matches terms
    without a method (the generic term); deprecated and copyright rows excluded."""
    if not hint:
        return []
    query = LoincTerm.query.filter(
        func.coalesce(LoincTerm.external_copyright_notice, "") == "",
        func.upper(func.coalesce(LoincTerm.status, "ACTIVE")).notin_(["DEPRECATED", "DISCOURAGED"]),
    )
    if hint.get("search"):
        for word in str(hint["search"]).split()[:6]:
            query = query.filter(LoincTerm.long_common_name.ilike(f"%{word}%"))
    else:
        if not hint.get("component"):
            return []
        query = query.filter(func.lower(LoincTerm.component) == hint["component"].lower())
        for field in ("system", "property", "scale"):
            if hint.get(field):
                column = getattr(LoincTerm, field)
                query = query.filter(func.lower(column) == hint[field].lower())
        if hint.get("method"):
            query = query.filter(func.lower(LoincTerm.method) == hint["method"].lower())
        else:
            query = query.filter(func.coalesce(LoincTerm.method, "") == "")
    return query.order_by(LoincTerm.loinc_num).limit(limit + 1).all()


def map_loinc():
    """Resolve pending and ambiguous hints. Manual picks are never changed."""
    report = {"mapped": [], "ambiguous": [], "pending": []}
    if LoincTerm.query.first() is None:
        return {**report, "note": "No LOINC table imported; everything stays pending."}
    items = [
        *[("test", item) for item in LabTest.query.all()],
        *[("panel", item) for item in LabPanel.query.all()],
        *[("parameter", item) for item in LabParameter.query.filter_by(is_active=True)],
    ]
    for kind, item in items:
        if item.loinc_status not in (LoincStatus.PENDING, LoincStatus.AMBIGUOUS):
            continue
        label = item.code if kind != "parameter" else f"{item.test.code}.{item.code}"
        found = candidates(item.loinc_hint)
        owner = item.test if kind == "parameter" else item
        if len(found) == 1:
            if owner.workflow_status == "approved":
                owner.workflow_status = "draft"  # a mapped code changes the definition
            item.loinc_code, item.loinc_status = found[0].loinc_num, LoincStatus.MAPPED
            report["mapped"].append({"item": label, "loinc": found[0].loinc_num})
        elif len(found) > 1:
            item.loinc_code, item.loinc_status = None, LoincStatus.AMBIGUOUS
            report["ambiguous"].append(
                {
                    "item": label,
                    "candidates": [
                        {"loinc": term.loinc_num, "name": term.long_common_name}
                        for term in found[:10]
                    ],
                }
            )
        else:
            item.loinc_code, item.loinc_status = None, LoincStatus.PENDING
            report["pending"].append({"item": label, "hint": item.loinc_hint})
    record_audit(
        "lab.loinc.map",
        "lab_catalog",
        None,
        actor_role="SYSTEM",
        after={key: len(value) for key, value in report.items()},
    )
    db.session.commit()
    return report
