import smtplib
import ssl
import uuid
from email.message import EmailMessage

import requests
from flask import current_app

from app.integrations.base import ProviderRejected


class MessagingGateway:
    def send_whatsapp(self, to, template_name, parameters=None):
        raise NotImplementedError

    def send_email(self, to, subject, body):
        raise NotImplementedError

    def send_sms(self, to, body):
        raise NotImplementedError


class ConsoleMessagingGateway(MessagingGateway):
    def send_whatsapp(self, to, template_name, parameters=None):
        current_app.logger.info(
            "Simulated WhatsApp to=%s template=%s params=%s",
            _mask(to),
            template_name,
            parameters or {},
        )
        return {"provider_reference": f"wa-sim-{uuid.uuid4().hex[:12]}", "status": "SENT"}

    def send_email(self, to, subject, body):
        current_app.logger.info("Simulated email to=%s subject=%s", _mask(to), subject)
        return {"provider_reference": f"email-sim-{uuid.uuid4().hex[:12]}", "status": "SENT"}

    def send_sms(self, to, body):
        current_app.logger.info("Simulated SMS to=%s", _mask(to))
        return {"provider_reference": f"sms-sim-{uuid.uuid4().hex[:12]}", "status": "SENT"}


class TwilioWhatsAppGateway(MessagingGateway):
    def __init__(self, settings=None, secrets=None):
        self.settings = settings or {}
        self.secrets = secrets or {}

    def send_whatsapp(self, to, template_name, parameters=None):
        sid = self.secrets.get("account_sid") or current_app.config.get("TWILIO_ACCOUNT_SID")
        token = self.secrets.get("auth_token") or current_app.config.get("TWILIO_AUTH_TOKEN")
        sender = self.settings.get("sender_number") or current_app.config.get(
            "TWILIO_WHATSAPP_FROM"
        )
        if not all([sid, token, sender]):
            raise ProviderRejected("Twilio WhatsApp is not configured")
        response = requests.post(
            f"https://api.twilio.com/2010-04-01/Accounts/{sid}/Messages.json",
            auth=(sid, token),
            data={
                "From": sender,
                "To": f"whatsapp:{to}",
                "Body": template_name,
            },
            timeout=(5, 20),
        )
        if response.status_code >= 400:
            raise ProviderRejected("WhatsApp delivery request failed")
        return {
            "provider_reference": response.json().get("sid"),
            "status": "SENT",
        }


class ResendEmailGateway(MessagingGateway):
    def send_whatsapp(self, to, template_name, parameters=None):
        raise ProviderRejected("WhatsApp is not configured for this gateway")

    def send_sms(self, to, body):
        raise ProviderRejected("SMS is not configured for this gateway")

    def send_email(self, to, subject, body):
        key = current_app.config.get("RESEND_API_KEY")
        if not key:
            raise ProviderRejected("Email provider is not configured")
        response = requests.post(
            "https://api.resend.com/emails",
            headers={"Authorization": f"Bearer {key}"},
            json={
                "from": current_app.config.get("EMAIL_FROM"),
                "to": [to],
                "subject": subject,
                "html": body,
            },
            timeout=(5, 20),
        )
        if response.status_code >= 400:
            raise ProviderRejected("Email delivery request failed")
        return {
            "provider_reference": response.json().get("id"),
            "status": "SENT",
        }


def get_messaging_gateway() -> MessagingGateway:
    mode = current_app.config.get("MESSAGING_MODE")
    if mode == "twilio":
        return TwilioWhatsAppGateway()
    if mode == "resend":
        return ResendEmailGateway()
    return ConsoleMessagingGateway()


def _mask(value):
    if not value:
        return value
    value = str(value)
    if len(value) <= 4:
        return "****"
    return value[:2] + "*" * (len(value) - 4) + value[-2:]


class SmtpEmailGateway(MessagingGateway):
    def __init__(self, settings=None, secrets=None):
        self.settings = settings or {}
        self.secrets = secrets or {}

    def send_whatsapp(self, to, template_name, parameters=None):
        raise ProviderRejected("WhatsApp is not configured for this gateway")

    def send_sms(self, to, body):
        raise ProviderRejected("SMS is not configured for this gateway")

    def send_email(self, to, subject, body):
        host = self.settings.get("host") or current_app.config.get("SMTP_HOST")
        port = int(self.settings.get("port") or current_app.config.get("SMTP_PORT", 587))
        sender = self.settings.get("from_email") or current_app.config.get("EMAIL_FROM")
        username = self.settings.get("username") or current_app.config.get("SMTP_USERNAME")
        password = self.secrets.get("password") or current_app.config.get("SMTP_PASSWORD")
        if not host or not sender:
            raise ProviderRejected("SMTP is not configured")
        message = EmailMessage()
        from_name = self.settings.get("from_name") or current_app.config.get(
            "EMAIL_FROM_NAME", "MediFlow"
        )
        message["From"] = f"{from_name} <{sender}>"
        message["To"] = to
        message["Subject"] = subject
        message["Reply-To"] = self.settings.get("reply_to") or sender
        message.set_content(body)
        security = self.settings.get("security", "starttls")
        with smtplib.SMTP(host, port, timeout=15) as client:
            if security == "tls":
                client.starttls(context=ssl.create_default_context())
            if username and password:
                client.login(username, password)
            client.send_message(message)
        return {"provider_reference": f"smtp-{uuid.uuid4().hex[:12]}", "status": "SENT"}


class TwilioSmsGateway(MessagingGateway):
    def __init__(self, settings=None, secrets=None):
        self.settings = settings or {}
        self.secrets = secrets or {}

    def send_whatsapp(self, to, template_name, parameters=None):
        raise ProviderRejected("WhatsApp is not configured for this gateway")

    def send_email(self, to, subject, body):
        raise ProviderRejected("Email is not configured for this gateway")

    def send_sms(self, to, body):
        sid = self.secrets.get("account_sid") or current_app.config.get("TWILIO_ACCOUNT_SID")
        token = self.secrets.get("auth_token") or current_app.config.get("TWILIO_AUTH_TOKEN")
        sender = self.settings.get("sender_id") or current_app.config.get("TWILIO_SMS_FROM")
        if not all([sid, token, sender]):
            raise ProviderRejected("Twilio SMS is not configured")
        response = requests.post(
            f"https://api.twilio.com/2010-04-01/Accounts/{sid}/Messages.json",
            auth=(sid, token),
            data={"From": sender, "To": to, "Body": body},
            timeout=(5, 20),
        )
        if response.status_code >= 400:
            raise ProviderRejected("SMS delivery request failed")
        return {"provider_reference": response.json().get("sid"), "status": "SENT"}


def send_channel_message(channel, config, secrets, to, template_key, payload, subject, body):
    provider = (config or {}).get("provider") or "console"
    if provider == "console" or current_app.config.get("MESSAGING_MODE") == "console":
        gateway = ConsoleMessagingGateway()
    elif channel == "EMAIL" and provider == "smtp":
        gateway = SmtpEmailGateway(config, secrets)
    elif channel == "SMS" and provider == "twilio":
        gateway = TwilioSmsGateway(config, secrets)
    elif channel == "WHATSAPP" and provider == "twilio":
        gateway = TwilioWhatsAppGateway(config, secrets)
    elif channel == "EMAIL":
        gateway = ResendEmailGateway()
    else:
        raise ProviderRejected(f"Unsupported {channel} provider")
    if channel == "EMAIL":
        return gateway.send_email(to, subject, body)
    if channel == "SMS":
        return gateway.send_sms(to, body)
    return gateway.send_whatsapp(to, template_key, payload)
