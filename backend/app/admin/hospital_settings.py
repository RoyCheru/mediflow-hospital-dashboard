"""Hospital letterhead settings for official documents (LAB-15).

Stored as SystemSetting rows so no migration is needed for the values. Defaults
are blank: no hospital-specific name is hardcoded. The optional logo is kept in
private object storage and embedded in generated reports.
"""

from io import BytesIO
from uuid import uuid4

from PIL import Image, UnidentifiedImageError

from app.common.audit import record_audit
from app.common.errors import unprocessable
from app.extensions import db

DEFAULTS = {
    "hospital.name": "",
    "hospital.address": "",
    "hospital.phone": "",
    "hospital.email": "",
    "hospital.logo_key": None,
    "hospital.logo_content_type": None,
}
FIELDS = (
    ("name", "hospital.name", 160),
    ("address", "hospital.address", 400),
    ("phone", "hospital.phone", 40),
    ("email", "hospital.email", 160),
)


def _get(key):
    from app.notifications.models import SystemSetting

    row = SystemSetting.query.filter_by(key=key).first()
    return row.value if row is not None and row.value is not None else DEFAULTS[key]


def get_profile():
    profile = {name: _get(key) for name, key, _limit in FIELDS}
    profile["logo_key"] = _get("hospital.logo_key")
    profile["logo_content_type"] = _get("hospital.logo_content_type")
    return profile


def serialize(profile=None):
    profile = profile or get_profile()
    return {
        "name": profile.get("name") or "",
        "address": profile.get("address") or "",
        "phone": profile.get("phone") or "",
        "email": profile.get("email") or "",
        "logo_configured": bool(profile.get("logo_key")),
    }


def _validate(values):
    if not isinstance(values, dict):
        raise unprocessable("Invalid hospital profile")
    allowed = {name for name, _key, _limit in FIELDS}
    unknown = sorted(set(values) - allowed)
    if unknown:
        raise unprocessable("Unknown field", {"fields": unknown})
    errors = {}
    for name, _key, limit in FIELDS:
        if name not in values:
            continue
        value = values[name]
        if value is not None and not isinstance(value, str):
            errors[name] = ["Use text"]
        elif isinstance(value, str) and len(value.strip()) > limit:
            errors[name] = [f"At most {limit} characters"]
    if "email" in values and values["email"]:
        email = values["email"].strip()
        if "@" not in email or " " in email:
            errors["email"] = ["Use an email address"]
    if errors:
        raise unprocessable("Invalid hospital profile", errors)


def update(values, actor):
    from app.notifications.models import SystemSetting

    _validate(values)
    before = serialize()
    changed = {}
    for name, key, _limit in FIELDS:
        if name not in values:
            continue
        value = values[name]
        value = value.strip() if isinstance(value, str) else value
        if _get(key) != value:
            changed[key] = value
    for key, value in changed.items():
        row = SystemSetting.query.filter_by(key=key).first()
        if row is None:
            db.session.add(SystemSetting(key=key, value=value, updated_by_id=actor.id))
        else:
            row.value = value
            row.updated_by_id = actor.id
    if changed:
        record_audit(
            "admin.hospital_profile.update",
            "system_setting",
            None,
            actor=actor,
            before=before,
            after=serialize(),
        )
        db.session.commit()
    return get_profile()


def _normalized_logo(file_storage):
    if file_storage is None:
        raise unprocessable("Choose a logo file", {"file": ["Required"]})
    data = file_storage.read(2 * 1024 * 1024 + 1)
    if not data:
        raise unprocessable("The logo file is empty", {"file": ["Empty file"]})
    if len(data) > 2 * 1024 * 1024:
        raise unprocessable("The logo must be at most 2 MB", {"file": ["At most 2 MB"]})
    try:
        image = Image.open(BytesIO(data))
        image.load()
    except (UnidentifiedImageError, OSError) as exc:
        raise unprocessable("Use a JPEG or PNG logo", {"file": ["Unsupported image"]}) from exc
    if image.format not in {"JPEG", "PNG"}:
        raise unprocessable("Use a JPEG or PNG logo", {"file": ["Unsupported image"]})
    # Reportlab embeds JPEG directly. Normalizing here also strips EXIF/metadata.
    rgb = image.convert("RGB")
    rgb.thumbnail((1200, 400))
    out = BytesIO()
    rgb.save(out, format="JPEG", quality=88, optimize=True)
    return out.getvalue(), "image/jpeg"


def save_logo(file_storage, actor):
    from app.integrations.object_storage import get_object_storage
    from app.notifications.models import SystemSetting

    data, content_type = _normalized_logo(file_storage)
    key = f"hospital/logo/{uuid4().hex}.jpg"
    get_object_storage().put(key, data, content_type)
    before = serialize()
    for setting_key, value in (
        ("hospital.logo_key", key),
        ("hospital.logo_content_type", content_type),
    ):
        row = SystemSetting.query.filter_by(key=setting_key).first()
        if row is None:
            db.session.add(SystemSetting(key=setting_key, value=value, updated_by_id=actor.id))
        else:
            row.value = value
            row.updated_by_id = actor.id
    record_audit(
        "admin.hospital_profile.logo",
        "system_setting",
        None,
        actor=actor,
        before=before,
        after={"logo_configured": True, "content_type": content_type},
    )
    db.session.commit()
    return get_profile()


def logo_bytes(profile=None):
    from app.integrations.object_storage import get_object_storage

    profile = profile or get_profile()
    key = profile.get("logo_key")
    if not key:
        return None
    try:
        return get_object_storage().get(key)
    except Exception:  # noqa: BLE001 - a missing logo must not block a report
        return None
