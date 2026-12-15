import os
import smtplib
import ssl
from email.message import EmailMessage
from urllib.parse import quote

import httpx
from starlette.concurrency import run_in_threadpool

REAL_ESTATE_PROMPT = (
    "Write in first person as the direct property owner offering a zero-brokerage sale. "
    "Include the phrases 'direct owner' and 'zero brokerage', and invite a site visit. "
    "Do not invent listings, prices, or prior contact."
)
REAL_ESTATE_MESSAGE = (
    "Hi, I’m the direct owner offering a property sale with zero brokerage. "
    "Would you be open to a site visit? Please share a convenient date and time."
)


def whatsapp_url(phone, message):
    return f"https://wa.me/{phone[1:]}?text={quote(message, safe='')}" if phone else None


def email_provider():
    if os.getenv("BREVO_API_KEY"):
        return "brevo"
    if os.getenv("SMTP_USER") or os.getenv("SMTP_APP_PASSWORD"):
        return "smtp"
    return None


def email_ready():
    provider = email_provider()
    if provider == "brevo":
        return bool(os.getenv("SENDER_EMAIL"))
    return provider == "smtp" and bool(os.getenv("SMTP_USER") and os.getenv("SMTP_APP_PASSWORD"))


async def probe_email():
    if email_provider() == "brevo":
        async with httpx.AsyncClient(timeout=2) as client:
            response = await client.get("https://api.brevo.com/v3/senders",
                                        headers={"api-key": os.environ["BREVO_API_KEY"]})
            response.raise_for_status()
        sender_email = os.environ["SENDER_EMAIL"].casefold()
        return any(sender.get("active") is True and sender.get("email", "").casefold() == sender_email
                   for sender in response.json()["senders"])
    return await run_in_threadpool(probe_smtp)


def smtp_connection(timeout):
    return smtplib.SMTP_SSL("smtp.gmail.com", 465, timeout=timeout,
                            context=ssl.create_default_context())


def smtp_login(smtp):
    smtp.login(os.environ["SMTP_USER"], os.environ["SMTP_APP_PASSWORD"].replace(" ", ""))


def probe_smtp():
    with smtp_connection(timeout=2) as smtp:
        smtp_login(smtp)
    return True


async def send_email(recipient, subject, body):
    key = os.getenv("BREVO_API_KEY")
    if not key:
        await run_in_threadpool(send_smtp, recipient, subject, body)
        return

    sender_email = os.environ["SENDER_EMAIL"]
    payload = {
        "sender": {"email": sender_email, "name": os.getenv("SENDER_NAME") or "Lead Desk"},
        "to": [{"email": recipient}],
        "subject": subject,
        "textContent": body,
    }
    async with httpx.AsyncClient(timeout=10) as client:
        response = await client.post("https://api.brevo.com/v3/smtp/email",
                                     headers={"api-key": key}, json=payload)
        response.raise_for_status()


def send_smtp(recipient, subject, body):
    message = EmailMessage()
    message["From"] = os.environ["SMTP_USER"]
    message["To"] = recipient
    message["Subject"] = subject
    message.set_content(body)
    with smtp_connection(timeout=10) as smtp:
        smtp_login(smtp)
        smtp.send_message(message)

