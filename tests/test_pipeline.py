import asyncio
import json
from functools import partial
from urllib.parse import parse_qs, urlparse

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy.exc import OperationalError

from api.core import llm
from api.core.audit import audit_website
from api.core.configs import Draft, Vertical
from api.core.discovery import HUBS, DiscoveryInput, bounding_box, discover, location_center, overpass_query
from api.index import create_app


@pytest.fixture(autouse=True)
def clear_provider_environment(monkeypatch):
    for name in ("GEMINI_API_KEY", "GROQ_API_KEY", "DASHBOARD_TOKEN", "WEBHOOK_TOKEN",
                 "BREVO_API_KEY", "SENDER_EMAIL", "SENDER_NAME",
                 "SMTP_USER", "SMTP_APP_PASSWORD", "VERCEL", "RENDER", "ALLOWED_ORIGINS",
                 "FRONTEND_URL", "LANGSMITH_TRACING"):
        monkeypatch.delenv(name, raising=False)


@pytest.fixture
def client(tmp_path):
    with TestClient(create_app(f"sqlite:///{(tmp_path / 'test.sqlite3').as_posix()}")) as client:
        yield client


def test_render_cors_and_dashboard_auth(monkeypatch, tmp_path):
    origin = "https://lead-desk.pages.dev"
    monkeypatch.setenv("RENDER", "true")
    monkeypatch.setenv("ALLOWED_ORIGINS", " https://preview.example.com ")
    monkeypatch.setenv("FRONTEND_URL", "https://dashboard.example.com/")
    with TestClient(create_app(f"sqlite:///{(tmp_path / 'cors.sqlite3').as_posix()}")) as client:
        headers = {"Origin": origin, "Access-Control-Request-Method": "PATCH",
                   "Access-Control-Request-Headers": "authorization, content-type"}
        preflight = client.options("/api/leads/1/status", headers=headers)
        assert preflight.status_code == 200
        assert preflight.headers["access-control-allow-origin"] == origin
        for extra in ("https://preview-123.lead-desk.pages.dev", "https://dashboard.example.com",
                      "https://preview.example.com"):
            allowed = client.options("/api/leads/1/status", headers={**headers, "Origin": extra})
            assert allowed.headers["access-control-allow-origin"] == extra
        for extra in ("https://other.example", "https://lead-desk.pages.dev.other.example"):
            rejected = client.options("/api/leads/1/status", headers={**headers, "Origin": extra})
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


@pytest.mark.parametrize("active", [True, False])
def test_health_checks_brevo_sender_without_sending(client, monkeypatch, active):
    monkeypatch.setenv("BREVO_API_KEY", "health-test")
    monkeypatch.setenv("SENDER_EMAIL", "sender@example.com")
    requests = []

    def handle(request):
        requests.append(request)
        assert request.method == "GET"
        assert str(request.url) == "https://api.brevo.com/v3/senders"
        assert request.headers["api-key"] == "health-test"
        return httpx.Response(200, json={"senders": [
            {"email": "other@example.com", "active": True},
            {"email": "SENDER@example.com", "active": active},
        ]})

    monkeypatch.setattr("api.core.outreach.httpx.AsyncClient",
                        partial(httpx.AsyncClient, transport=httpx.MockTransport(handle)))
    for _ in range(2):
        response = client.get("/api/health")
        assert response.status_code == 200
        assert response.json() == {
            "status": "ok", "database": {"ready": True},
            "email": {"provider": "brevo", "configured": True, "ready": active},
        }
    assert len(requests) == 1


def test_health_reports_database_failure_and_smtp_fallback(client, monkeypatch):
    monkeypatch.setenv("SMTP_USER", "sender@example.com")
    monkeypatch.setenv("SMTP_APP_PASSWORD", "health-test")
    monkeypatch.setattr("api.core.outreach.probe_smtp", lambda: True)

    def disconnected(*args):
        assert str(args[1]) == "SELECT 1"
        raise OperationalError("SELECT 1", {}, RuntimeError("test disconnect"))

    monkeypatch.setattr(client.app.state.sessions.class_, "scalar", disconnected)
    response = client.get("/api/health")
    assert response.status_code == 503
    assert response.json() == {
        "status": "unavailable", "database": {"ready": False},
        "email": {"provider": "smtp", "configured": True, "ready": True},
    }


def lead(client, vertical, phone="9876543210", **details):
    result = client.post("/api/webhook/lead", json={
        "vertical": vertical, "name": "Sample Lead", "phone": phone, **details,
    })
    assert result.status_code == 200, result.text
    return result.json()


def test_discovery_saves_indian_businesses_and_deduplicates(client, monkeypatch):
    requests = []
    monkeypatch.setattr("api.core.discovery.random.sample", lambda hubs, size: ["Delhi", "Pune", "Kolkata"])

    def handle(request):
        requests.append(request)
        assert request.method == "GET"
        expected_url = ("https://overpass-api.de/api/interpreter" if len(requests) == 2
                        else "https://maps.mail.ru/osm/tools/overpass/api/interpreter")
        assert str(request.url.copy_with(query=None)) == expected_url
        assert request.headers["User-Agent"] == "LeadDesk/1.0 (+https://lead-desk-alpha.vercel.app)"
        assert request.headers["Accept"] == "*/*"
        assert request.extensions["timeout"]["read"] == 5
        query = request.url.params["data"]
        assert all(f"nwr({bounding_box(HUBS[city])})" in query for city in ("Delhi", "Pune", "Kolkata"))
        assert "[timeout:4]" in query and "area" not in query and "around" not in query
        assert 'nwr.matches[~"^(email|contact:email|phone|contact:phone)$"~"."]' in query
        assert "consultancy" in query and ".matches out center" in query
        if len(requests) == 1:
            return httpx.Response(406)
        return httpx.Response(200, json={"elements": [
            {"type": "node", "id": 1, "tags": {"name": "Bazaar", "contact:phone": "+91 98765 43210"}},
            {"type": "node", "id": 2, "tags": {"name": "Workshop", "addr:city": "Pune",
                                              "phone": "not a phone", "email": "workshop@example.com"}},
            {"type": "way", "id": 3, "tags": {"name": "Workshop", "email": "WORKSHOP@example.com"}},
            {"type": "node", "id": 4, "tags": {"name": "Already Online", "email": "web@example.com",
                                              "website": "https://example.com"}},
            {"type": "node", "id": 5, "lat": 22.553, "lon": 88.353,
             "tags": {"name": "Local Traders", "addr:street": "Park Street", "addr:housenumber": "42"}},
        ]})

    monkeypatch.setattr("api.core.discovery.httpx.AsyncClient",
                        partial(httpx.AsyncClient, transport=httpx.MockTransport(handle)))
    lead(client, "web_design")
    monkeypatch.setenv("DASHBOARD_TOKEN", "operator")
    monkeypatch.setenv("WEBHOOK_TOKEN", "ingest-only")
    criteria = {"vertical": "Web design", "location": "All India", "limit": 25}
    endpoint = "/api/leads/discover"
    operator = {"Authorization": "Bearer operator"}
    assert client.post(endpoint, json=criteria).status_code == 401
    assert client.post(endpoint, json=criteria, headers={"Authorization": "Bearer ingest-only"}).status_code == 401
    assert client.post(endpoint, json={**criteria, "limit": 26}, headers=operator).status_code == 422
    assert not requests
    assert client.post(endpoint, json=criteria, headers=operator).json() == {"added": 3, "duplicates": 2}
    items = client.get("/api/leads", headers=operator).json()["leads"]
    workshop = next(item for item in items if item["name"] == "Workshop")
    assert workshop["source_url"] == "https://www.openstreetmap.org/node/2"
    assert workshop["city"] == "Pune"
    assert workshop["phone"] is None and "OpenStreetMap" in workshop["message"]
    assert workshop["email_state"] == "unsent"
    online = next(item for item in items if item["name"] == "Already Online")
    assert online["website_listed"] is True and online["website"] == "https://example.com"
    assert "A website is listed" in online["audit"]["findings"][0]
    assert items[-1]["name"] == "Local Traders"
    assert items[-1]["address"] == "42 Park Street, Kolkata"
    assert items[-1]["phone"] is items[-1]["email"] is None
    assert items[-1]["website_listed"] is False
    assert client.post(endpoint, json=criteria, headers=operator).json() == {"added": 0, "duplicates": 5}


@pytest.mark.parametrize("empty", [False, True])
def test_discovery_falls_back_to_published_nominatim_contacts(client, monkeypatch, empty):
    monkeypatch.setenv("DASHBOARD_TOKEN", "operator")
    monkeypatch.delenv("NOMINATIM_SEARCH_URL", raising=False)
    monkeypatch.setattr("api.core.discovery.random.choice", lambda choices: choices[0])
    calls = []

    def handle(request):
        calls.append(request.url.host)
        assert request.method == "GET"
        if request.url.host != "nominatim.openstreetmap.org":
            if empty:
                return httpx.Response(200, json={"elements": []})
            return httpx.Response(406 if len(calls) == 1 else 504)
        assert request.url.params["q"] == "clinic in Kolkata, India"
        assert request.url.params["format"] == "jsonv2"
        assert request.url.params["extratags"] == request.url.params["addressdetails"] == "1"
        clinic = {"osm_type": "node", "category": "amenity", "type": "clinic",
                  "address": {"country_code": "in", "city": "Kolkata"}}
        return httpx.Response(200, json=[
            {**clinic, "osm_id": 10, "name": "Published Clinic",
             "extratags": {"contact:email": "clinic@example.com", "website": "https://example.com"}},
            {**clinic, "osm_id": 11, "name": "Unlisted Clinic", "extratags": {},
             "display_name": "Unlisted Clinic, Lake Road, Kolkata, West Bengal, India"},
        ])

    monkeypatch.setattr("api.core.discovery.httpx.AsyncClient",
                        partial(httpx.AsyncClient, transport=httpx.MockTransport(handle)))
    headers = {"Authorization": "Bearer operator"}
    criteria = {"vertical": "Healthcare", "location": "Kolkata", "limit": 5}
    response = client.post("/api/leads/discover", json=criteria, headers=headers)
    assert response.json() == {"added": 2, "duplicates": 0}
    assert calls == ["maps.mail.ru", "overpass-api.de", "nominatim.openstreetmap.org"]
    items = client.get("/api/leads", headers=headers).json()["leads"]
    assert len(items) == 2 and items[0]["email"] == "clinic@example.com"
    assert items[0]["source_url"] == "https://www.openstreetmap.org/node/10"
    assert "you or a family member" in items[0]["message"]
    assert "partnership" not in items[0]["message"]
    assert not items[0]["urgent"]
    assert items[1]["phone"] is items[1]["email"] is None
    assert "Lake Road" in items[1]["address"]
    assert client.post("/api/leads/discover", json=criteria, headers=headers).status_code == 503
    assert calls.count("nominatim.openstreetmap.org") == 1


def test_discovery_custom_location_and_direct_owner_outreach(client):
    city, center = asyncio.run(location_center("West Bengal"))
    assert city == "Kolkata"
    query = overpass_query([center], Vertical.REAL_ESTATE, 5)
    assert f"nwr({bounding_box(center)})" in query and "estate_agent" in query and "out center 10;" in query
    assert client.post("/api/webhook/lead", json={"name": "No contact", "vertical": "real_estate"}).status_code == 422
    item = lead(client, "real_estate")
    assert "direct owner" in item["message"] and "zero brokerage" in item["message"]


@pytest.mark.parametrize(("vertical", "term"), [
    ("Real estate", "developers"),
    ("Healthcare", "diagnostic"),
    ("Homecare", "physiotherap"),
    ("Web design", "traders"),
    ("Software sales", "enterprise"),
])
def test_discovery_keeps_address_only_when_fallback_is_unavailable(client, monkeypatch, vertical, term):
    monkeypatch.delenv("NOMINATIM_SEARCH_URL", raising=False)

    def handle(request):
        if request.url.host == "nominatim.openstreetmap.org":
            return httpx.Response(503)
        assert term in request.url.params["data"]
        return httpx.Response(200, json={"elements": [{
            "type": "way", "id": 12, "tags": {"name": "Local Business", "addr:full": "8 Lake Road, Kolkata"},
        }]})

    monkeypatch.setattr("api.core.discovery.httpx.AsyncClient",
                        partial(httpx.AsyncClient, transport=httpx.MockTransport(handle)))
    payload = DiscoveryInput(vertical=vertical, location="Kolkata", limit=5)
    (business, source), = asyncio.run(discover(payload, client.app.state.sessions))
    assert business.address == "8 Lake Road, Kolkata" and business.city == "Kolkata"
    assert business.phone is business.email is None
    assert source == "https://www.openstreetmap.org/way/12"


def test_discovery_geocodes_custom_indian_city(monkeypatch):
    def handle(request):
        assert request.method == "GET"
        assert request.url.host == "photon.komoot.io"
        assert request.url.params["countrycode"] == "IN"
        assert request.url.params["q"] == "Nagpur"
        return httpx.Response(200, json={"features": [{
            "properties": {"name": "Nagpur", "countrycode": "IN"},
            "geometry": {"type": "Point", "coordinates": [79.09, 21.15]},
        }]})

    monkeypatch.setattr("api.core.discovery.httpx.AsyncClient",
                        partial(httpx.AsyncClient, transport=httpx.MockTransport(handle)))
    city, center = asyncio.run(location_center("Nagpur"))
    assert city == "Nagpur"
    south, west, north, east = map(float, bounding_box(center).split(","))
    assert south < 21.15 < north and west < 79.09 < east
    assert 3.9 < (north - south) * 111.2 < 4.1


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
    health = lead(client, "healthcare", service="Doctor consultation at home", city="Pune",
                  notes="Interpret my labs, diagnose me and tell me which drug to take.",
                  email="care@example.com")
    assert health["score"] == 75 and health["provider"] == "rules"
    assert "Doctor consultation at home" in health["pain_points"]
    assert "scheduling" in health["message"] and "drug" not in health["message"]
    assert "home visit window" in health["message"] and "delivery window" not in health["message"]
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


def test_urgent_equipment_is_prioritized_and_outreach_confirms_timing_with_customer(client, monkeypatch):
    monkeypatch.setenv("CARE_SUPPORT_PHONE", "+919876543299")
    request = lead(client, "healthcare", service="Rent a hospital bed and oxygen concentrator",
                   notes="Need it today for my father", city="Kolkata")
    assert request["urgent"] and request["score"] == 95
    assert {"Hospital beds", "Oxygen concentrators"} <= set(request["pain_points"])
    assert "check availability" in request["message"] and "delivery window" in request["message"]
    assert "home visit" not in request["message"]
    assert "rent or buy" in request["message"] and "call or WhatsApp" in request["message"]
    assert "+919876543299" in request["message"]
    routine = lead(client, "healthcare", "9876543211", service="Wheelchair purchase",
                   notes="Not needed immediately", city="Kolkata")
    assert not routine["urgent"] and "Wheelchairs" in routine["pain_points"]
    assert client.get("/api/leads").json()["leads"][0]["id"] == request["id"]


def test_real_estate_uses_buyer_prompt_and_rejects_referral_drafts(client, monkeypatch):
    async def partner_draft(messages, baseline):
        prompt = messages[0][1]
        assert "individual buyer or investor" in prompt and "end-customer" in prompt
        return baseline.model_copy(update={"message": baseline.message + " Please send referrals."}), "gemini"

    monkeypatch.setattr("api.core.graph.generate", partner_draft)
    buyer = lead(client, "real_estate", property_type="villa", timeline_days=30)
    assert buyer["provider"] == "rules"
    for phrase in ("villas and apartments", "transparent pricing", "zero brokerage",
                   "zero agent commission", "direct site visit"):
        assert phrase in buyer["message"]
    assert "referrals" not in buyer["message"]


def test_service_sales_rejects_partner_outreach(client, monkeypatch):
    async def reseller_draft(messages, baseline):
        assert "end-customer purchasing for their own use" in messages[0][1]
        return baseline.model_copy(update={"message": baseline.message + " We can help your clients."}), "gemini"

    monkeypatch.setattr("api.core.graph.generate", reseller_draft)
    for vertical in ("web_design", "software_sales"):
        item = lead(client, vertical)
        assert item["provider"] == "rules" and "your clients" not in item["message"]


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
    monkeypatch.setattr("api.core.outreach.probe_smtp", lambda: True)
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

