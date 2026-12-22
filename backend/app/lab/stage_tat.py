"""TAT metric calculations and catalog target helpers."""

from __future__ import annotations

from datetime import timedelta

from app.common.base import as_utc
from app.lab.stage_constants import (
    CATALOG_TARGET_METRIC,
    METRIC_DEFINITIONS,
    TAT_UNKNOWN,
    Stage,
    TatMetric,
)


def catalog_tat_minutes(item):
    """Pinned catalog target in minutes for the item's order priority, or None."""
    from app.extensions import db
    from app.lab.models import LabCatalogVersion

    version = db.session.get(LabCatalogVersion, item.catalog_version_id)
    if version is None:
        return None
    snapshot = version.snapshot or {}
    priority = getattr(getattr(item, "order", None), "priority", "routine")
    raw = snapshot.get("tat_stat_minutes" if priority == "stat" else "tat_routine_minutes")
    if isinstance(raw, bool) or not isinstance(raw, int) or raw <= 0:
        return None
    return raw


def expected_ready_at(item, collected_at=None):
    """Target from collected -> verified; None when no target is configured."""
    base = as_utc(collected_at or getattr(item, "collected_at", None))
    if base is None:
        return None
    minutes = catalog_tat_minutes(item)
    if minutes is None:
        return None
    return base + timedelta(minutes=minutes)


def _value(event, key):
    if isinstance(event, dict):
        return event.get(key)
    return getattr(event, key, None)


def _event_timeline(events):
    rows = []
    for event in events:
        moment = as_utc(_value(event, "occurred_at"))
        stage = _value(event, "stage")
        if moment is None or stage is None:
            continue
        rows.append((moment, stage))
    rows.sort(key=lambda row: row[0])
    return rows


def compute_tat(events, metric_key):
    """Return elapsed minutes for one metric, or ``"unknown"`` when incomplete.

    Events are ordered by time. A recollection request restarts the attempt
    from the first collection stage after it; without a request the latest
    collection is the start of the current attempt. Durations use UTC instants,
    so timezone offsets and daylight-saving transitions are handled by elapsed
    time rather than wall-clock subtraction.
    """
    if metric_key not in METRIC_DEFINITIONS:
        raise ValueError(f"Unknown TAT metric: {metric_key}")
    definition = METRIC_DEFINITIONS[metric_key]
    timeline = _event_timeline(events)
    if not timeline:
        return TAT_UNKNOWN
    requests = [moment for moment, stage in timeline if stage == Stage.RECOLLECTION_REQUESTED]
    boundary = max(requests) if requests else None
    if boundary is not None:
        timeline = [row for row in timeline if row[0] >= boundary]
    start_stage = definition["start"]
    end_stage = definition["end"]
    found = [(index, row) for index, row in enumerate(timeline) if row[1] == start_stage]
    if start_stage == Stage.COLLECTED:
        if not found:
            return TAT_UNKNOWN
        # With a recollection boundary, the first collection after the request
        # starts the current attempt; otherwise the latest collection does.
        start_index, start = found[0] if boundary is not None else found[-1]
    else:
        if not found:
            return TAT_UNKNOWN
        start_index, start = found[0]
    for moment, stage in timeline[start_index + 1 :]:
        if stage == end_stage and moment >= start[0]:
            minutes = (moment - start[0]).total_seconds() / 60
            return round(minutes, 2)
    return TAT_UNKNOWN


def compute_tat_metrics(events):
    return {metric: compute_tat(events, metric) for metric in TatMetric.ALL}


__all__ = [
    "CATALOG_TARGET_METRIC",
    "TAT_UNKNOWN",
    "catalog_tat_minutes",
    "compute_tat",
    "compute_tat_metrics",
    "expected_ready_at",
]
