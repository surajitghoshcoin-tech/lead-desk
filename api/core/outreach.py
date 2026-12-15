import os
import smtplib
import ssl
from email.message import EmailMessage
from urllib.parse import quote

import httpx
from starlette.concurrency import run_in_threadpool

from .configs import LeadDetails

REAL_ESTATE_PROMPT = (
    "Treat the lead as an individual buyer or investor considering villas, apartments, or other residential property "
    "for their own purchase. Qualify their budget, preferred location, residential property type and buying timeline. "
    "Write in first person as the direct owner offering villas and apartments with zero brokerage, transparent pricing, "
    "and zero agent commission. Invite them to schedule a direct site visit with you. "
    "Do not invent listings, prices, purchase intent, or prior contact."
)
REAL_ESTATE_MESSAGE = (
    "Hi, I’m the direct owner offering villas and apartments with transparent pricing, "
    "zero brokerage, and zero agent commission. If you’re looking to buy, we can arrange a "
    "direct site visit together. Please share your preferred area, budget, and a convenient time."
)


def home_services_message(categories, *, urgent=False, discovered=False,
                          equipment_requested=False, visit_requested=False):
    if discovered:
        opening = ("Hi, if you or a family member needs a nurse, an attendant, a doctor consultation "
                   "at home, or medical equipment to rent or buy, our team can help.")
        timing = "We’ll check availability and confirm a home visit or delivery window."
    else:
        requested = ", ".join(item.lower() for item in categories) if categories else "care or equipment at home"
        opening = f"Hi, thanks for getting in touch. We’re here to help you or your family with {requested}."
        if urgent:
            opening = "We understand this is time-sensitive. " + opening
        window = "a home visit or delivery window"
        if visit_requested and not equipment_requested:
            window = "a home visit window"
        elif equipment_requested and not visit_requested:
            window = "a home delivery window"
        timing = (f"Once you share your area and when you need help, our scheduling team will "
                  f"check availability and confirm {window}.")
        if equipment_requested:
            timing += " Please tell us whether you’d like to rent or buy the equipment."
    try:
        phone = LeadDetails.normalize_phone(os.getenv("CARE_SUPPORT_PHONE"))
    except ValueError:
        phone = None
    support = (f"You can call or WhatsApp our team directly at {phone}."
               if phone else "Reply with your number and let us know if you’d prefer a call or WhatsApp.")
    emergency = " If you need immediate emergency assistance, contact your local emergency services." if urgent else ""
    return f"{opening} {timing} {support}{emergency}"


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

