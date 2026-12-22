"""Stage-event vocabulary, metric definitions and TAT targets for lab items."""

from __future__ import annotations


class Stage:
    ORDERED = "ordered"
    BILLING_CLEARED = "billing_cleared"
    COLLECTED = "collected"
    RECEIVED = "received"
    PROCESSING_STARTED = "processing_started"
    RESULTED = "resulted"
    VERIFICATION_HELD = "verification_held"
    VERIFIED = "verified"
    RELEASED = "released"
    REVIEWED = "reviewed"
    SHARED = "shared"
    REJECTED = "rejected"
    RECOLLECTION_REQUESTED = "recollection_requested"
    CANCELLED = "cancelled"
    CRITICAL_ACKNOWLEDGED = "critical_acknowledged"
    AMENDED = "amended"
    AMENDMENT_STARTED = "amendment_started"
    AMENDMENT_SUBMITTED = "amendment_submitted"
    AMENDMENT_CANCELLED = "amendment_cancelled"
    ALL = (
        ORDERED,
        BILLING_CLEARED,
        COLLECTED,
        RECEIVED,
        PROCESSING_STARTED,
        RESULTED,
        VERIFICATION_HELD,
        VERIFIED,
        RELEASED,
        REVIEWED,
        SHARED,
        REJECTED,
        RECOLLECTION_REQUESTED,
        CANCELLED,
        CRITICAL_ACKNOWLEDGED,
        AMENDED,
        AMENDMENT_STARTED,
        AMENDMENT_SUBMITTED,
        AMENDMENT_CANCELLED,
    )


class EventSource:
    USER = "user"
    SYSTEM = "system"
    BACKFILL = "backfill"
    ALL = (USER, SYSTEM, BACKFILL)


class TatMetric:
    COLLECTED_TO_VERIFIED = "collected_to_verified"
    RECEIVED_TO_VERIFIED = "received_to_verified"
    VERIFIED_TO_CRITICAL_ACKNOWLEDGED = "verified_to_critical_acknowledged"
    ALL = (
        COLLECTED_TO_VERIFIED,
        RECEIVED_TO_VERIFIED,
        VERIFIED_TO_CRITICAL_ACKNOWLEDGED,
    )


# One definition per metric: start/end stage and display label. TAT targets in
# the catalog measure collected -> verified (the lab turnaround definition).
METRIC_DEFINITIONS = {
    TatMetric.COLLECTED_TO_VERIFIED: {
        "start": Stage.COLLECTED,
        "end": Stage.VERIFIED,
        "label": "Collected to verified",
    },
    TatMetric.RECEIVED_TO_VERIFIED: {
        "start": Stage.RECEIVED,
        "end": Stage.VERIFIED,
        "label": "Received to verified",
    },
    TatMetric.VERIFIED_TO_CRITICAL_ACKNOWLEDGED: {
        "start": Stage.VERIFIED,
        "end": Stage.CRITICAL_ACKNOWLEDGED,
        "label": "Verified to critical acknowledged",
    },
}
CATALOG_TARGET_METRIC = TatMetric.COLLECTED_TO_VERIFIED

# Existing item/specimen statuses map to one event stage. Specialised stages
# (ordered, rejected, recollection_requested, verification_held, released,
# reviewed, shared, critical_acknowledged) are written by their own transitions.
ITEM_STATUS_STAGE = {
    "cleared_for_lab": Stage.BILLING_CLEARED,
    "sample_collected": Stage.COLLECTED,
    "sample_received": Stage.RECEIVED,
    "in_processing": Stage.PROCESSING_STARTED,
    "results_entered": Stage.RESULTED,
    "verified": Stage.VERIFIED,
    "amended": Stage.AMENDED,
    "cancelled": Stage.CANCELLED,
}
SPECIMEN_STATUS_STAGE = {
    "collected": Stage.COLLECTED,
    "received": Stage.RECEIVED,
    "in_processing": Stage.PROCESSING_STARTED,
    "rejected": Stage.REJECTED,
}
TAT_UNKNOWN = "unknown"
