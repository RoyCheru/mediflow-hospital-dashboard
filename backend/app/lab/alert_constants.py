"""Critical-alert lifecycle constants shared by models, services and tests.

Keeping these values in one module prevents a literal from drifting past the
length of a database column (D-01) and gives readers/UI one vocabulary for
alert delivery states and escalation outcomes.
"""


class AlertDeliveryState:
    PENDING = "pending"
    DELIVERED = "delivered"
    FAILED = "failed"
    NOT_REACHED = "not_reached"
    ALL = (PENDING, DELIVERED, FAILED, NOT_REACHED)


class EscalationOutcome:
    NOTIFIED = "notified"
    FAILED = "failed"
    SKIPPED = "skipped"
    REASSIGNED = "reassigned"
    NOT_REACHED = "not_reached"
    ACKNOWLEDGED = "acknowledged"
    CLOSED_AMENDED_NORMAL = "closed_amended_normal"
    # Legacy value written in SQLite-only dev/test databases before migration
    # 0023 widened the column; readers accept it, writers use the short code.
    LEGACY_CLOSED_AMENDED_NORMAL = "closed_amended_no_longer_critical"
    ALL = (
        NOTIFIED,
        FAILED,
        SKIPPED,
        REASSIGNED,
        NOT_REACHED,
        ACKNOWLEDGED,
        CLOSED_AMENDED_NORMAL,
        LEGACY_CLOSED_AMENDED_NORMAL,
    )


class CriticalAlertReason:
    AMENDED_NO_LONGER_CRITICAL = "amended, no longer critical"


class CriticalAlertSource:
    RELEASE = "release"
    AMENDMENT = "amendment"
    ALL = (RELEASE, AMENDMENT)


class EscalationRecipientRule:
    ORDERING_DOCTOR = "ordering_doctor"
    COVERING_DOCTOR = "covering_doctor"
    DEPARTMENT_HEAD = "department_head"
    ROLE_ADMIN = "role:admin"
    ROLE_DOCTOR = "role:doctor"
    LAB_MANAGER = "role:lab_manager"
    SYSTEM = "system"
    ACKNOWLEDGED = "acknowledged"
    ALL = (
        ORDERING_DOCTOR,
        COVERING_DOCTOR,
        DEPARTMENT_HEAD,
        ROLE_ADMIN,
        ROLE_DOCTOR,
        LAB_MANAGER,
        SYSTEM,
        ACKNOWLEDGED,
    )
