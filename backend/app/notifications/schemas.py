from marshmallow import EXCLUDE, Schema, fields


class TemplateUpdateSchema(Schema):
    class Meta:
        unknown = EXCLUDE

    name = fields.String(required=False)
    subject = fields.String(required=False, allow_none=True)
    body = fields.String(required=False)
    whatsapp_template_name = fields.String(required=False, allow_none=True)
    is_active = fields.Boolean(required=False)


class RuleUpdateSchema(Schema):
    class Meta:
        unknown = EXCLUDE

    recipient_roles = fields.List(fields.String(), required=False)
    channels = fields.List(fields.String(), required=False)
    enabled = fields.Boolean(required=False)
    template_key = fields.String(required=False, allow_none=True)
    severity = fields.String(required=False)
    threshold_minutes = fields.Integer(required=False, allow_none=True)
    escalation_minutes = fields.Integer(required=False, allow_none=True)
    aging_days = fields.List(fields.Integer(), required=False, allow_none=True)
    reminder_offsets = fields.List(fields.Integer(), required=False, allow_none=True)
    quiet_hours_exempt = fields.Boolean(required=False)


class ChannelUpdateSchema(Schema):
    class Meta:
        unknown = EXCLUDE

    provider = fields.String(required=False)
    settings = fields.Dict(required=False)
    secrets = fields.Dict(required=False)
    enabled = fields.Boolean(required=False)
    password = fields.String(required=False, load_only=True)


class TestMessageSchema(Schema):
    class Meta:
        unknown = EXCLUDE

    recipient = fields.String(required=True)


class SettingsUpdateSchema(Schema):
    class Meta:
        unknown = EXCLUDE

    settings = fields.Dict(required=True)
