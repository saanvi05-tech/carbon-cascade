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

## Public deployment: demo-only Streamlit Cloud

The public site runs on Streamlit Community Cloud at **https://carbon-cascade.streamlit.app/** from the `main` branch, main file `dashboard.py`.

This is intentionally **demo-only**. Streamlit Community Cloud cannot run Ollama and a second FastAPI worker in the same managed container. A hosted worker also requires a paid plan with a persistent disk, so no worker is deployed and no billing details are needed. The status strip honestly shows the worker as **Offline** and Gemini as **Not set**.

1. **Set Streamlit secrets.** Copy `deploy/streamlit-secrets.example.toml` into **App settings → Secrets**. Keep Gemini empty. Do not set `LOCAL_WORKER_URL` or `CARBON_WORKER_TOKEN` for the public demo.
2. **Verify.** Open the Streamlit URL, confirm all seven views render, sign up or sign in, and check that Search and Site tools still work. Use the Playground only in its labelled demo/offline state; no local or cloud model is called.
3. **Local inference stays local.** To run real Local Qwen prompts, use `START_HERE.bat` on a machine with Ollama installed. The public demo never calls your machine.

Important: the public app starts with its own empty, schema-only `carbon_cascade.db` and a fresh `accounts.db`. No local database, password file, `.env`, prompt data, or private measurement is committed or uploaded. Cloud container files are ephemeral, so long-term persistence needs an external database; the local site and its data remain untouched.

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
