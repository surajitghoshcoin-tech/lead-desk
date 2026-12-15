# Lead Desk

Lead Desk is a five-service lead intake, qualification, and outreach dashboard. It uses React, TypeScript, Tailwind CSS, FastAPI, LangGraph, and SQLAlchemy. The workflow drafts outreach for review. Sending requires an operator action.

Cloudflare Pages, Render Free, Neon Free, and Brevo Free can host a $0 pilot within their included quotas. Render advises against production use of Free instances. The backend sleeps after 15 minutes without traffic, so the first dashboard or webhook request after idle may take about a minute. Database health probes also count as database activity. Check Neon compute usage alongside the Render workspace quotas. [Render Free limits](https://render.com/docs/free) · [Cloudflare Pages limits](https://developers.cloudflare.com/pages/platform/limits/) · [Neon pricing](https://neon.com/pricing)

## Run locally

Install Python 3.12 or newer and Node.js 22.12 or newer. Use two terminals from this directory. The following commands use PowerShell.

```powershell
Copy-Item .env.example .env
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\python.exe -m uvicorn api.index:app --reload
```

```powershell
npm ci
npm run build
npm run dev
```

Open http://localhost:5173 and choose **Test simulator**. Blank AI keys enable deterministic scoring and drafting. SQLite is created locally on the first API startup. The web design sample still performs a public website audit. Tests stub external services and run without API keys or internet access after installation. On macOS/Linux, use `cp` and `.venv/bin/python`.

## Deploy on Cloudflare Pages, Render Free, and Neon

Push the repository to `origin/main` with `render.yaml` and `.python-version` at the root. Keep `.env` out of Git.

1. **Neon database.** Create a Free PostgreSQL project. Under **Connect**, select the branch, database, and role. Enable **Connection pooling** and copy the connection string. Its host should contain `-pooler` and its format should resemble `postgresql://ROLE:PASSWORD@ENDPOINT-pooler.REGION.aws.neon.tech/DATABASE?sslmode=require&channel_binding=require`. Copy the actual URL and retain the query parameters Neon supplies. Use it as Render's `DATABASE_URL`. SQLAlchemy selects psycopg 3 automatically and FastAPI creates the lead table on startup. [Neon pooling](https://neon.com/docs/connect/connection-pooling)
2. **Render backend.** In the Render Dashboard, select **New → Blueprint**, connect this repository on `main`, and use the root `render.yaml`. Confirm that the web service uses **Free** compute. Set `DATABASE_URL` and `DASHBOARD_TOKEN` at creation. Configure optional variables below in the service's **Environment** tab as needed. Check for a conflicting `PYTHON_VERSION` override on existing services. The root `.python-version` selects Python 3.12. The Blueprint runs `pip install -r requirements.txt` then `uvicorn api.index:app --host 0.0.0.0 --port $PORT` and uses `/api/health` as its health check. After deploying, record the `onrender.com` URL and verify `database.ready` is `true`. [Render Blueprints](https://render.com/docs/infrastructure-as-code) · [Python version](https://render.com/docs/python-version)
3. **Cloudflare Pages frontend.** In **Workers & Pages**, choose **Create → Pages → Connect to Git**, select the same repository, and set the production branch to `main`. Use the repository root, build command `npm install && npm run build`, and build output directory `dist`. Under Production environment variables, set `NODE_VERSION=22.16.0` and `VITE_API_URL=https://YOUR-SERVICE.onrender.com`, using the exact Render URL without an `/api` suffix. Deploy and copy the actual Pages URL. Vite copies `public/_redirects` into `dist` for direct visits to SPA paths and preserves JavaScript and CSS under `/assets/`. A `VITE_API_URL` change takes effect at the next build. [Pages build configuration](https://developers.cloudflare.com/pages/configuration/build-configuration/) · [Pages redirects](https://developers.cloudflare.com/pages/configuration/redirects/)
4. **Connect and verify.** Set `FRONTEND_URL` in Render to the exact frontend origin, especially if using a custom domain. HTTPS `*.pages.dev` origins, including project previews, are accepted automatically. Open the Pages site, enter `DASHBOARD_TOKEN` under **Dashboard access**, and add a sample through **Test simulator**. Reload to confirm the lead persists. Also open a nested path directly to verify the SPA receives the request.

| Render variable | Value |
| --- | --- |
| `DATABASE_URL` | Required. Pooled Neon connection URL. |
| `DASHBOARD_TOKEN` | Required for dashboard access. Set a strong random secret and enter it through the dashboard. |
| `WEBHOOK_TOKEN` | Optional separate ingestion token. |
| `FRONTEND_URL` | Exact HTTPS frontend origin, such as `https://dashboard.example.com`. Use the origin alone. |
| `ALLOWED_ORIGINS` | Optional comma-separated additional browser origins. Leave blank when you only need `FRONTEND_URL` and the built-in HTTPS `*.pages.dev` rule. |
| `GEMINI_API_KEY`, `GROQ_API_KEY` | Optional Free-tier provider credentials. Leave both blank for deterministic scoring and drafting. |
| `BREVO_API_KEY` | Optional Brevo API key for approval-gated HTTPS delivery. |
| `SENDER_EMAIL` | Required with the Brevo key. Use a sender configured and verified in Brevo. |
| `SENDER_NAME` | Optional sender display name. Defaults to Lead Desk. |
| `SMTP_USER`, `SMTP_APP_PASSWORD` | Gmail fallback for deployments with SMTP access. Leave blank on Render Free, which blocks ports 25, 465, and 587. |

Only `VITE_API_URL` and the build runtime setting belong in Pages. Keep database and provider credentials on Render. CORS controls browser access, while bearer tokens protect the API, including direct calls outside a browser. [Render SMTP restrictions](https://render.com/articles/can-i-send-email-over-smtp-from-render)

### Enable email delivery on Render Free

1. Create a Brevo Free account. Open **Settings → Senders, Domains & Dedicated IPs → Domains**, add the domain you use in your From address, and publish the DNS records Brevo provides. Confirm authentication in Brevo. A separately purchased domain would be an additional cost. [Brevo domain authentication](https://help.brevo.com/hc/en-us/articles/12163873383186-Authenticate-your-domain-with-Brevo-Brevo-code-DKIM-DMARC)
2. Open **Senders → Add a sender**, enter the From name and email, and complete the email verification code if Brevo prompts for one. Confirm the sender is active. Generate an API key under **SMTP & API → API Keys**. Free accounts include up to 300 daily sends. Use approved transactional email for eligible recipients under Brevo's sending rules. [Create a sender](https://help.brevo.com/hc/en-us/articles/208836149-Create-a-new-sender-From-name-and-From-email) · [Brevo API guide](https://developers.brevo.com/docs/send-a-transactional-email) · [Brevo Free limits](https://help.brevo.com/hc/en-us/articles/208580669-FAQs-What-are-the-limits-of-the-Free-plan)
3. In Render, set `BREVO_API_KEY`, `SENDER_EMAIL` to the active From address, and optionally `SENDER_NAME`. Leave Gmail SMTP variables blank on Render Free. Redeploy and check that `/api/health` reports `email.provider: "brevo"` and `email.ready: true`.
4. Open a test lead addressed to a mailbox you control. Review the draft and click **Send email → Approve & Send Email**. FastAPI submits it over HTTPS on port 443. Confirm receipt in that inbox and check Brevo's transactional logs.

When `BREVO_API_KEY` is absent, the app uses Gmail SMTP if both SMTP credentials are set. With a Brevo key present, send attempts use Brevo only and require `SENDER_EMAIL`.

## Optional AI providers and same-origin Vercel deployment

1. **Google AI Studio.** Create a Gemini API key in a project with the Free tier enabled. Leave Cloud Billing disabled. Set `GEMINI_API_KEY` and keep `GEMINI_MODEL=gemini-3.5-flash-lite` unless you have confirmed free access to an alternative model. Google free-tier policies may allow processing submitted content to improve products. Use synthetic or non-sensitive inputs. [API keys](https://aistudio.google.com/app/apikey) · [Gemini pricing and data use](https://aistudio.google.com/docs/pricing#gemini-3.5-flash-lite)
2. **Groq.** Create a Free organization, generate an API key, and set `GROQ_API_KEY`. The full model identifier is `openai/gpt-oss-120b`. Keep the organization on Free. Gemini quota errors or an absent Gemini key route to Groq. If Groq is unavailable, or Gemini fails for another reason, the graph uses the rule-based result. [Groq Console](https://console.groq.com/keys) · [Free-plan rate limits](https://console.groq.com/docs/rate-limits)
3. **Neon.** Create a Free PostgreSQL project and select **Connect**. Copy the pooled connection string into `DATABASE_URL` and retain its TLS parameters, including `sslmode=require`. The API creates its table on startup. [Neon connection guide](https://neon.com/docs/connect/connect-from-any-app) · [Neon pricing](https://neon.com/pricing)
4. **Vercel.** For a personal non-commercial demo, import the repository into a Hobby account and choose the folder containing `vercel.json` as the root. Commercial Vercel usage requires a paid plan. Keep the Vite preset and `dist` output, and leave `VITE_API_URL` empty for same-origin routing to `api/index.py`. Add `DATABASE_URL`, both optional AI keys, and a strong random `DASHBOARD_TOKEN` in the project’s environment settings. Add a separate `WEBHOOK_TOKEN` if an integration needs intake-only access. Deploy, verify `/api/health`, and enter the dashboard token through **Dashboard access**. [Vercel Fair Use Guidelines](https://vercel.com/docs/limits/fair-use-guidelines#commercial-usage) · [Vercel Python runtime](https://vercel.com/docs/functions/runtimes/python)
5. **Optional Gmail SMTP on Vercel or locally.** Enable 2-Step Verification on a Google account eligible for app passwords. Create an app password and set `SMTP_USER` and `SMTP_APP_PASSWORD`. Gmail account limits apply. The dashboard submits approval to FastAPI, which awaits the SMTP result over TLS on port 465. [Google app passwords](https://support.google.com/accounts/answer/185833) · [Vercel SMTP](https://vercel.com/kb/guide/serverless-functions-and-smtp)

Provider keys can also be set in the local `.env`. Billing is controlled in each provider account. The app accepts whichever project keys are configured and cannot verify their billing tier.

## API and data

Use `Authorization: Bearer YOUR_TOKEN`. The webhook token can create leads, and the dashboard token can use all operator endpoints. Health is public. Local development without a token assumes a loopback-only server.

| Method | Route | Purpose |
| --- | --- | --- |
| GET | `/api/health` | Live database and email provider readiness |
| POST | `/api/webhook/lead` | Submit one JSON lead |
| POST | `/api/webhook/leads/batch` | Upload B2B CSV or JSON via multipart field `file`, or post JSON / `text/csv` directly |
| GET | `/api/leads` | Get priority-ordered leads and email availability in the existing `smtp_enabled` field. Optional `vertical` and `status` filters |
| POST | `/api/leads/discover` | Find and save Indian public business listings using the dashboard token |
| PATCH | `/api/leads/{id}/status` | Set `new`, `qualified`, `contacted`, or `closed` using `{"status":"qualified"}` |
| POST | `/api/leads/{id}/send-email` | Submit `{"approve":true,"subject":"…","message":"…"}` after reviewing the draft |

`GET /api/health` runs `SELECT 1` and returns HTTP 503 if the database cannot answer. It reports email `provider` (`brevo`, `smtp`, or `null`), `configured`, and `ready`. The email check looks up the active Brevo sender or authenticates to Gmail SMTP without sending a message. Its result is cached for 60 seconds. Email outages leave the HTTP status healthy when the database is available, so lead intake can continue. Sender readiness does not establish inbox delivery or remaining quota.

### Find free leads

Open **Find free leads** and select **All India**, a listed city, or **Other city or state**. All India samples three commercial hubs per search. Each hub uses a roughly 4 km by 4 km bounding box. A state name searches a representative city, and custom cities outside the hub list use Photon to locate a center in India. Results depend on OpenStreetMap coverage and may include fewer listings than requested. Discovery prioritizes listings with public phones or email addresses and also saves named businesses without those tags. Addresses and website status reflect what is published on the map. Each Overpass endpoint has a five-second request deadline, and the Overpass query requests up to four seconds of server processing. The app tries Mail.ru first and overpass-api.de if the primary is unavailable. Qualifying and saving leads happens after the lookup. Contact deduplication uses the existing per-vertical rules. The dashboard links back to the original listing, and email still requires approval. [OpenStreetMap contributors](https://www.openstreetmap.org/copyright) · [Overpass API](https://wiki.openstreetmap.org/wiki/Overpass_API) · [Photon](https://github.com/komoot/photon)

Use the dashboard bearer token for `POST /api/leads/discover`. Configure `DASHBOARD_TOKEN` for local discovery as well. Example request body:

```json
{"vertical":"Web design","location":"All India","limit":15}
```

If the Overpass mirrors fail or return no listings with published contact details, discovery makes one Nominatim search for the selected city or one of the sampled All India hubs. Each fallback samples a keyword for the selected vertical. Discovery deduplicates listings by their OpenStreetMap ID or published contact within each vertical. The public service is for moderate, user-triggered searches, with an application-wide maximum of one request per second and restrictions on systematic querying. Lead Desk reserves a request slot in the shared database before each call. Set `NOMINATIM_SEARCH_URL` to switch to another compatible service that permits your usage. [Public Nominatim Usage Policy](https://operations.osmfoundation.org/policies/nominatim/)

Batch intake accepts 1–10 rows and up to 256 KiB. JSON accepts a list or an object with a `leads` list. CSV example:

```csv
vertical,name,company,email,website,notes
web_design,Samira Sen,Studio North,samira@example.com,https://example.com,
software_sales,Kabir Das,Cedar Logistics,kabir@example.com,,"Manual data entry and a scaling backlog"
```

Each lead needs a name, vertical, and either a phone number or email. International phones use E.164. Local 10-digit numbers default to India. The same normalized phone or email deduplicates within a service vertical and preserves the original lead. Batch rows are validated before processing. If a transient error interrupts the batch, retrying deduplicates rows already committed.

Real estate qualifies individual residential buyers and investors on `budget`, `locality`, `property_type`, and `timeline_days`. Known timelines under 90 days qualify as HOT. Outreach comes from a direct owner offering villas and apartments with transparent pricing, direct site visits, zero brokerage, and zero agent commission.

Healthcare and homecare classify patient and family requests for home nursing, attendants, doctor visits, and equipment rental or purchase. Urgent requests score 85–95 and appear first in the queue. The scheduling drafts ask for location and timing so the team can check availability and confirm a visit or delivery. Set `CARE_SUPPORT_PHONE` to the team's direct phone and WhatsApp number in E.164 format. If it is blank, drafts ask the customer how they prefer to be contacted. Care notes are discarded after qualification and stay out of Gemini and Groq. Other workflows send qualification fields or audit findings to the configured AI provider. Keep sensitive information out of free-form notes.

The website audit requests the public HTTP and HTTPS endpoints with short deadlines, validates each redirect, pins connections to resolved public addresses, and samples the HTML for a viewport tag. A missing URL means none was provided. An unavailable check reports its outcome as unknown. Latency measures elapsed time to final response headers, including redirects.

The WhatsApp button opens a prefilled conversation. **Copy email** copies subject and body. The optional **Approve & Send Email** action submits one email per lead. A confirmed Brevo rejection lets you correct the issue and approve another attempt. An uncertain outcome blocks repeat sends. Check Brevo's transactional logs or Gmail Sent before handling the message manually. The dashboard's qualified rate counts leads advanced to qualified, contacted, or closed.

## Verification

`python -m pytest -q` covers all verticals, phone and email deduplication, redirect and viewport cases, care guardrails, import, access controls, cross-origin requests, mock/fallback behavior, and approval-gated Brevo and SMTP sending with mocked providers. `npm run build` type-checks the frontend and builds static assets. Local development leaves `VITE_API_URL` empty and uses the existing Vite proxy. Live provider calls require your own credentials.

