"""Admin integration settings: MinIO storage (ADM-7). Admin only."""

from flask import Blueprint, request

from app.common.decorators import auth_required, current_user
from app.common.enums import Role
from app.common.responses import ok
from app.integrations import storage_settings

bp = Blueprint("integrations", __name__)


@bp.get("/admin/integrations/storage")
@auth_required(Role.ADMIN)
def get_storage():
    return ok(storage_settings.serialize(storage_settings.get_config()))


@bp.patch("/admin/integrations/storage")
@auth_required(Role.ADMIN)
def update_storage():
    config = storage_settings.update(request.get_json(silent=True), current_user())
    return ok(storage_settings.serialize(config))


@bp.post("/admin/integrations/storage/test")
@auth_required(Role.ADMIN)
def test_storage():
    success, config = storage_settings.test_connection(current_user())
    return ok({"success": success, **storage_settings.serialize(config)})
