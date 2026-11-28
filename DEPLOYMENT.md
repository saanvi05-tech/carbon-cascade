# Launch checklist

This file records what is ready locally and what still needs a domain, hosting account, or credentials.

## Ready locally

| Item | Status |
| --- | --- |
| Seven views and query-param routing | Verified |
| Mobile layout at 390 px | Verified, no horizontal overflow |
| Internal links and anchors | Verified; broken README link replaced with Issues |
| Contact form | Verified end to end; submissions encrypted at rest |
| Image compression | No image assets exist in the app |
| HTTPS cookie handling | App sets `Secure` when `X-Forwarded-Proto: https` is present |
| SEO description | Added to the document head |
| Local backups | Enabled automatically; secrets excluded |
| Google Analytics 4 | Code hook added; disabled until a valid ID is configured |

## Public deployment: Streamlit Cloud + worker

Streamlit Community Cloud hosts the dashboard only. It cannot keep an Ollama server and a second FastAPI process alive in the same managed container, so this repo deploys as two services from one branch:

1. **Worker on Render.** Create a new **Web Service** from `saanvi05-tech/carbon-cascade`, branch `carbon-cascade-hybrid`. Render reads `render.yaml`, builds `Dockerfile.worker`, downloads `qwen2.5:1.5b`, and serves the health check at `/health`. Set `CARBON_WORKER_TOKEN` in Render secrets. Generate it with `python -c "import secrets; print(secrets.token_urlsafe(48))"`; keep the printed value out of chat and Git.
2. **Dashboard on Streamlit Community Cloud.** Sign in with GitHub, choose **New app**, then:
   - Repository: `saanvi05-tech/carbon-cascade`
   - Branch: `carbon-cascade-hybrid`
   - Main file: `dashboard.py`
3. **Set Streamlit secrets.** Copy `deploy/streamlit-secrets.example.toml` into **App settings → Secrets**. Use the Render service URL for `LOCAL_WORKER_URL`, the same worker token, a strong `CARBON_CASCADE_SECRET`, and a PBKDF2 hash in `CARBON_CASCADE_PASSWORD_HASH`. Leave Gemini empty unless a real key and daily cap are configured there.
4. **Verify.** Open the Streamlit URL, check the status strip for **Online**, sign up or sign in, run one Local Qwen prompt, and open the run receipt.

Important: the public app starts with its own empty `carbon_cascade.db` and `accounts.db`. No local database, password file, `.env`, or private prompt data is committed or uploaded. Cloud container files are ephemeral, so long-term persistence needs an external database; the local site and its data remain untouched.

## Still needs your domain or accounts

1. **HTTPS padlock.** Point the domain at the server, open ports 80/443, and run the Caddy config in `deploy/Caddyfile`. Caddy provisions and renews the certificate automatically. Until this is done, `http://localhost:8501/` has no public padlock.
2. **Google indexing.** Replace `example.com` in `deploy/robots.txt` and `deploy/sitemap.xml`, serve them at the domain root (the Caddy config does this), verify the domain in Google Search Console, then submit `https://your-domain/sitemap.xml`. I cannot submit it without Search Console access.
3. **Google Analytics.** Set `CARBON_CASCADE_GA4_ID=G-XXXXXXXXXX` in `.env`. The script loads only after the visitor accepts cookies. I need your measurement ID to verify the exact property.
4. **Domain email.** Requires an email provider and DNS MX/TXT/SPF/DKIM/DMARC records. No provider is configured here.
5. **WhatsApp button and link preview.** No WhatsApp button, phone number, or `wa.me` link exists in the app. Send the number and the exact button placement, and I can add an accessible `wa.me` link plus Open Graph tags.
6. **Payment page.** No checkout, cart, Stripe, or PayPal code exists. Send the provider and product details before adding one.
7. **Safari testing.** This environment has Chromium only. Safari needs a macOS device or a BrowserStack-style account.

## Backups

Backups are written to `backups/` beside the app by default, once every 24 hours, with the last 7 copies per data file. Override with:

```dotenv
CARBON_CASCADE_BACKUP_DIR=
CARBON_CASCADE_BACKUP_INTERVAL_HOURS=24
CARBON_CASCADE_BACKUP_KEEP=7
```

Only `carbon_cascade.db`, `accounts.db`, `contact_messages.jsonl`, and `utm_log.jsonl` are copied. `.env`, `.admin-password.txt`, and keys are never backed up by this tool. To restore, stop the app, copy the chosen `.bak` file over the original filename, then restart.

## Deployment note

Streamlit cannot set arbitrary response headers itself. The reverse proxy must supply HSTS, `X-Content-Type-Options`, `Referrer-Policy`, and a CSP. Start with the report-only CSP in `deploy/Caddyfile`, check the browser console, then enforce it once no legitimate resources are blocked.
