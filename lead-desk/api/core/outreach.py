import os
import smtplib
import ssl
from email.message import EmailMessage
from urllib.parse import quote

import httpx
from starlette.concurrency import run_in_threadpool


def whatsapp_url(phone, message):
    return f"https://wa.me/{phone[1:]}?text={quote(message, safe='')}" if phone else None


def email_ready():
    if os.getenv("BREVO_API_KEY"):
        return bool(os.getenv("SENDER_EMAIL"))
    return bool(os.getenv("SMTP_USER") and os.getenv("SMTP_APP_PASSWORD"))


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
    with smtplib.SMTP_SSL("smtp.gmail.com", 465, timeout=10,
                          context=ssl.create_default_context()) as smtp:
        smtp.login(os.environ["SMTP_USER"], os.environ["SMTP_APP_PASSWORD"].replace(" ", ""))
        smtp.send_message(message)

