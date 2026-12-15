# Lead Desk

Lead Desk is a five-service lead intake, qualification, and outreach dashboard. It uses React, TypeScript, Tailwind CSS, FastAPI, LangGraph, and SQLAlchemy. The workflow drafts outreach for review. Sending requires an operator action.

Cloudflare Pages, Render Free, and Neon Free can host a $0 deployment within their included quotas. Render directs production applications to paid compute. Its Free service sleeps after 15 minutes without traffic, so the first dashboard or webhook request after idle may take about a minute. Treat this as a business pilot with cold starts and quota limits. [Render Free limits](https://render.com/docs/free) · [Cloudflare Pages limits](https://developers.cloudflare.com/pages/platform/limits/) · [Neon pricing](https://neon.com/pricing)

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

Push this project to a Git repository with `render.yaml` in its root. Keep `.env` out of Git.

1. **Neon database.** Create a Free PostgreSQL project. Under **Connect**, select the pooled connection and copy the URL, including its TLS query parameters. Save it for Render as `DATABASE_URL`. FastAPI creates the lead table at startup. [Neon connection guide](https://neon.com/docs/connect/connect-from-any-app)
2. **Render backend.** In the Render Dashboard, select **New → Blueprint**, connect the repository, and confirm the service uses **Free** compute. The Blueprint sets the Python build command to `pip install -r requirements.txt`, the start command to `uvicorn api.index:app --host 0.0.0.0 --port $PORT`, and the health check to `/api/health`. Set the variables below, deploy, and verify `https://YOUR-SERVICE.onrender.com/api/health` returns `{"status":"ok"}`. [Render Blueprints](https://render.com/docs/infrastructure-as-code)
3. **Cloudflare Pages frontend.** In **Workers & Pages**, create a **Pages** project using **Connect to Git** and choose the same repository. Use the repository root, set the build command to `npm install && npm run build` and the build output directory to `dist`. Set the Production variable `VITE_API_URL` to `https://YOUR-SERVICE.onrender.com`, without an `/api` suffix. Set `NODE_VERSION` to `22.16.0` for a reproducible Node 22 build. Deploy and record the exact Pages URL. The build includes the SPA rewrite and preserves requests for Vite's JavaScript and CSS under `/assets/`. [Pages build configuration](https://developers.cloudflare.com/pages/configuration/build-configuration/) · [Pages redirects](https://developers.cloudflare.com/pages/configuration/redirects/)
4. **Connect and verify.** Set Render's `ALLOWED_ORIGINS` to the actual Pages origin, such as `https://lead-desk.pages.dev`, and redeploy the backend. Use comma-separated origins if you also use a custom domain or a preview URL. Open the Pages site, enter your `DASHBOARD_TOKEN` under **Dashboard access**, and add a sample through **Test simulator**. Reload the page to confirm the lead persists. Changing `VITE_API_URL` requires a new Pages build.

| Render variable | Value |
| --- | --- |
| `DATABASE_URL` | Required. Pooled Neon connection URL. |
| `DASHBOARD_TOKEN` | Required for dashboard access. Set a strong random secret and enter it through the dashboard. |
| `WEBHOOK_TOKEN` | Optional separate ingestion token. |
| `ALLOWED_ORIGINS` | Exact Pages origin or comma-separated list, with no paths or trailing slashes. Set it to the expected Pages URL initially and update it if Cloudflare assigns a different one. When unset, the API accepts any origin. |
| `GEMINI_API_KEY`, `GROQ_API_KEY` | Optional Free-tier provider credentials. Leave both blank for deterministic scoring and drafting. |
| `BREVO_API_KEY` | Optional Brevo API key for approval-gated HTTPS delivery. |
| `SENDER_EMAIL` | Required with the Brevo key. Use a sender configured and verified in Brevo. |
| `SENDER_NAME` | Optional sender display name. Defaults to Lead Desk. |
| `SMTP_USER`, `SMTP_APP_PASSWORD` | Gmail fallback for deployments with SMTP access. Leave blank on Render Free, which blocks ports 25, 465, and 587. |

Only `VITE_API_URL` and the build runtime setting belong in Pages. Keep database and provider credentials on Render. CORS controls browser access, while bearer tokens protect the API, including direct calls outside a browser. [Render SMTP restrictions](https://render.com/articles/can-i-send-email-over-smtp-from-render)

### Enable email delivery on Render Free

1. Create a Brevo Free account, configure your sender and sending domain as required by Brevo, and generate an API key. Free accounts include up to 300 sends per day. Use Brevo for outreach that complies with its sending and consent requirements. [Brevo sender setup and API guide](https://developers.brevo.com/docs/send-a-transactional-email) · [Brevo Free limits](https://help.brevo.com/hc/en-us/articles/208580669-FAQs-What-are-the-limits-of-the-Free-plan)
2. On Render, set `BREVO_API_KEY`, `SENDER_EMAIL`, and optionally `SENDER_NAME`, then redeploy. Local development can use the same variables in `.env`.
3. Open a lead with an email address, review the draft, and click **Send email → Approve & Send Email**. FastAPI submits the draft to Brevo over HTTPS on port 443. Check Brevo's transactional logs for delivery status.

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
| GET | `/api/health` | API readiness after database startup |
| POST | `/api/webhook/lead` | Submit one JSON lead |
| POST | `/api/webhook/leads/batch` | Upload B2B CSV or JSON via multipart field `file`, or post JSON / `text/csv` directly |
| GET | `/api/leads` | Get priority-ordered leads and email availability in the existing `smtp_enabled` field. Optional `vertical` and `status` filters |
| PATCH | `/api/leads/{id}/status` | Set `new`, `qualified`, `contacted`, or `closed` using `{"status":"qualified"}` |
| POST | `/api/leads/{id}/send-email` | Submit `{"approve":true,"subject":"…","message":"…"}` after reviewing the draft |

Batch intake accepts 1–10 rows and up to 256 KiB. JSON accepts a list or an object with a `leads` list. CSV example:

```csv
vertical,name,company,email,website,notes
web_design,Samira Sen,Studio North,samira@example.com,https://example.com,
software_sales,Kabir Das,Cedar Logistics,kabir@example.com,,"Manual data entry and a scaling backlog"
```

Each lead needs a name, vertical, and either a phone number or email. International phones use E.164. Local 10-digit numbers default to India. The same normalized phone or email deduplicates within a service vertical and preserves the original lead. Batch rows are validated before processing. If a transient error interrupts the batch, retrying deduplicates rows already committed.

Real estate uses `budget`, `locality`, `property_type`, and `timeline_days`. Known timelines under 90 days qualify as HOT. Healthcare uses `service` and `city` for scheduling. Homecare uses `service`, `city`, and `urgency` (`routine`, `soon`, or `urgent`). Homecare scores of at least 85 sort ahead of all other leads. The care workflows use fixed scheduling text, discard free-form notes after qualification, and keep care input out of Gemini and Groq. For the other workflows, the AI receives qualification fields or audit findings. Keep sensitive information out of free-form notes.

The website audit requests the public HTTP and HTTPS endpoints with short deadlines, validates each redirect, pins connections to resolved public addresses, and samples the HTML for a viewport tag. A missing URL means none was provided. An unavailable check reports its outcome as unknown. Latency measures elapsed time to final response headers, including redirects.

The WhatsApp button opens a prefilled conversation. **Copy email** copies subject and body. The optional **Approve & Send Email** action submits one email per lead. A confirmed Brevo rejection lets you correct the issue and approve another attempt. An uncertain outcome blocks repeat sends. Check Brevo's transactional logs or Gmail Sent before handling the message manually. The dashboard's qualified rate counts leads advanced to qualified, contacted, or closed.

## Verification

`python -m pytest -q` covers all verticals, phone and email deduplication, redirect and viewport cases, care guardrails, import, access controls, cross-origin requests, mock/fallback behavior, and approval-gated Brevo and SMTP sending with mocked providers. `npm run build` type-checks the frontend and builds static assets. Local development leaves `VITE_API_URL` empty and uses the existing Vite proxy. Live provider calls require your own credentials.

