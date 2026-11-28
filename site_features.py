"""
site_features.py - extra website features for the Carbon Cascade dashboard.

Drop this file next to dashboard.py and run `python apply_features.py dashboard.py`
once. It keeps your existing layout and colours; everything here reuses your CSS
tokens (--canvas, --surface, --ink, --line, ...) so new elements look native.

Features: site search, dark mode, contact, loading animations, sticky header
support, cookie banner, hover states, progress bars, password gate (with the
built-in show/hide eye), mobile menu support, copy buttons, FAQ, back to top,
confirm modals, updated dates, print stylesheet, skip link, UTM tracking,
error states, success states.

Nothing here touches the routing database. The only files it can write are
`contact_messages.jsonl` and `utm_log.jsonl`, both next to the app.
"""

from __future__ import annotations

import hashlib
import hmac
import html
import json
import logging
import re
import time
from datetime import datetime
from pathlib import Path
from urllib.parse import parse_qsl, urlencode, urlparse, urlunparse

import plotly.graph_objects as go
import streamlit as st
import streamlit.components.v1 as components
from dotenv import load_dotenv

import accounts
import backups
import config
import data_protection

APP_DIR = Path(__file__).resolve().parent
load_dotenv(APP_DIR / ".env")
CONTACT_FILE = APP_DIR / "contact_messages.jsonl"
UTM_FILE = APP_DIR / "utm_log.jsonl"
CONSENT_COOKIE, AUTH_COOKIE, THEME_COOKIE = "cc_consent", "cc_auth", "cc_theme"
UTM_KEYS = ("utm_source", "utm_medium", "utm_campaign", "utm_term", "utm_content")
SEO_DESCRIPTION = (
    "Carbon Cascade is a local-first, carbon-aware AI routing dashboard with "
    "read-only analytics for latency, energy use, model quality and routing decisions."
)


def _ga4_id() -> str:
    raw = config.get_setting("CARBON_CASCADE_GA4_ID").upper()
    return raw if re.fullmatch(r"G-[A-Z0-9]{8,14}", raw) else ""


GA4_ID = _ga4_id()

# --------------------------------------------------------------------------- #
# Small helpers
# --------------------------------------------------------------------------- #


def _qp(name: str, default: str = "") -> str:
    try:
        value = st.query_params.get(name, default)
    except Exception:
        return default
    if isinstance(value, (list, tuple)):
        value = value[0] if value else default
    return str(value)


def _js_literal(value) -> str:
    """JSON literal that cannot close the surrounding <script> element."""
    return json.dumps(value).replace("</", "<\\/")


def _cookie(name: str):
    try:
        return st.context.cookies.get(name)
    except Exception:
        return None


def _append_jsonl(path: Path, row: dict) -> bool:
    """User submissions are encrypted at rest; never fall back to plaintext."""
    return data_protection.append_protected(path, row)


def _dialog(title: str):
    """st.dialog where available; plain inline rendering on very old Streamlit."""
    deco = getattr(st, "dialog", None)
    if deco is None:
        return lambda fn: fn
    return deco(title)


def _drawer(title: str):
    """Right-side st.dialog where available; plain inline on very old Streamlit."""
    deco = getattr(st, "dialog", None)
    if deco is None:
        return lambda fn: fn
    try:
        return deco(title, width=410, position="right")
    except TypeError:
        return deco(title)


# --------------------------------------------------------------------------- #
# Cookies, consent, theme (features 2, 6)
# --------------------------------------------------------------------------- #


def _is_https() -> bool:
    """Best-effort HTTPS detection for cookie flags behind a proxy."""
    try:
        headers = st.context.headers
        proto = str(headers.get("X-Forwarded-Proto", "")).lower()
        origin = str(headers.get("Origin", "")).lower()
        return proto == "https" or origin.startswith("https://")
    except Exception:
        return False


def queue_cookie(name: str, value: str, days: float) -> None:
    """Python cannot set cookies; queue them and let a tiny script do it on the next run."""
    st.session_state.setdefault("_cookie_queue", []).append((name, value, days))


def flush_cookies() -> None:
    queue = st.session_state.pop("_cookie_queue", [])
    if not queue:
        return
    secure = "; Secure" if _is_https() else ""
    lines = "".join(
        "d.cookie="
        + _js_literal(f"{n}={v}; path=/; max-age={int(days * 86400)}; SameSite=Strict{secure}")
        + ";"
        for n, v, days in queue
    )
    components.html("<script>try{const d=window.parent.document;" + lines + "}catch(e){}</script>", height=0)


def consent_state():
    value = st.session_state.get("consent") or _cookie(CONSENT_COOKIE)
    return value if value in ("accepted", "declined") else None


def _set_consent(value: str) -> None:
    st.session_state["consent"] = value
    queue_cookie(CONSENT_COOKIE, value, 180)
    st.rerun()


def cookie_banner() -> None:
    if consent_state() is not None:
        return
    with st.container(key="cookie_banner"):
        st.markdown(
            "**Cookies.** One first-party cookie remembers your theme and this choice. "
            "If you accept, campaign tags (UTM) in links are logged locally. "
            + ("Google Analytics is loaded only after you accept."
               if GA4_ID else "No third-party trackers are loaded.")
        )
        c1, c2 = st.columns(2)
        if c1.button("Accept", key="ck_accept", type="primary"):
            _set_consent("accepted")
        if c2.button("Decline", key="ck_decline"):
            _set_consent("declined")


def get_theme() -> str:
    param = _qp("theme")
    if param in ("dark", "light"):
        return param
    if consent_state() == "accepted" and _cookie(THEME_COOKIE) in ("dark", "light"):
        return _cookie(THEME_COOKIE)
    return "light"


def theme_button(*, key: str = "theme_btn", reopen_tools: bool = False) -> None:
    dark = get_theme() == "dark"
    if st.button(
        "Light mode" if dark else "Dark mode",
        icon=":material/light_mode:" if dark else ":material/dark_mode:",
        key=key, help="Switch colour theme", width="content",
    ):
        new = "light" if dark else "dark"
        st.query_params["theme"] = new
        if consent_state() == "accepted":
            queue_cookie(THEME_COOKIE, new, 180)
        if reopen_tools:
            st.session_state["_reopen_site_tools"] = True
        st.rerun()


# --------------------------------------------------------------------------- #
# UTM tracking (feature 18)
# --------------------------------------------------------------------------- #

_UTM_CLEAN = re.compile(r"[^A-Za-z0-9._~\- ]")


def capture_utm() -> None:
    found = {k: _UTM_CLEAN.sub("", _qp(k))[:100] for k in UTM_KEYS if _qp(k)}
    if found:
        st.session_state["utm"] = found
    utm = st.session_state.get("utm")
    if utm and consent_state() == "accepted" and not st.session_state.get("utm_logged"):
        view = _UTM_CLEAN.sub("", _qp("view"))[:100] or "command-center"
        _append_jsonl(UTM_FILE, {
            "ts": datetime.now().isoformat(timespec="seconds"),
            "view": view, **utm,
        })
        st.session_state["utm_logged"] = True


def carry_params(base: dict) -> dict:
    """Parameters every internal link must keep, because links reload the page."""
    out = dict(base)
    if _qp("theme") in ("dark", "light"):
        out["theme"] = _qp("theme")
    out.update(st.session_state.get("utm", {}))
    return out


def utm_url(url: str, content: str = "link", attr: bool = False) -> str:
    parts = urlparse(url)
    query = dict(parse_qsl(parts.query))
    query.setdefault("utm_source", "carbon_cascade")
    query.setdefault("utm_medium", "dashboard")
    query.setdefault("utm_campaign", _qp("view") or "command-center")
    query["utm_content"] = content
    out = urlunparse(parts._replace(query=urlencode(query)))
    return html.escape(out) if attr else out


# --------------------------------------------------------------------------- #
# Start-up, skip link, anchors (features 4, 17, 15)
# --------------------------------------------------------------------------- #


def init() -> None:
    data_protection.migrate_plaintext(CONTACT_FILE)
    data_protection.migrate_plaintext(UTM_FILE)
    data_protection.harden_app_files()
    backups.maybe_backup()
    seo_head()
    analytics_head()
    flush_cookies()
    capture_utm()


def analytics_head() -> None:
    """Load GA4 only after consent and only when a valid ID is configured."""
    if not GA4_ID or consent_state() != "accepted":
        return
    gid = _js_literal(GA4_ID)
    components.html(
        f"<script async src=\"https://www.googletagmanager.com/gtag/js?id={GA4_ID}\"></script>"
        f"<script>window.dataLayer=window.dataLayer||[];function gtag(){{dataLayer.push(arguments)}}"
        f"gtag('js',new Date());gtag('config',{gid},{{anonymize_ip:true}});</script>",
        height=0,
    )


def seo_head() -> None:
    """Add a search-result description without changing the approved UI."""
    content = _js_literal(SEO_DESCRIPTION)
    components.html(
        "<script>try{const d=window.parent.document;let m=d.querySelector('meta[name=\"description\"]');"
        "if(!m){m=d.createElement('meta');m.name='description';d.head.appendChild(m);}"
        f"m.content={content};}}catch(e){{}}</script>",
        height=0,
    )


def updated_date() -> datetime:
    files = [APP_DIR / "dashboard.py", Path(__file__)]
    stamps = [f.stat().st_mtime for f in files if f.exists()]
    return datetime.fromtimestamp(max(stamps)) if stamps else datetime.now()


def updated_html() -> str:
    d = updated_date()
    return f'<time datetime="{d:%Y-%m-%d}">{d:%d %b %Y}</time>'


def mark_loaded() -> None:
    token = st.session_state.get("refresh_token", 0)
    if st.session_state.get("_seen_token") != token or "refreshed_at" not in st.session_state:
        st.session_state["_seen_token"] = token
        st.session_state["refreshed_at"] = datetime.now()


def refreshed_label() -> str:
    stamp = st.session_state.get("refreshed_at")
    return stamp.strftime("%H:%M:%S") if stamp else "N/A"


def skip_link() -> None:
    st.html(
        '<div id="cc-top"></div>'
        '<a class="skip-link" href="#main-content">Skip to main content</a>'
        f'<div class="print-head">Carbon Cascade &middot; printed {datetime.now():%d %b %Y %H:%M} '
        f'&middot; site updated {updated_date():%d %b %Y}</div>'
    )


def main_anchor() -> None:
    st.html('<div id="main-content" tabindex="-1"></div>')


def back_to_top() -> None:
    st.html('<a class="to-top" href="#cc-top" aria-label="Back to top" title="Back to top">&uarr;</a>')


# --------------------------------------------------------------------------- #
# Error and success states (features 19, 20)
# --------------------------------------------------------------------------- #


def _state(kind: str, mark: str, title: str, detail: str) -> None:
    role = "alert" if kind == "is-error" else "status"
    st.html(
        f'<div class="empty-state {kind}" role="{role}"><span class="empty-mark" aria-hidden="true">{mark}</span>'
        f'<div class="empty-copy"><b>{html.escape(title)}</b><p>{html.escape(detail)}</p></div></div>'
    )


def error_state(title: str, detail: str, retry_key: str | None = None) -> None:
    _state("is-error", "!", title, detail)
    if retry_key and st.button("Try again", key=retry_key, icon=":material/refresh:"):
        st.rerun()


def success_state(title: str, detail: str) -> None:
    _state("is-success", "&check;", title, detail)


# --------------------------------------------------------------------------- #
# Progress bars (feature 8)
# --------------------------------------------------------------------------- #


def coverage_bars(df) -> None:
    n = len(df)
    fields = [
        ("Energy measured", int(df["energy_wh"].notna().sum())),
        ("CO₂e recorded", int(df["co2e_g"].notna().sum())),
        ("Latency recorded", int(df["latency_ms"].notna().sum())),
        ("Quality evaluated", int(df["quality_n"].isin(["Pass", "Fail"]).sum())),
        ("Timestamps readable", int(df["ts"].notna().sum())),
    ]
    rows = []
    for label, count in fields:
        pct = count / n * 100 if n else None
        value = "N/A" if pct is None else f"{pct:.0f}%"
        rows.append(
            f'<div class="share-row"><span>{label}</span>'
            f'<div class="share-bar" role="progressbar" aria-label="{label}" aria-valuemin="0" '
            f'aria-valuemax="100" aria-valuenow="{0 if pct is None else round(pct)}">'
            f'<i class="local" style="width:{0 if pct is None else pct:.1f}%"></i></div><b>{value}</b></div>'
        )
    st.markdown(
        '<div class="sec"><h2>Measurement coverage</h2>'
        '<p>Share of logged requests that carry a recorded value for each field.</p></div>'
        '<div class="share-panel cov-panel">' + "".join(rows) + "</div>",
        unsafe_allow_html=True,
    )


# --------------------------------------------------------------------------- #
# Copy buttons (feature 11)
# --------------------------------------------------------------------------- #


def copy_button(text: str, label: str = "Copy", mode: str = "text") -> None:
    """mode='link' copies the address of the current page instead of `text`."""
    if mode == "text" and not text:
        return
    dark = get_theme() == "dark"
    bg, fg, line = ("#1E5143", "#F2F5F3", "#2A5A4D") if dark else ("#FFFFFF", "#17342C", "#D5DDD8")
    payload = "window.parent.location.href" if mode == "link" else json.dumps(text).replace("</", "<\\/")
    components.html(
        f"""<style>body{{margin:0}}button{{font:600 12px 'Fira Sans',system-ui,sans-serif;min-height:38px;
padding:0 12px;border:1px solid {line};border-radius:2px;background:{bg};color:{fg};cursor:pointer;
transition:border-color .14s,transform .12s}}button:hover{{border-color:#123A31}}button:active{{transform:scale(.985)}}
button:focus-visible{{outline:2px solid #46A8E8;outline-offset:2px}}</style>
<button id="b" type="button">{html.escape(label)}</button><span id="s" role="status" aria-live="polite" style="position:absolute;left:-9999px"></span>
<script>
const b=document.getElementById('b'),s=document.getElementById('s'),L={json.dumps(label)};
b.onclick=async()=>{{const t={payload};let ok=false;
try{{await navigator.clipboard.writeText(t);ok=true}}catch(e){{
const a=document.createElement('textarea');a.value=t;document.body.appendChild(a);a.select();
try{{ok=document.execCommand('copy')}}catch(e2){{}}a.remove()}}
b.textContent=ok?'Copied':'Copy failed';s.textContent=b.textContent;
setTimeout(()=>{{b.textContent=L;s.textContent=''}},1800)}};
</script>""",
        height=44,
    )


# --------------------------------------------------------------------------- #
# Site search (feature 1)
# --------------------------------------------------------------------------- #

SEARCH_PAGES = [
    ("Command center", "command-center", "Totals, local versus cloud split, latency and measurement coverage",
     "overview kpi total requests local cloud latency coverage progress"),
    ("Routing intelligence", "routing-intelligence", "Complexity classification, routing, escalations and fallbacks",
     "routing simple moderate complex escalation fallback sankey quality"),
    ("Energy analytics", "energy-analytics", "GPU energy, power, CO2e and how each value was measured",
     "energy wh gpu nvml power co2e carbon methodology sustainability"),
    ("Model comparison", "model-comparison", "Qwen 2.5 1.5B versus Gemini side by side",
     "qwen gemini latency failure rate quality compare model"),
    ("Live inference logs", "live-inference-logs", "Filterable request table with CSV export",
     "logs requests table filter export csv errors download"),
    ("Benchmark analysis", "benchmark-analysis", "Gemini-only baseline versus Carbon Cascade routing",
     "benchmark baseline experiment export savings"),
    ("System architecture", "system-architecture", "Layers, design principles, FAQ and database column health",
     "architecture layers faq help data health columns"),
]

FAQ = [
    ("What does Carbon Cascade do?",
     "In the original hybrid design, simple and moderate prompts went to a local Qwen 2.5 1.5B model through Ollama "
     "and complex prompts went to Gemini. Weak local answers escalated to Gemini, and a Gemini failure fell back "
     "to the local model. This deployment is local by default; Cloud Gemini is an explicit Playground choice and "
     "only works when an API key and model are configured.", None),
    ("How is GPU energy measured?",
     "NVML power sampling covers the whole GPU during the monitoring window. It includes background activity, so it is "
     "an upper bound on what the model itself used.", None),
    ("Why does Gemini show N/A for energy?",
     "Cloud energy is neither measured nor estimated here. Missing values always display as N/A, never as zero.", None),
    ("Does the dashboard calculate CO₂e?",
     "No. The dashboard only shows what is recorded. The local worker can record CO₂e from measured GPU energy "
     "when a grid intensity (gCO₂e/kWh) is configured; otherwise it stays N/A.", None),
    ("How do I point the dashboard at my database?",
     "Open Data source in the top bar, or set an environment variable before launching.",
     "export CARBON_CASCADE_DB=/path/to/your.db\nstreamlit run dashboard.py"),
    ("How do I run a Gemini-only baseline?",
     "Cloud Gemini runs are manual and opt-in, not automatic. To prepare a baseline, select Cloud Gemini after "
     "configuring it, or log runs into routing_logs with the word baseline (or gemini_only) in routing_reason "
     "or measurement_method. The benchmark page then compares them against normal routing.", None),
    ("Does the dashboard change my data?",
     "Analytics views open the database read-only. The Playground records completed local or demo runs in "
     "routing_logs through the project's existing logger. The site can also write "
     "contact_messages.jsonl and, with your consent, utm_log.jsonl.", None),
    ("How do I get access to this site?",
     "Choose Create account with your email and a password. New accounts are viewers and can read "
     "every analytics view. Passwords are stored only as salted PBKDF2 hashes.", None),
    ("Who can use the Playground?",
     "Every signed-in account can use the interactive Playground for free. Runs are rate-limited and "
     "recorded in routing_logs. Admins additionally control the data source and user roles.", None),
    ("How are cloud costs controlled?",
     "Cloud Gemini requires a cost acknowledgement on every browser session. An optional daily run cap is "
     "reserved before each cloud call, and cache hits never spend credits or consume that cap.", None),
]


def _entries() -> list[dict]:
    out = [{"title": t, "slug": s, "desc": d, "kw": k, "kind": "Page"} for t, s, d, k in SEARCH_PAGES]
    out += [{"title": q, "slug": "system-architecture", "desc": a[:110] + ("…" if len(a) > 110 else ""),
             "kw": a, "kind": "FAQ"} for q, a, _ in FAQ]
    return out


def search(query: str) -> list[dict]:
    query = query[:200]
    tokens = re.findall(r"[a-z0-9]+", query.lower())
    if not tokens:
        return []
    scored = []
    for e in _entries():
        hay = f'{e["title"]} {e["desc"]} {e["kw"]}'.lower()
        if not all(t in hay for t in tokens):
            continue
        score = sum(3 for t in tokens if t in e["title"].lower()) + len(tokens)
        scored.append((score, e))
    scored.sort(key=lambda x: -x[0])
    return [e for _, e in scored][:6]


def search_popover(carry: dict) -> None:
    with st.popover("Search", icon=":material/search:", key="search_popover"):
        query = st.text_input("Search this site", key="site_q", placeholder="energy, fallback, export")
        if not query.strip():
            st.caption("Type a word to find a view or an answer.")
            return
        hits = search(query)
        if not hits:
            st.html('<div class="empty-state"><span class="empty-mark" aria-hidden="true">—</span>'
                    '<div class="empty-copy"><b>No matches</b><p>Try a shorter word such as '
                    '&ldquo;energy&rdquo; or &ldquo;logs&rdquo;.</p></div></div>')
            return
        links = []
        for e in hits:
            q = urlencode(carry_params({"view": e["slug"], **carry}))
            links.append(
                f'<a class="search-hit" href="?{html.escape(q)}"><b>{html.escape(e["title"])}'
                f'<span>{e["kind"]}</span></b><small>{html.escape(e["desc"])}</small></a>'
            )
        st.html('<div class="search-hits">' + "".join(links) + "</div>")


# --------------------------------------------------------------------------- #
# FAQ (feature 12)
# --------------------------------------------------------------------------- #


def faq_section() -> None:
    st.markdown('<div class="sec"><h2>Frequently asked questions</h2>'
                '<p>Short answers about measurement, data and setup.</p></div>', unsafe_allow_html=True)
    for question, answer, code in FAQ:
        with st.expander(question):
            st.write(answer)
            if code:
                st.code(code, language="bash")


# --------------------------------------------------------------------------- #
# Contact, confirm modals, success and error states (features 3, 14, 19, 20)
# --------------------------------------------------------------------------- #

_EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
_CTRL = re.compile(r"[\x00-\x08\x0b-\x1f\x7f]")
TOPICS = ["General question", "Bug report", "Collaboration", "Judging or press"]


def validate_contact(name: str, email: str, message: str) -> list[str]:
    errors = []
    name, email, message = name.strip(), email.strip(), message.strip()
    if len(name) < 2:
        errors.append("Enter your name.")
    if len(name) > 80:
        errors.append("Keep your name under 80 characters.")
    if not _EMAIL.match(email):
        errors.append("Enter a valid email address.")
    if len(email) > 120:
        errors.append("Keep your email under 120 characters.")
    if len(message) < 10:
        errors.append("The message needs at least 10 characters.")
    if len(message) > 1000:
        errors.append("Keep the message under 1,000 characters.")
    return errors


def _save_contact(payload: dict) -> None:
    """Write an encrypted contact row and report the result inside the drawer."""
    row = {"ts": datetime.now().isoformat(timespec="seconds"), **payload,
           **st.session_state.get("utm", {})}
    if _append_jsonl(CONTACT_FILE, row):
        st.session_state["contact_sent"] = True
        st.session_state["contact_count"] = st.session_state.get("contact_count", 0) + 1
        st.session_state["contact_last_ts"] = time.time()
        success_state("Message sent", f"Saved to {CONTACT_FILE.name}. We will reply by email.")
        st.toast("Message sent. Thank you!", icon=":material/check_circle:")
    else:
        st.session_state["contact_error"] = True
        error_state("Message not saved", "The app could not write to its folder. Try again or use the repository issues page.")
        st.toast("Could not save your message.", icon=":material/error:")


def _contact_form() -> None:
    """Inline contact form rendered inside the Site tools drawer."""
    if time.time() - float(st.session_state.get("contact_last_ts", 0) or 0) < 3:
        error_state("Please wait", "Try again in a few seconds.")
        return
    with st.form("contact_form", border=False):
        name = st.text_input("Name", max_chars=80)
        email = st.text_input("Email", max_chars=120)
        topic = st.selectbox("Topic", TOPICS)
        message = st.text_area("Message", max_chars=1000, height=100)
        submitted = st.form_submit_button("Review and send")
    if submitted:
        errors = validate_contact(name, email, message)
        if errors:
            error_state("Check the form", " ".join(errors))
            return
        payload = {"name": _CTRL.sub("", name.strip()), "email": _CTRL.sub("", email.strip()),
                   "topic": topic, "message": _CTRL.sub("", message.strip())}
        st.session_state["contact_pending"] = payload
        _contact_review(payload)


def _contact_review(payload: dict) -> None:
    """Confirmation step rendered inside the drawer, without a nested dialog."""
    st.markdown("**Check the details before sending.**")
    st.text(f'From:  {payload["name"]} <{payload["email"]}>\nTopic: {payload["topic"]}')
    st.text_area("Message", payload["message"], disabled=True, height=100, key="contact_review")
    c1, c2 = st.columns(2)
    if c1.button("Send message", type="primary", key="contact_yes"):
        st.session_state.pop("contact_pending", None)
        _save_contact(payload)
        return
    if c2.button("Cancel", key="contact_no"):
        st.session_state.pop("contact_pending", None)
        _contact_form()


def _contact_success() -> None:
    success_state("Message sent", f"Saved to {CONTACT_FILE.name}. We will reply by email.")
    if st.button("Send another", key="contact_again"):
        st.session_state["contact_sent"] = False
        _contact_form()


def contact_section() -> None:
    """Inline contact flow for the Site tools drawer."""
    if st.session_state.pop("contact_error", False):
        error_state("Message not saved", "The app could not write to its folder. Try again or use the repository issues page.")
    if st.session_state.get("contact_sent"):
        _contact_success()
        return
    if st.session_state.get("contact_count", 0) >= 5:
        error_state("Message limit reached", "You can send up to 5 messages per visit.")
        return

    pending = st.session_state.get("contact_pending")
    if pending:
        _contact_review(pending)
        return
    _contact_form()


def contact_popover() -> None:
    """Compatibility alias for callers that still expect the old popover name."""
    contact_section()


# --------------------------------------------------------------------------- #
# Accounts, sessions, sign-in and sign-up (feature 9)
# --------------------------------------------------------------------------- #

# Compatibility aliases for the original single-password implementation.
_PBKDF2_PREFIX = accounts.HASH_PREFIX
_PBKDF2_ITERATIONS = accounts.ITERATIONS

_LOGIN_WINDOW = 300
_LOGIN_MAX = 10
_SIGNUP_WINDOW = 3600
_SIGNUP_MAX = 5
_LOGIN_ATTEMPTS: dict[str, list[float]] = {}
_SIGNUP_ATTEMPTS: dict[str, list[float]] = {}
_BOOTSTRAPPED = False


def _setting(name: str) -> str:
    return config.get_setting(name)


def _password_hash() -> str:
    return _setting("CARBON_CASCADE_PASSWORD_HASH")


def _password() -> str:
    return _setting("CARBON_CASCADE_PASSWORD")


def _auth_configured() -> bool:
    """True when at least one way to sign in exists."""
    if _password_hash() or _password():
        return True
    try:
        return bool(accounts.list_users())
    except Exception:
        return False


def _require_auth() -> bool:
    """Authentication is on when configured, and can be forced with an env flag."""
    raw = _setting("CARBON_CASCADE_REQUIRE_AUTH").lower()
    if raw in ("1", "true", "yes", "on"):
        return True
    if raw in ("0", "false", "no", "off"):
        return False
    return _auth_configured()


def _session_hours() -> float:
    try:
        value = float(_setting("CARBON_CASCADE_SESSION_HOURS") or 8)
    except ValueError:
        return 8.0
    return min(max(value, 0.25), 24.0)


def _secret() -> str:
    return _setting("CARBON_CASCADE_SECRET") or _password_hash() or _password()


def _sign(secret: str, payload: str) -> str:
    return hmac.new(secret.encode("utf-8"), payload.encode("utf-8"), hashlib.sha256).hexdigest()


def _token(user: dict | None = None) -> str:
    """Signed per-user token; includes a password version so old sessions die."""
    secret = _secret()
    if not secret:
        return ""
    if user is None:  # compatibility default: the bootstrap administrator
        user = {"id": 0, "role": "admin"}
    expires = int(time.time() + _session_hours() * 3600)
    version = int(user.get("password_changed_at") or 0)
    payload = (
        f"v3:{int(user.get('id') or 0)}:{user.get('role') or 'viewer'}:"
        f"{expires}:{version}"
    )
    return f"{payload}:{_sign(secret, payload)}"


def _token_identity(token: str | None) -> tuple[int, str] | None:
    """Return (user id, role) from a valid, unexpired, current token."""
    secret = _secret()
    if not secret or not token:
        return None
    try:
        parts = token.split(":")
        if len(parts) != 6 or parts[0] != "v3":
            return None
        _, uid_s, role, expires_s, version_s, signature = parts
        if role not in accounts.ROLES:
            return None
        if int(expires_s) < int(time.time()):
            return None
        uid = int(uid_s)
        stored = accounts.get_user(uid)
        if stored and int(stored.get("password_changed_at") or 0) != int(version_s):
            return None  # password was changed after this token was issued
        payload = f"v3:{uid_s}:{role}:{expires_s}:{version_s}"
        if not hmac.compare_digest(signature, _sign(secret, payload)):
            return None
        return uid, role
    except (ValueError, TypeError):
        return None


def _valid_token(token: str | None) -> bool:
    return _token_identity(token) is not None


def _login_key() -> str:
    try:
        return str(st.context.ip_address or "local")
    except Exception:
        return "local"


def _recent_attempts(store: dict, key: str, window: float) -> list[float]:
    now = time.time()
    recent = [t for t in store.get(key, []) if now - t < window]
    store[key] = recent
    return recent


def _attempt_count(store: dict, key: str, window: float) -> int:
    return len(_recent_attempts(store, key, window))


def _record_attempt(store: dict, key: str, window: float = _LOGIN_WINDOW) -> int:
    recent = _recent_attempts(store, key, window)
    recent.append(time.time())
    while len(store) > 2000:  # bound memory if an attacker rotates source IPs
        store.pop(next(iter(store)), None)
    return len(recent)


def _clear_attempts(store: dict, key: str) -> None:
    store.pop(key, None)


def current_user() -> dict | None:
    if not st.session_state.get("authed"):
        return None
    user = st.session_state.get("user")
    return user if isinstance(user, dict) and user.get("id") else None


def is_admin() -> bool:
    user = current_user()
    return bool(user and user.get("role") == "admin")


def _set_session(user: dict | None, *, at: float, signed_out: bool,
                 reset_attempts: bool = True) -> None:
    state = {
        "authed": bool(user), "authed_at": at if user else 0,
        "user": user, "signed_out": signed_out,
    }
    if reset_attempts:
        state.update(login_fails=0, login_lock_until=0)
    st.session_state.update(state)


def _sign_out(quiet: bool = False) -> None:
    _set_session(None, at=0, signed_out=True)
    queue_cookie(AUTH_COOKIE, "", -1)
    if not quiet:
        st.rerun()


def _restore_from_cookie() -> dict | None:
    identity = _token_identity(_cookie(AUTH_COOKIE))
    if not identity:
        return None
    uid, role = identity
    user = accounts.get_user(uid)
    if not user or not user["active"] or user["role"] != role:
        return None
    return user


def _start_session(user: dict) -> None:
    _set_session(user, at=time.time(), signed_out=False)
    queue_cookie(AUTH_COOKIE, _token(user), _session_hours() / 24)


def _render_auth_ui() -> None:
    key = _login_key()
    now = time.time()
    lock_until = float(st.session_state.get("login_lock_until", 0) or 0)
    locked_out = (
        lock_until > now
        or _attempt_count(_LOGIN_ATTEMPTS, key, _LOGIN_WINDOW) >= _LOGIN_MAX
    )
    with st.container(key="login_card"):
        st.markdown(
            '<div class="page-head"><div class="page-eyebrow"><b>00</b><i></i><span>account</span></div>'
            '<div class="page-title-row"><h1>Welcome to Carbon Cascade</h1></div>'
            '<p>Sign in to explore the dashboard, or create a free viewer account. '
            'The interactive Playground is open to every signed-in account and never spends credits.</p></div>',
            unsafe_allow_html=True,
        )
        signin_tab, signup_tab = st.tabs(["Sign in", "Create account"])
        with signin_tab:
            if locked_out:
                wait = max(1, int(lock_until - now)) if lock_until > now else _LOGIN_WINDOW
                error_state("Too many attempts", f"Try again in about {wait} seconds.")
            else:
                with st.form("signin_form", border=False):
                    email = st.text_input(
                        "Email", key="signin_email", autocomplete="email",
                        placeholder="you@example.com",
                    )
                    entered = st.text_input(
                        "Password", type="password", key="signin_pw",
                        autocomplete="current-password",
                    )
                    go = st.form_submit_button(
                        "Sign in", type="primary", use_container_width=True
                    )
                if go:
                    user = accounts.authenticate(email, entered)
                    if user:
                        _clear_attempts(_LOGIN_ATTEMPTS, key)
                        _start_session(user)
                        st.toast("Signed in. Welcome back!", icon=":material/login:")
                        st.rerun()
                    else:
                        fails = _record_attempt(_LOGIN_ATTEMPTS, key)
                        if fails >= _LOGIN_MAX:
                            st.session_state["login_lock_until"] = now + _LOGIN_WINDOW
                            error_state("Too many attempts", "Try again in 5 minutes.")
                        else:
                            time.sleep(0.4)
                            error_state(
                                "Could not sign in",
                                "Check your email and password. "
                                f"{max(1, _LOGIN_MAX - fails)} attempts remaining.",
                            )
        with signup_tab:
            if _attempt_count(_SIGNUP_ATTEMPTS, key, _SIGNUP_WINDOW) >= _SIGNUP_MAX:
                error_state(
                    "Sign-up limit reached",
                    "You can create up to 5 accounts per hour. Try again later.",
                )
            else:
                st.caption(
                    f"Viewer accounts can browse all seven read-only views. "
                    f"Passwords need at least {accounts.MIN_PASSWORD} characters."
                )
                with st.form("signup_form", border=False):
                    new_email = st.text_input(
                        "Email", key="signup_email", autocomplete="email",
                        placeholder="you@example.com",
                    )
                    new_pw = st.text_input(
                        "Password", type="password", key="signup_pw",
                        autocomplete="new-password",
                    )
                    confirm = st.text_input(
                        "Confirm password", type="password", key="signup_confirm",
                        autocomplete="new-password",
                    )
                    create = st.form_submit_button(
                        "Create my account", type="primary", use_container_width=True
                    )
                if create:
                    _record_attempt(_SIGNUP_ATTEMPTS, key, _SIGNUP_WINDOW)
                    if new_pw != confirm:
                        error_state("Passwords do not match", "Enter the same password twice.")
                    else:
                        try:
                            user = accounts.create_user(new_email, new_pw)
                        except ValueError:
                            # Generic message: do not reveal whether an email exists.
                            error_state(
                                "Account not created",
                                "Check the details, or sign in if you already registered.",
                            )
                        else:
                            _start_session(user)
                            st.toast("Account created. Welcome!", icon=":material/check_circle:")
                            st.rerun()


def auth_gate() -> bool:
    """True when the dashboard may be shown. Fails closed when auth is required."""
    global _BOOTSTRAPPED
    if not _require_auth():
        return True
    if not _BOOTSTRAPPED:
        try:
            accounts.bootstrap_admin()
            _BOOTSTRAPPED = True
        except Exception:
            logging.exception("Could not initialise user accounts")
    if not _auth_configured():
        st.error(
            "Authentication is required, but no accounts are configured. "
            "Set CARBON_CASCADE_PASSWORD_HASH to seed the first admin."
        )
        return False

    now = time.time()
    authed_at = float(st.session_state.get("authed_at", 0) or 0)
    if st.session_state.get("authed"):
        if not authed_at or now - authed_at > _session_hours() * 3600:
            _sign_out(quiet=True)
        else:
            user = current_user()
            live = accounts.get_user(user["id"]) if user else None
            if not live or not live["active"]:
                _sign_out(quiet=True)
            else:
                st.session_state["user"] = live  # reflect role changes immediately

    if st.session_state.get("authed") and current_user():
        return True

    if not st.session_state.get("signed_out"):
        restored = _restore_from_cookie()
        if restored:
            _set_session(restored, at=now, signed_out=False, reset_attempts=False)
            return True

    _render_auth_ui()
    return False


def _password_section(user: dict) -> None:
    with st.form("change_password_form", border=False):
        current = st.text_input(
            "Current password", type="password", key="pw_current",
            autocomplete="current-password",
        )
        new_pw = st.text_input(
            "New password", type="password", key="pw_new", autocomplete="new-password",
            help=f"At least {accounts.MIN_PASSWORD} characters.",
        )
        confirm = st.text_input(
            "Confirm new password", type="password", key="pw_confirm",
            autocomplete="new-password",
        )
        if st.form_submit_button("Update password", type="primary"):
            if new_pw != confirm:
                error_state("Passwords do not match", "Enter the same new password twice.")
            elif accounts.change_password(user["id"], current, new_pw):
                st.session_state["password_updated"] = True
                st.session_state["_reopen_site_tools"] = True
                st.rerun()
            else:
                error_state("Password not changed", "Your current password did not match.")


def _users_section() -> None:
    st.write(
        "Viewer accounts can use the Playground and read every analytics view. "
        "Set a person to **admin** to unlock data controls and user management."
    )
    me = current_user()
    for user in accounts.list_users():
        if me and user["id"] == me["id"]:
            st.markdown(f"**{html.escape(user['email'])}** · you · {user['role']}")
            continue
        with st.container(border=True):
            st.markdown(f"**{html.escape(user['email'])}**")
            c1, c2 = st.columns(2)
            role = c1.selectbox(
                "Role", accounts.ROLES, index=accounts.ROLES.index(user["role"]),
                key=f"user_role_{user['id']}",
            )
            active = c2.toggle("Active", value=user["active"], key=f"user_active_{user['id']}")
            if st.button("Save changes", key=f"user_save_{user['id']}"):
                accounts.set_role(user["id"], role)
                accounts.set_active(user["id"], active)
                st.toast("Account updated.", icon=":material/check_circle:")
                st.session_state["_reopen_site_tools"] = True
                st.rerun()


def _signout_button(key: str, *, primary: bool = False, container=None) -> bool:
    target = container or st
    return target.button(
        "Sign out", icon=":material/logout:", key=key, width="content",
        type="primary" if primary else "secondary",
    )


def _signout_section() -> None:
    confirm = st.session_state.pop("site_signout_confirm", False)
    if _signout_button("signout_btn"):
        confirm = True
    if not confirm:
        return
    st.markdown("**Sign out?** You will need to sign in again to view the dashboard.")
    c1, c2 = st.columns(2)
    yes = _signout_button("signout_yes", primary=True, container=c1)
    cancel = c2.button("Cancel", key="signout_no")
    if yes:
        _sign_out()
    if cancel:
        st.session_state.pop("site_signout_confirm", None)
        _signout_button("signout_again")


def account_section() -> None:
    """Inline account controls for the Site tools drawer."""
    user = current_user()
    if not user:
        return
    st.markdown(f"**{html.escape(user['email'])}** · {user['role']}")
    with st.expander("My account"):
        _password_section(user)
    if is_admin():
        with st.expander("Manage users"):
            _users_section()
    _signout_section()


@_dialog("My account")
def account_dialog() -> None:
    """Compatibility alias; the drawer renders this content inline."""
    user = current_user()
    if user:
        with st.expander("My account", expanded=True):
            _password_section(user)


@_dialog("Manage users")
def manage_accounts_dialog() -> None:
    """Compatibility alias; the drawer renders this content inline."""
    if is_admin():
        with st.expander("Manage users", expanded=True):
            _users_section()


@_dialog("Sign out?")
def confirm_signout() -> None:
    """Compatibility alias; the drawer renders this content inline."""
    _signout_section()


def _drawer_section(number: str, title: str) -> None:
    st.html(
        f'<div class="drawer-section"><b>{html.escape(number)}</b>'
        f'<span>{html.escape(title)}</span></div>'
    )


@_drawer("Site tools")
def site_tools_dialog(carry: dict, repo_url: str) -> None:
    """Right-side drawer with every site-wide utility except search."""
    st.html(
        '<div class="drawer-intro"><b>TOOLS &amp; ACCOUNT</b>'
        '<p>Appearance, contact, account and source. Search stays in the navigation.</p></div>'
    )
    _drawer_section("01", "Appearance")
    theme_button(reopen_tools=True)
    st.divider()
    _drawer_section("02", "Contact")
    contact_section()
    st.divider()
    _drawer_section("03", "Account")
    account_section()
    st.divider()
    _drawer_section("04", "Source")
    st.link_button("Repository", utm_url(repo_url, "site_tools_drawer"), width="content")
    st.caption("Search lives in the navigation bar.")


def site_tools(carry: dict, repo_url: str) -> None:
    """Header trigger for the Site tools drawer."""
    if st.session_state.pop("password_updated", False):
        st.toast("Password updated.", icon=":material/check_circle:")
    opened = st.button(
        "Site tools", icon=":material/tune:", key="site_tools_btn", width="content"
    )
    if opened:
        site_tools_dialog(carry, repo_url)
    elif st.session_state.pop("_reopen_site_tools", False):
        site_tools_dialog(carry, repo_url)


# --------------------------------------------------------------------------- #
# Dark charts (feature 2)
# --------------------------------------------------------------------------- #

_DARK_MAP = {
    # Approved light palette -> high-contrast dark equivalents
    "#123A31": "#E8F1EC", "#46A8E8": "#46A8E8", "#C06642": "#E58A63",
    "#F0A93C": "#F5BE62", "#D5DDD8": "#2A5A4D", "#17342C": "#F2F5F3",
    "#65746B": "#A8C2B6", "#E7EFEA": "#1B4A3F", "#F2F5F3": "#0D211C",
    "#FFFFFF": "#123A31",
    # Legacy tokens kept for cached/custom figures
    "#253B37": "#E8EFE9", "#D9E0D7": "#2B3E39", "#66776C": "#A5B9AC",
    "#F5F3EA": "#0D211C", "#DDE8DC": "#2A4540", "#BFD4D8": "#46A8E8",
    "#829B87": "#E8F1EC", "#E8E1F2": "#F5BE62",
}


def dark_charts(style_fn):
    """Wrap the dashboard's style_fig so every chart follows the theme."""
    def wrapper(fig, *args, **kwargs):
        fig = style_fn(fig, *args, **kwargs)
        if get_theme() != "dark":
            return fig
        fig.update_layout(template="plotly_dark")
        raw = fig.to_json()
        for old, new in _DARK_MAP.items():
            raw = raw.replace(old, new).replace(old.lower(), new)
        return go.Figure(json.loads(raw))
    wrapper.__name__ = getattr(style_fn, "__name__", "style_fig")
    return wrapper


# --------------------------------------------------------------------------- #
# CSS (features 2, 4, 6, 7, 8, 10, 13, 16, 17, 19, 20)
# --------------------------------------------------------------------------- #

FEATURE_CSS = """
<style>
/* 17 skip link */
.skip-link { position: absolute; left: -9999px; top: 8px; z-index: 500; padding: 10px 14px;
  background: var(--ink); color: var(--canvas); font: 600 12px var(--mono); border-radius: 2px; text-decoration: none; }
.skip-link:focus { left: 12px; outline: 2px solid var(--sky); outline-offset: 2px; }
#main-content:focus { outline: none; }

/* 4 loading: slim animated bar while the script runs, plus a calmer spinner */
.stApp[data-test-script-state="running"]::before { content: ""; position: fixed; top: 0; left: 0; right: 0;
  height: 2px; z-index: 300; background: linear-gradient(90deg, transparent, var(--moss), var(--ink), transparent);
  background-size: 200% 100%; animation: cc-load 1.1s linear infinite; }
@keyframes cc-load { from { background-position: 200% 0; } to { background-position: -200% 0; } }
[data-testid="stSpinner"] { color: var(--secondary); font-family: var(--mono); font-size: 12px; }
iframe[height="0"] { position: absolute; width: 0; height: 0; border: 0; }
.stElementContainer:has(iframe[height="0"]) { position: absolute; width: 0; height: 0; overflow: hidden; }

/* 8 progress bars */
.cov-panel .share-row { grid-template-columns: 180px minmax(0, 1fr) 54px; }
.cov-panel .share-bar { height: 6px; }
.cov-panel .share-bar i { animation: cc-grow 700ms var(--ease) backwards; transition: width 400ms var(--ease); }
@keyframes cc-grow { from { width: 0; } }

/* 7 hover and focus states for surfaces that had none */
.panel, .lead, .note, .empty-state, .context-strip, .share-panel { transition: border-color 160ms var(--ease), background-color 160ms var(--ease); }
.panel:hover, .lead:hover, .share-panel:hover, .empty-state:hover { border-color: var(--moss); }
.flow-step:hover, .context-strip span:hover { color: var(--text); background: var(--wash); }
.stApp [data-testid="stExpander"] { transition: border-color 160ms var(--ease); }
.stApp [data-testid="stExpander"]:hover { border-color: var(--moss); }
.stApp [data-testid="stExpander"] summary:hover { background: var(--sage); }
.foot-brand:hover .foot-mark { border-color: var(--moss); }

/* 13 back to top */
.to-top { position: fixed; right: 20px; bottom: 20px; z-index: 150; width: 42px; height: 42px;
  display: grid; place-items: center; border: 1px solid var(--ink); border-radius: 2px;
  background: var(--ink); color: var(--canvas); font: 600 18px var(--mono); text-decoration: none;
  box-shadow: 0 4px 14px rgba(18, 58, 49, .18);
  transition: background-color 160ms var(--ease), transform 160ms var(--ease); }
.to-top:hover { background: var(--secondary); transform: translateY(-2px); }
.to-top:focus-visible { outline: 2px solid var(--sky); outline-offset: 2px; }

/* 6 cookie banner */
.st-key-cookie_banner { position: fixed; left: 16px; bottom: 16px; z-index: 200; width: min(460px, calc(100vw - 32px));
  padding: 14px 16px; border: 1px solid var(--line); border-radius: var(--radius); background: var(--surface);
  box-shadow: 0 18px 44px rgba(18, 58, 49, .18); animation: cc-in 240ms var(--ease) backwards; }
.st-key-cookie_banner p { font-size: 12px; line-height: 18px; margin: 0 0 8px; }

/* 9 account card */
.st-key-login_card { max-width: 560px; margin: 8vh auto 0; padding: 22px 24px; border: 1px solid var(--line);
  border-radius: var(--radius); background: var(--surface); }
.st-key-login_card [data-testid="stTabs"] [role="tab"] { font-size: 13px; font-weight: 600; }
.stApp [data-testid="stForm"] { border: 0; padding: 0; }

/* 19 error and 20 success states, reusing the empty-state layout */
.empty-state.is-error { border-left: 2px solid var(--terra); }
.empty-state.is-error .empty-mark { background: var(--terra); color: #FFFFFF; border-color: var(--terra); }
.empty-state.is-success { border-left: 2px solid var(--forest); }
.empty-state.is-success .empty-mark { background: var(--moss); color: #fff; border-color: var(--moss); }
.note.bad::before { content: "Error"; display: inline-block; margin-right: 8px; padding: 0 6px;
  font: 600 var(--fs-micro) var(--mono); letter-spacing: .1em; text-transform: uppercase; background: var(--terra); color: #FFFFFF; border-radius: 2px; }

/* Site tools drawer */
.drawer-intro { padding: 2px 0 10px; }
.drawer-intro b { color: var(--secondary); font: 600 10px var(--mono); letter-spacing: .12em; }
.drawer-intro p { margin: 6px 0 0; color: var(--secondary); font-size: 12px; line-height: 17px; }
.drawer-section { display: flex; align-items: center; gap: 9px; margin: 4px 0 10px; }
.drawer-section b { display: inline-flex; align-items: center; justify-content: center;
  width: 20px; height: 20px; border: 1px solid var(--line); border-radius: var(--radius-sm);
  color: var(--secondary); font: 10px var(--mono); }
.drawer-section span { color: var(--text); font: 600 10px var(--mono); letter-spacing: .1em; text-transform: uppercase; }
.stApp [data-testid="stDialog"] div[role="dialog"] { border-left: 1px solid var(--line) !important;
  border-radius: 0 !important; box-shadow: -18px 0 50px rgba(18,58,49,.18) !important; }
.stApp [data-testid="stDialog"] [data-testid="stDialogHeader"] { padding-bottom: 10px; border-bottom: 1px solid var(--line); }
.stApp [data-testid="stDialog"] .drawer-section + div { margin-top: 0; }

/* 1 search results */
.search-hits { display: grid; gap: 2px; min-width: 280px; }
.search-hit { display: grid; gap: 2px; padding: 9px 10px; border: 1px solid transparent; border-radius: 2px;
  color: var(--text); text-decoration: none; transition: background-color 140ms var(--ease), border-color 140ms var(--ease); }
.search-hit:hover, .search-hit:focus-visible { background: var(--sage); border-color: var(--line); }
.search-hit b { font-size: 13px; font-weight: 600; }
.search-hit b span { margin-left: 8px; padding: 1px 5px; border: 1px solid var(--line); border-radius: 2px;
  font: 500 9px var(--mono); letter-spacing: .08em; text-transform: uppercase; color: var(--secondary); }
.search-hit small { color: var(--secondary); font-size: 11px; line-height: 16px; }

/* 15 updated dates */
.foot-base time { color: inherit; }

/* 10 mobile: data bar wraps instead of overflowing */
.st-key-databar { flex-wrap: wrap; }
@media (max-width: 640px) {
  .st-key-databar { gap: 8px; }
  .cov-panel .share-row { grid-template-columns: 120px minmax(0, 1fr) 48px; }
  .to-top { right: 14px; bottom: 14px; }
  .st-key-cookie_banner { left: 8px; bottom: 8px; }
}

/* 16 print */
.print-head { display: none; }
@media print {
  :root { --canvas: #fff; --surface: #fff; --sage: #eef2ec; --line: #c9d2c8; --text: #111; --secondary: #333;
    --ink: #123A31; --mist: #9cc; --wash: #f6f6f6; }
  .stApp, main.stMain, [data-testid="stAppViewContainer"], [data-testid="stMain"], section.main
    { height: auto !important; overflow: visible !important; position: static !important; }
  .stApp { background: #fff !important; }
  .site-head, .st-key-headactions, .st-key-databar, .st-key-cookie_banner, .to-top, .skip-link, .mobile-nav,
  [data-testid="stPopover"], [data-testid="stToolbar"], [data-testid="stHeader"], .modebar,
  iframe, .stElementContainer:has(iframe) { display: none !important; }
  .print-head { display: block; margin: 0 0 12px; padding-bottom: 8px; border-bottom: 1px solid #999; font: 11px var(--mono); }
  [data-testid="stMainBlockContainer"] { max-width: none !important; padding: 0 12px !important; }
  .kpi, .panel, .stage, .share-panel, .layer, .note, [data-testid="stPlotlyChart"], [data-testid="stExpander"]
    { break-inside: avoid; }
  .kpi, .dark-panel { color: #fff !important; -webkit-print-color-adjust: exact; print-color-adjust: exact; }
  .foot-links a[href^="http"]::after { content: " (" attr(href) ")"; font-size: 9px; text-decoration: none; }
  * { animation: none !important; transition: none !important; }
}
</style>
"""

DARK_CSS = """
<style>
:root {
  --forest: #1E5143; --forest-deep: #143B31; --terra: #E58A63; --sky: #46A8E8; --amber: #F5BE62;
  --forest-wash: #1B4A3F; --sky-wash: #123F55; --terra-wash: #4A2A20; --amber-wash: #4A3515;
  --canvas: #0D211C; --surface: #123A31; --sage: #1B4A3F; --mist: #BFE7FA; --lavender: #4A3515;
  --line: #2A5A4D; --text: #F2F5F3; --secondary: #A8C2B6; --moss: #46A8E8; --ink: #1E5143;
  --hairline: rgba(242, 245, 243, .14); --wash: rgba(242, 245, 243, .04); --bad: #F2F5F3;
  color-scheme: dark;
}
.stApp, .stApp [data-testid="stMarkdownContainer"], .stApp [data-testid="stWidgetLabel"] p,
.stApp label, .stApp [data-testid="stCaptionContainer"], .stApp [data-testid="stExpander"] summary,
.stApp [data-testid="stExpander"] p, .stApp [data-testid="stToast"] { color: var(--text); }
.kpi, .kpi-value, .dark-panel, .dark-value, .split-row b, .nav-cta, .brand-mark-frame, .menu-toggle,
.skip-link, .to-top { color: var(--canvas); }
.empty-state.is-error .empty-mark { color: #FFFFFF; }
.kpi:first-child { background: #143B31; }
.page-eyebrow b, .sec::before, .foot-links a:hover { color: var(--mist); }
.stApp [data-baseweb="input"], .stApp [data-baseweb="base-input"], .stApp [data-baseweb="textarea"],
.stApp [data-baseweb="select"] > div { background-color: var(--surface) !important; border-color: var(--line) !important; }
.stApp input, .stApp textarea { color: var(--text) !important; -webkit-text-fill-color: var(--text) !important; }
[data-testid="stPopoverBody"], [data-baseweb="popover"] > div, [data-testid="stDialog"] div[role="dialog"]
  { background: var(--surface) !important; color: var(--text); }
.stApp [data-testid="stCode"], .stApp [data-testid="stCode"] pre { background: var(--sage) !important; }
.stApp [data-testid="stCode"] * { color: var(--text) !important; }
.stApp [data-testid="stDataFrame"] { filter: invert(1) hue-rotate(180deg); }
.stApp [data-testid="stSpinner"] { color: var(--secondary); }
</style>
"""


def theme_css() -> str:
    return DARK_CSS if get_theme() == "dark" else ""
