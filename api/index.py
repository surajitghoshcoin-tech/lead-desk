import asyncio
import csv
import io
import json
import os
import secrets
from contextlib import asynccontextmanager
from time import monotonic
from typing import Annotated, Literal

import httpx
from dotenv import load_dotenv
from fastapi import Depends, FastAPI, Header, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field, ValidationError
from sqlalchemy import or_, select, text, update
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from starlette.concurrency import run_in_threadpool
from starlette.datastructures import UploadFile

from api.core.configs import LeadInput, OUTBOUND, PROTECTED, Status, Vertical
from api.core.database import DiscoveredListing, Lead, duplicate, sessions
from api.core.discovery import DiscoveryInput, LocationNotFound, discover
from api.core.graph import pipeline
from api.core.outreach import email_provider, email_ready, probe_email, send_email, whatsapp_url

load_dotenv()
MAX_UPLOAD = 256 * 1024
MAX_ROWS = 10


def authorize(request: Request, authorization: Annotated[str | None, Header()] = None):
    expected = os.getenv("DASHBOARD_TOKEN")
    if request.url.path.startswith("/api/webhook/"):
        allowed = [value for value in (expected, os.getenv("WEBHOOK_TOKEN")) if value]
    else:
        allowed = [expected] if expected else []
    if not allowed and not (os.getenv("VERCEL") or os.getenv("RENDER")):
        return
    if not any(secrets.compare_digest((authorization or "").encode(), f"Bearer {token}".encode())
               for token in allowed):
        raise HTTPException(401, "A valid access token is required.")


def serialize(lead):
    return {
        **lead.data, "id": lead.id, "vertical": lead.vertical, "phone": lead.phone,
        "email": lead.email, "score": lead.score, "urgent": lead.urgent, "hot": lead.hot,
        "status": lead.status, "email_state": lead.email_state, "created_at": lead.created_at,
        "whatsapp_url": whatsapp_url(lead.phone, lead.data["message"]),
    }


def find_existing(factory, payload, source_url=None):
    with factory() as db:
        existing = duplicate(db, payload, source_url)
        return serialize(existing) if existing else None


def persist(factory, payload, outcome, source_url=None):
    draft = outcome["draft"]
    profile = payload.model_dump(exclude={"phone", "email", "vertical", "notes"})
    if payload.vertical in PROTECTED:
        # Restrict retention to scheduling fields and derived categories.
        profile = {"name": payload.name, "city": payload.city}
    if source_url:
        profile.update(company=payload.company, source_url=source_url, address=payload.address,
                       website=payload.website, website_listed=bool(payload.website))
    with factory() as db:
        lead = Lead(
            vertical=payload.vertical, phone=payload.phone, email=payload.email,
            score=draft.score, hot=outcome["hot"], urgent=outcome["urgent"],
            data={**profile, **draft.model_dump(exclude={"score"}),
                  "audit": outcome["audit"], "provider": outcome["provider"],
                  "approved_drafts": outcome["approved_drafts"]},
        )
        db.add(lead)
        try:
            if source_url:
                db.flush()
                db.add(DiscoveredListing(vertical=payload.vertical, source_url=source_url, lead_id=lead.id))
            db.commit()
        except IntegrityError:
            db.rollback()
            existing = duplicate(db, payload, source_url)
            if existing is None:
                raise
            return {**serialize(existing), "deduplicated": True}
        return {**serialize(lead), "deduplicated": False}


async def ingest(factory, payload, source_url=None):
    existing = await run_in_threadpool(find_existing, factory, payload, source_url)
    if existing:
        return {**existing, "deduplicated": True}
    result = await pipeline.ainvoke({"lead": payload, "discovered": bool(source_url)})
    return await run_in_threadpool(persist, factory, payload, result, source_url)


class StatusPatch(BaseModel):
    status: Status


class Approval(BaseModel):
    approve: Literal[True]
    subject: str = Field(min_length=1, max_length=150, pattern=r"^[^\r\n]+$")
    message: str = Field(min_length=1, max_length=1800)


def create_app(database_url=None):
    @asynccontextmanager
    async def lifespan(app):
        app.state.sessions = await run_in_threadpool(sessions, database_url)
        app.state.email_check_lock = asyncio.Lock()
        app.state.email_check = (0.0, False)
        yield
        app.state.sessions.kw["bind"].dispose()

    app = FastAPI(title="Lead Desk", lifespan=lifespan)

    @app.middleware("http")
    async def disable_caching(request, call_next):
        response = await call_next(request)
        response.headers["Cache-Control"] = "no-store"
        return response

    def database_health():
        try:
            with app.state.sessions() as db:
                return db.scalar(text("SELECT 1")) == 1
        except SQLAlchemyError:
            return False

    async def email_health():
        provider = email_provider()
        if not email_ready():
            return {"provider": provider, "configured": False, "ready": False}
        async with app.state.email_check_lock:
            expires, ready = app.state.email_check
            if monotonic() >= expires:
                try:
                    async with asyncio.timeout(3):
                        ready = await probe_email()
                except (httpx.HTTPError, OSError, ValueError, KeyError, TypeError):
                    ready = False
                app.state.email_check = (monotonic() + 60, ready)
        return {"provider": provider, "configured": True, "ready": ready}

    @app.get("/api/health")
    async def health():
        database, email = await asyncio.gather(run_in_threadpool(database_health), email_health())
        return JSONResponse({
            "status": "ok" if database else "unavailable",
            "database": {"ready": database},
            "email": email,
        }, status_code=200 if database else 503)

    @app.post("/api/leads/discover", dependencies=[Depends(authorize)])
    async def discover_leads(payload: DiscoveryInput):
        if not os.getenv("DASHBOARD_TOKEN"):
            raise HTTPException(401, "Configure a dashboard token to discover leads.")
        try:
            candidates = await discover(payload, app.state.sessions)
        except LocationNotFound as exc:
            raise HTTPException(422, str(exc)) from exc
        except (httpx.HTTPError, TimeoutError, ValueError) as exc:
            raise HTTPException(503, "OpenStreetMap search is temporarily unavailable. Try again later.") from exc

        added, duplicates = 0, 0
        seen_contacts, seen_sources = set(), set()
        pending = []
        for lead, source in candidates:
            contacts = {value for value in (lead.phone, lead.email) if value}
            if source in seen_sources or seen_contacts & contacts:
                duplicates += 1
                continue
            seen_contacts.update(contacts)
            seen_sources.add(source)
            pending.append((lead, source))

        while pending and added < payload.limit:
            size = min(payload.limit - added, 4)
            batch, pending = pending[:size], pending[size:]
            results = await asyncio.gather(*(ingest(app.state.sessions, lead, source) for lead, source in batch))
            already_saved = sum(result["deduplicated"] for result in results)
            duplicates += already_saved
            added += len(results) - already_saved
        return {"added": added, "duplicates": duplicates}

    @app.post("/api/webhook/lead", dependencies=[Depends(authorize)])
    async def create_lead(payload: LeadInput):
        return await ingest(app.state.sessions, payload)

    @app.post("/api/webhook/leads/batch", dependencies=[Depends(authorize)])
    async def batch(request: Request):
        try:
            if request.headers.get("content-type", "").startswith("multipart/form-data"):
                async with request.form(max_files=1, max_fields=1) as form:
                    upload = form.get("file")
                    if not isinstance(upload, UploadFile):
                        raise HTTPException(422, "Upload a CSV or JSON file.")
                    data = await upload.read(MAX_UPLOAD + 1)
                    is_csv = (upload.filename or "").lower().endswith(".csv")
            else:
                data = bytearray()
                async for chunk in request.stream():
                    data.extend(chunk)
                    if len(data) > MAX_UPLOAD:
                        break
                is_csv = request.headers.get("content-type", "").startswith("text/csv")
            if len(data) > MAX_UPLOAD:
                raise HTTPException(413, "Maximum upload size is 256 KiB.")
            source = data.decode("utf-8-sig")
            if is_csv:
                rows = [{key: value for key, value in row.items() if key and value}
                        for row in csv.DictReader(io.StringIO(source), strict=True)]
            else:
                rows = json.loads(source)
                if isinstance(rows, dict):
                    rows = rows.get("leads")
        except (ValueError, csv.Error) as exc:
            raise HTTPException(422, "Upload a valid UTF-8 CSV or JSON list.") from exc
        if not isinstance(rows, list) or not 1 <= len(rows) <= MAX_ROWS:
            raise HTTPException(422, f"Upload between 1 and {MAX_ROWS} leads per batch.")
        payloads, errors = [], []
        for index, row in enumerate(rows, start=1):
            try:
                lead = LeadInput.model_validate(row)
                if lead.vertical not in OUTBOUND:
                    raise ValueError("Bulk upload is for web_design and software_sales leads.")
                payloads.append(lead)
            except (ValidationError, ValueError) as exc:
                fields = ", ".join(".".join(map(str, err["loc"])) or "row"
                                   for err in exc.errors()) if isinstance(exc, ValidationError) else str(exc)
                errors.append({"row": index, "error": fields})
        if errors:
            raise HTTPException(422, {"invalid_rows": errors})
        return {"leads": [await ingest(app.state.sessions, payload) for payload in payloads]}

    @app.get("/api/leads", dependencies=[Depends(authorize)])
    def list_leads(vertical: Vertical | None = None, status: Status | None = None):
        with app.state.sessions() as db:
            has_contact = or_(Lead.phone.is_not(None), Lead.email.is_not(None))
            statement = select(Lead).order_by(Lead.urgent.desc(), has_contact.desc(), Lead.hot.desc(),
                                             Lead.score.desc(), Lead.id.desc())
            if vertical:
                statement = statement.where(Lead.vertical == vertical)
            if status:
                statement = statement.where(Lead.status == status)
            return {"leads": [serialize(item) for item in db.scalars(statement)],
                    "smtp_enabled": email_ready()}

    @app.patch("/api/leads/{id}/status", dependencies=[Depends(authorize)])
    def set_status(id: int, patch: StatusPatch):
        with app.state.sessions() as db:
            lead = db.get(Lead, id)
            if lead is None:
                raise HTTPException(404, "Lead not found.")
            lead.status = patch.status
            db.commit()
            return serialize(lead)

    def claim_email(id: int, approval: Approval):
        with app.state.sessions() as db:
            lead = db.get(Lead, id)
            if lead is None or not lead.email:
                raise HTTPException(404, "No email address for this lead.")
            if lead.vertical in PROTECTED and (
                approval.message not in lead.data["approved_drafts"] or approval.subject != lead.data["subject"]
            ):
                raise HTTPException(422, "Use the approved scheduling draft for this lead.")
            claim = db.execute(update(Lead).where(Lead.id == id, Lead.email_state == "unsent")
                               .values(email_state="pending"))
            if not claim.rowcount:
                raise HTTPException(409, "Email already sent or pending verification.")
            recipient = lead.email
            db.commit()
        return recipient

    def finish_email(id: int, state: str):
        with app.state.sessions() as db:
            lead = db.get(Lead, id)
            lead.email_state = state
            if state == "sent" and lead.status in {"new", "qualified"}:
                lead.status = "contacted"
            db.commit()
            return serialize(lead)

    @app.post("/api/leads/{id}/send-email", dependencies=[Depends(authorize)])
    async def approve_email(id: int, approval: Approval):
        if not email_ready():
            raise HTTPException(503, "Email delivery is not configured.")
        recipient = await run_in_threadpool(claim_email, id, approval)
        try:
            await send_email(recipient, approval.subject, approval.message)
        except httpx.HTTPStatusError as error:
            if 400 <= error.response.status_code < 500 and error.response.status_code not in {408, 409}:
                await run_in_threadpool(finish_email, id, "unsent")
                raise HTTPException(502, "Brevo rejected the email. Check Brevo settings and retry.") from None
            raise HTTPException(502, "Email outcome could not be confirmed. Check provider logs.") from None
        except (httpx.RequestError, OSError, ValueError):
            raise HTTPException(502, "Email outcome could not be confirmed. Check provider logs.") from None
        return await run_in_threadpool(finish_email, id, "sent")

    origins = [origin.strip().rstrip("/") for origin in os.getenv("ALLOWED_ORIGINS", "").split(",")
               if origin.strip()]
    frontend = os.getenv("FRONTEND_URL", "").strip().rstrip("/")
    if frontend:
        origins.append(frontend)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=origins,
        allow_origin_regex=r"https://(?:[a-z0-9-]+\.)+pages\.dev",
        allow_methods=["GET", "POST", "PATCH"],
        allow_headers=["Authorization", "Content-Type"],
    )
    return app


app = create_app()

