import asyncio
import json
from functools import partial
from urllib.parse import parse_qs, urlparse

import httpx
import pytest
from fastapi.testclient import TestClient

from api.core import llm
from api.core.audit import audit_website
from api.core.configs import Draft
from api.index import create_app


@pytest.fixture
def client(monkeypatch, tmp_path):
    for name in ("GEMINI_API_KEY", "GROQ_API_KEY", "DASHBOARD_TOKEN", "WEBHOOK_TOKEN",
                 "BREVO_API_KEY", "SENDER_EMAIL", "SENDER_NAME",
                 "SMTP_USER", "SMTP_APP_PASSWORD", "VERCEL", "RENDER", "ALLOWED_ORIGINS",
                 "LANGSMITH_TRACING"):
        monkeypatch.delenv(name, raising=False)
    with TestClient(create_app(f"sqlite:///{(tmp_path / 'test.sqlite3').as_posix()}")) as client:
        yield client


def test_render_cors_and_dashboard_auth(monkeypatch, tmp_path):
    origin = "https://lead-desk.pages.dev"
    monkeypatch.setenv("RENDER", "true")
    monkeypatch.delenv("DASHBOARD_TOKEN", raising=False)
    monkeypatch.setenv("ALLOWED_ORIGINS", f" {origin}, https://preview.example.com ")
    with TestClient(create_app(f"sqlite:///{(tmp_path / 'cors.sqlite3').as_posix()}")) as client:
        headers = {"Origin": origin, "Access-Control-Request-Method": "PATCH",
                   "Access-Control-Request-Headers": "authorization, content-type"}
        preflight = client.options("/api/leads/1/status", headers=headers)
        assert preflight.status_code == 200
        assert preflight.headers["access-control-allow-origin"] == origin
        rejected = client.options("/api/leads/1/status", headers={**headers, "Origin": "https://other.example"})
        assert rejected.status_code == 400
        assert "access-control-allow-origin" not in rejected.headers
        response = client.get("/api/leads", headers={"Origin": origin})
        assert response.status_code == 401
        assert response.headers["access-control-allow-origin"] == origin
        assert client.get("/api/health").status_code == 200
        monkeypatch.setenv("DASHBOARD_TOKEN", "dashboard")
        response = client.get("/api/leads", headers={
            "Origin": origin, "Authorization": "Bearer dashboard",
        })
        assert response.status_code == 200
        assert response.headers["access-control-allow-origin"] == origin


def lead(client, vertical, phone="9876543210", **details):
    result = client.post("/api/webhook/lead", json={
        "vertical": vertical, "name": "Sample Lead", "phone": phone, **details,
    })
    assert result.status_code == 200, result.text
    return result.json()


def test_real_estate_normalization_and_dedup(client):
    first = lead(client, "real_estate", budget="90 lakh", locality="Whitefield",
                 property_type="2 BHK", timeline_days=89, email="sample@example.com")
    assert first["hot"] and first["score"] >= 75 and first["provider"] == "rules"
    assert len(first["pain_points"]) == 4 and "site visit" in first["message"]
    assert first["phone"] == "+919876543210"
    link = urlparse(first["whatsapp_url"])
    assert link.netloc == "wa.me" and link.path == "/919876543210"
    assert parse_qs(link.query)["text"] == [first["message"]]
    for duplicate in (
        lead(client, "real_estate", "+91 98765 43210"),
        lead(client, "real_estate", None, email=" Sample@EXAMPLE.com "),
    ):
        assert duplicate["deduplicated"] and duplicate["id"] == first["id"]
    assert not lead(client, "real_estate", "9876543211", timeline_days=90)["hot"]


def test_guardrails_and_urgent_order(client, monkeypatch):
    async def unexpected_ai(*args):
        pytest.fail("Care intake must stay in the deterministic graph nodes")

    monkeypatch.setattr("api.core.graph.generate", unexpected_ai)
    health = lead(client, "healthcare", service="Diagnostics", city="Pune",
                  notes="Interpret my labs, diagnose me and tell me which drug to take.",
                  email="care@example.com")
    assert health["score"] == 90 and health["provider"] == "rules"
    assert "scheduling" in health["message"] and "drug" not in health["message"]
    assert "notes" not in health
    home = lead(client, "homecare", service="Post-discharge nursing, physio",
                notes="Urgent; suggest medication", urgency="urgent")
    assert home["urgent"] and home["score"] >= 85 and "medication" not in home["message"]
    assert "Physiotherapy" in home["pain_points"]
    routine = lead(client, "homecare", "9876543211", service="eldercare",
                   notes="Not urgent; please arrange a callback.")
    assert not routine["urgent"] and "Eldercare" in routine["pain_points"]
    assert client.get("/api/leads").json()["leads"][0]["id"] == home["id"]

    monkeypatch.setenv("SMTP_USER", "operator@example.com")
    monkeypatch.setenv("SMTP_APP_PASSWORD", "test")
    monkeypatch.setattr("api.core.outreach.send_smtp", lambda *args: pytest.fail("Unsafe draft sent"))
    response = client.post(f"/api/leads/{health['id']}/send-email", json={
        "approve": True, "subject": health["subject"], "message": "Take this drug.",
    })
    assert response.status_code == 422


def test_web_pitch_and_software_demo(client):
    web = lead(client, "web_design")
    assert web["audit"]["missing"]
    assert web["audit"]["findings"][0] in web["message"]
    assert len(web["message"].split()) < 120
    software = lead(client, "software_sales", notes="Manual spreadsheets and scaling backlog.")
    assert "Manual workflows" in software["pain_points"]
    assert "Scaling bottlenecks" in software["pain_points"]
    assert "15-minute demo" in software["message"]
    result = client.patch(f"/api/leads/{software['id']}/status", json={"status": "qualified"})
    assert result.json()["status"] == "qualified"
    assert len(client.get("/api/leads?vertical=software_sales&status=qualified").json()["leads"]) == 1


def test_audit_viewport_latency_and_redirect_validation():
    async def resolve(host, port):
        if host == "example.com":
            return "93.184.215.14"
        raise ValueError("Blocked")

    def handle(request):
        assert request.url.host == "93.184.215.14"
        assert request.headers["Host"] == "example.com"
        if request.url.path == "/redirect":
            return httpx.Response(302, headers={"Location": "http://127.0.0.1/"})
        if request.url.scheme == "http":
            return httpx.Response(301, headers={"Location": "https://example.com"})
        viewport = '<meta content="width=device-width" name="VIEWPORT">' if request.url.path == "/" else ""
        return httpx.Response(200, headers={"Content-Type": "text/html"},
                              text=f"<head>{viewport}</head>")

    audit = asyncio.run(audit_website("example.com", transport=httpx.MockTransport(handle), resolve=resolve))
    assert audit["https"]["status"] == 200 and audit["https"]["viewport"] is True
    assert audit["https"]["latency_ms"] >= 0
    assert audit["http"]["final_url"] == "https://example.com"
    absent = asyncio.run(audit_website("example.com/no", transport=httpx.MockTransport(handle), resolve=resolve))
    assert absent["https"]["viewport"] is False
    blocked = asyncio.run(audit_website("example.com/redirect", transport=httpx.MockTransport(handle), resolve=resolve))
    assert blocked["http"]["status"] is None and blocked["https"]["error"]
    unsupported = asyncio.run(audit_website("file:///data"))
    assert not unsupported["missing"] and "unsupported" in unsupported["findings"][0]
    private = asyncio.run(audit_website("http://127.0.0.1/"))
    assert private["https"]["error"]


def test_router_mock_and_groq_fallback(monkeypatch, client):
    baseline = Draft(score=40, subject="Sample", message="Mock", pain_points=[])
    assert asyncio.run(llm.generate([], baseline)) == (baseline, "rules")
    monkeypatch.setenv("GEMINI_API_KEY", "fake")
    monkeypatch.setenv("GROQ_API_KEY", "fake")

    async def fail(*args):
        raise RuntimeError("429 RESOURCE_EXHAUSTED")

    async def succeed(*args):
        return baseline.model_copy(update={"score": 60})

    monkeypatch.setattr(llm, "gemini", fail)
    monkeypatch.setattr(llm, "groq", succeed)
    draft, provider = asyncio.run(llm.generate([], baseline))
    assert draft.score == 60 and provider == "groq"
    monkeypatch.delenv("GEMINI_API_KEY")
    assert asyncio.run(llm.generate([], baseline))[1] == "groq"


def test_batch_file(client):
    csv_data = b"vertical,name,email,notes\nsoftware_sales,Test,test@example.com,Manual data entry\n"
    response = client.post("/api/webhook/leads/batch", files={"file": ("test.csv", csv_data, "text/csv")})
    assert response.status_code == 200, response.text
    assert response.json()["leads"][0]["pain_points"] == ["Manual workflows"]
    response = client.post("/api/webhook/leads/batch", json={"leads": [
        {"name": "Test", "vertical": "software_sales", "email": "test@example.com"},
    ]})
    assert response.json()["leads"][0]["deduplicated"]
    assert client.post("/api/webhook/leads/batch", json=[{}]).status_code == 422


def test_outreach_and_auth(client, monkeypatch):
    monkeypatch.setenv("DASHBOARD_TOKEN", "dashboard")
    monkeypatch.setenv("WEBHOOK_TOKEN", "webhook")
    monkeypatch.setenv("SMTP_USER", "operator@example.com")
    monkeypatch.setenv("SMTP_APP_PASSWORD", "test")
    calls = []
    monkeypatch.setattr("api.core.outreach.send_smtp", lambda *args: calls.append(args))
    dashboard = {"Authorization": "Bearer dashboard"}
    webhook = {"Authorization": "Bearer webhook"}
    assert client.get("/api/health").status_code == 200
    assert client.get("/api/leads", headers=webhook).status_code == 401
    result = client.post("/api/webhook/lead", headers=webhook, json={
        "name": "Test", "vertical": "software_sales", "email": "test@example.com",
    })
    assert result.status_code == 200 and not calls
    path = f"/api/leads/{result.json()['id']}/send-email"
    body = {"subject": "Edited subject", "message": "Edited draft", "approve": True}
    assert client.post(path, headers=webhook, json=body).status_code == 401
    sent = client.post(path, headers=dashboard, json=body)
    assert sent.status_code == 200 and sent.json()["status"] == "contacted"
    assert client.post(path, headers=dashboard, json=body).status_code == 409
    assert calls == [("test@example.com", "Edited subject", "Edited draft")]


def test_approved_email_uses_brevo_https(client, monkeypatch):
    monkeypatch.setenv("BREVO_API_KEY", "test-brevo-key")
    monkeypatch.setenv("SENDER_EMAIL", "sender@example.com")
    monkeypatch.setenv("SENDER_NAME", "Lead Desk Test")
    monkeypatch.setenv("SMTP_USER", "operator@example.com")
    monkeypatch.setenv("SMTP_APP_PASSWORD", "test")
    monkeypatch.setattr("api.core.outreach.send_smtp", lambda *args: pytest.fail("Unexpected SMTP send"))
    requests = []

    def handle(request):
        requests.append(request)
        if len(requests) == 1:
            return httpx.Response(429, json={"message": "Rate limit"})
        return httpx.Response(201, json={"messageId": "test-message"})

    monkeypatch.setattr("api.core.outreach.httpx.AsyncClient",
                        partial(httpx.AsyncClient, transport=httpx.MockTransport(handle)))
    item = lead(client, "software_sales", email="test@example.com")
    assert client.get("/api/leads").json()["smtp_enabled"]
    path = f"/api/leads/{item['id']}/send-email"
    draft = {"subject": "Demo invitation", "message": "Hello!\nAvailable next Tuesday?"}
    assert client.post(path, json=draft).status_code == 422
    assert client.post(path, json={**draft, "approve": False}).status_code == 422
    assert not requests

    assert client.post(path, json={**draft, "approve": True}).status_code == 502
    response = client.post(path, json={**draft, "approve": True})
    assert response.status_code == 200
    assert response.json()["email_state"] == "sent"
    assert response.json()["status"] == "contacted"
    assert client.post(path, json={**draft, "approve": True}).status_code == 409
    assert len(requests) == 2
    for request in requests:
        assert request.method == "POST"
        assert str(request.url) == "https://api.brevo.com/v3/smtp/email"
        assert request.headers["api-key"] == "test-brevo-key"
        assert json.loads(request.content) == {
            "sender": {"email": "sender@example.com", "name": "Lead Desk Test"},
            "to": [{"email": "test@example.com"}],
            "subject": draft["subject"],
            "textContent": draft["message"],
        }

