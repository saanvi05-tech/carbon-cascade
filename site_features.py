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
import os
import re
import time
from datetime import datetime
from pathlib import Path
from urllib.parse import parse_qsl, urlencode, urlparse, urlunparse

import plotly.graph_objects as go
import streamlit as st
import streamlit.components.v1 as components

APP_DIR = Path(__file__).resolve().parent
CONTACT_FILE = APP_DIR / "contact_messages.jsonl"
UTM_FILE = APP_DIR / "utm_log.jsonl"
CONSENT_COOKIE, AUTH_COOKIE, THEME_COOKIE = "cc_consent", "cc_auth", "cc_theme"
UTM_KEYS = ("utm_source", "utm_medium", "utm_campaign", "utm_term", "utm_content")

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


def _cookie(name: str):
    try:
        return st.context.cookies.get(name)
    except Exception:
        return None


def _append_jsonl(path: Path, row: dict) -> bool:
    try:
        with open(path, "a", encoding="utf-8") as fh:
            fh.write(json.dumps(row, ensure_ascii=False) + "\n")
        return True
    except OSError:
        return False


def _dialog(title: str):
    """st.dialog where available; plain inline rendering on very old Streamlit."""
    deco = getattr(st, "dialog", None)
    if deco is None:
        return lambda fn: fn
    return deco(title)


# --------------------------------------------------------------------------- #
# Cookies, consent, theme (features 2, 6)
# --------------------------------------------------------------------------- #


def queue_cookie(name: str, value: str, days: float) -> None:
    """Python cannot set cookies; queue them and let a tiny script do it on the next run."""
    st.session_state.setdefault("_cookie_queue", []).append((name, value, days))


def flush_cookies() -> None:
    queue = st.session_state.pop("_cookie_queue", [])
    if not queue:
        return
    lines = "".join(
        "d.cookie=" + json.dumps(f"{n}={v}; path=/; max-age={int(days * 86400)}; SameSite=Lax") + ";"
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
            "No third-party trackers are loaded."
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


def theme_button() -> None:
    dark = get_theme() == "dark"
    if st.button(
        "Light mode" if dark else "Dark mode",
        icon=":material/light_mode:" if dark else ":material/dark_mode:",
        key="theme_btn", help="Switch colour theme", width="content",
    ):
        new = "light" if dark else "dark"
        st.query_params["theme"] = new
        if consent_state() == "accepted":
            queue_cookie(THEME_COOKIE, new, 180)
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
        _append_jsonl(UTM_FILE, {
            "ts": datetime.now().isoformat(timespec="seconds"),
            "view": _qp("view") or "command-center", **utm,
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
    flush_cookies()
    capture_utm()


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
    bg, fg, line = ("#2E4843", "#F5F3EA", "#2B3E39") if dark else ("#FFFFFF", "#253B37", "#D9E0D7")
    payload = "window.parent.location.href" if mode == "link" else json.dumps(text).replace("</", "<\\/")
    components.html(
        f"""<style>body{{margin:0}}button{{font:600 12px 'Inter Tight',system-ui,sans-serif;min-height:38px;
padding:0 12px;border:1px solid {line};border-radius:2px;background:{bg};color:{fg};cursor:pointer;
transition:border-color .14s,transform .12s}}button:hover{{border-color:#829B87}}button:active{{transform:scale(.985)}}
button:focus-visible{{outline:2px solid #829B87;outline-offset:2px}}</style>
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
     "It sends simple and moderate prompts to a local Qwen 2.5 1.5B model through Ollama and complex prompts to Gemini. "
     "Weak local answers escalate to Gemini, and a Gemini failure falls back to the local model.", None),
    ("How is GPU energy measured?",
     "NVML power sampling covers the whole GPU during the monitoring window. It includes background activity, so it is "
     "an upper bound on what the model itself used.", None),
    ("Why does Gemini show N/A for energy?",
     "Cloud energy is neither measured nor estimated here. Missing values always display as N/A, never as zero.", None),
    ("Does the dashboard calculate CO₂e?",
     "No. CO₂e appears exactly as recorded in the database. If nothing was recorded, nothing is shown.", None),
    ("How do I point the dashboard at my database?",
     "Open Data source in the top bar, or set an environment variable before launching.",
     "export CARBON_CASCADE_DB=/path/to/your.db\nstreamlit run dashboard.py"),
    ("How do I run a Gemini-only baseline?",
     "Log baseline runs into routing_logs with the word baseline in routing_reason or measurement_method. "
     "The benchmark page then compares them against normal routing.", None),
    ("Does the dashboard change my data?",
     "No. The database is opened read-only. The only files the site can write are contact_messages.jsonl and, "
     "with your consent, utm_log.jsonl.", None),
    ("How do I password-protect a public deployment?",
     "Set a password before launching. The login form has a show/hide eye on the password field.",
     "export CARBON_CASCADE_PASSWORD='choose-a-long-passphrase'\nstreamlit run dashboard.py"),
]


def _entries() -> list[dict]:
    out = [{"title": t, "slug": s, "desc": d, "kw": k, "kind": "Page"} for t, s, d, k in SEARCH_PAGES]
    out += [{"title": q, "slug": "system-architecture", "desc": a[:110] + ("…" if len(a) > 110 else ""),
             "kw": a, "kind": "FAQ"} for q, a, _ in FAQ]
    return out


def search(query: str) -> list[dict]:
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
    if len(name.strip()) < 2:
        errors.append("Enter your name.")
    if not _EMAIL.match(email.strip()):
        errors.append("Enter a valid email address.")
    if len(message.strip()) < 10:
        errors.append("The message needs at least 10 characters.")
    return errors


@_dialog("Send this message?")
def confirm_send(payload: dict) -> None:
    st.write("Please check the details before sending.")
    st.text(f'From:  {payload["name"]} <{payload["email"]}>\nTopic: {payload["topic"]}')
    st.text_area("Message", payload["message"], disabled=True, height=110, key="confirm_msg_view")
    c1, c2 = st.columns(2)
    if c1.button("Send message", type="primary", key="contact_yes"):
        row = {"ts": datetime.now().isoformat(timespec="seconds"), **payload,
               **st.session_state.get("utm", {})}
        if _append_jsonl(CONTACT_FILE, row):
            st.session_state["contact_sent"] = True
            st.session_state["contact_count"] = st.session_state.get("contact_count", 0) + 1
            st.toast("Message sent. Thank you!", icon=":material/check_circle:")
        else:
            st.session_state["contact_error"] = True
            st.toast("Could not save your message.", icon=":material/error:")
        st.rerun()
    if c2.button("Cancel", key="contact_no"):
        st.rerun()


def contact_popover() -> None:
    with st.popover("Contact", icon=":material/mail:", key="contact_popover"):
        if st.session_state.pop("contact_error", False):
            error_state("Message not saved", "The app could not write to its folder. Try again or use the repository issues page.")
        if st.session_state.get("contact_sent"):
            success_state("Message sent", f"Saved to {CONTACT_FILE.name}. We will reply by email.")
            if st.button("Send another", key="contact_again"):
                st.session_state["contact_sent"] = False
                st.rerun()
            return
        if st.session_state.get("contact_count", 0) >= 5:
            error_state("Message limit reached", "You can send up to 5 messages per visit.")
            return
        with st.form("contact_form", border=False):
            name = st.text_input("Name", max_chars=80)
            email = st.text_input("Email", max_chars=120)
            topic = st.selectbox("Topic", TOPICS)
            message = st.text_area("Message", max_chars=1000, height=120)
            submitted = st.form_submit_button("Review and send")
        if submitted:
            errors = validate_contact(name, email, message)
            if errors:
                error_state("Check the form", " ".join(errors))
            else:
                confirm_send({"name": _CTRL.sub("", name.strip()), "email": _CTRL.sub("", email.strip()),
                              "topic": topic, "message": _CTRL.sub("", message.strip())})


# --------------------------------------------------------------------------- #
# Password gate (feature 9). Streamlit's password field has a built-in show/hide eye.
# --------------------------------------------------------------------------- #


def _password() -> str:
    value = os.environ.get("CARBON_CASCADE_PASSWORD", "")
    if not value:
        try:
            value = str(st.secrets.get("CARBON_CASCADE_PASSWORD", ""))
        except Exception:
            value = ""
    return value


def _token(password: str) -> str:
    return hmac.new(password.encode(), b"carbon-cascade-auth", hashlib.sha256).hexdigest()


def auth_gate() -> bool:
    """True when the dashboard may be shown. Open if no password is configured."""
    password = _password()
    if not password or st.session_state.get("authed"):
        return True
    cookie = _cookie(AUTH_COOKIE)
    if not st.session_state.get("locked") and cookie and hmac.compare_digest(cookie, _token(password)):
        st.session_state["authed"] = True
        return True

    with st.container(key="login_card"):
        st.markdown('<div class="page-head"><div class="page-eyebrow"><b>00</b><i></i><span>restricted</span></div>'
                    '<div class="page-title-row"><h1>Unlock dashboard</h1></div>'
                    '<p>This deployment is protected. Enter the access password to continue.</p></div>',
                    unsafe_allow_html=True)
        locked_out = st.session_state.get("login_fails", 0) >= 5
        with st.form("login_form", border=False):
            entered = st.text_input("Password", type="password", key="login_pw")
            go_btn = st.form_submit_button("Unlock", disabled=locked_out)
        if locked_out:
            error_state("Too many attempts", "Reload the page to try again.")
        elif go_btn:
            if hmac.compare_digest(entered.encode(), password.encode()):
                st.session_state.update(authed=True, locked=False, login_fails=0)
                queue_cookie(AUTH_COOKIE, _token(password), 0.34)
                st.toast("Unlocked", icon=":material/lock_open:")
                st.rerun()
            else:
                st.session_state["login_fails"] = st.session_state.get("login_fails", 0) + 1
                time.sleep(1)
                error_state("Incorrect password", "Check the password and try again.")
    return False


@_dialog("Lock the dashboard?")
def confirm_lock() -> None:
    st.write("You will need the password again to view the data.")
    c1, c2 = st.columns(2)
    if c1.button("Lock", type="primary", key="lock_yes"):
        st.session_state.update(authed=False, locked=True)
        queue_cookie(AUTH_COOKIE, "", -1)
        st.rerun()
    if c2.button("Cancel", key="lock_no"):
        st.rerun()


def databar_extras(carry: dict) -> None:
    """Search, theme toggle, contact and lock buttons for the existing top data bar."""
    search_popover(carry)
    theme_button()
    contact_popover()
    if _password() and st.session_state.get("authed"):
        if st.button("Lock", icon=":material/lock:", key="lock_btn", width="content"):
            confirm_lock()


# --------------------------------------------------------------------------- #
# Dark charts (feature 2)
# --------------------------------------------------------------------------- #

_DARK_MAP = {"#253B37": "#E8EFE9", "#D9E0D7": "#2B3E39", "#66776C": "#A5B9AC",
             "#FFFFFF": "#16231F", "#F5F3EA": "#0F1917", "#DDE8DC": "#2A4540"}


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
  background: var(--ink); color: #F5F3EA; font: 600 12px var(--mono); border-radius: 2px; text-decoration: none; }
.skip-link:focus { left: 12px; outline: 2px solid var(--mist); outline-offset: 2px; }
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
  background: var(--ink); color: #F5F3EA; font: 600 18px var(--mono); text-decoration: none;
  box-shadow: 0 4px 14px rgba(37, 59, 55, .18);
  transition: background-color 160ms var(--ease), transform 160ms var(--ease); }
.to-top:hover { background: var(--secondary); transform: translateY(-2px); }
.to-top:focus-visible { outline: 2px solid var(--mist); outline-offset: 2px; }

/* 6 cookie banner */
.st-key-cookie_banner { position: fixed; left: 16px; bottom: 16px; z-index: 200; width: min(460px, calc(100vw - 32px));
  padding: 14px 16px; border: 1px solid var(--line); border-radius: var(--radius); background: var(--surface);
  box-shadow: 0 18px 44px rgba(37, 59, 55, .18); animation: cc-in 240ms var(--ease) backwards; }
.st-key-cookie_banner p { font-size: 12px; line-height: 18px; margin: 0 0 8px; }

/* 9 login card */
.st-key-login_card { max-width: 440px; margin: 10vh auto 0; padding: 22px 24px; border: 1px solid var(--line);
  border-radius: var(--radius); background: var(--surface); }
.stApp [data-testid="stForm"] { border: 0; padding: 0; }

/* 19 error and 20 success states, reusing the empty-state layout */
.empty-state.is-error { border-left: 2px solid var(--ink); }
.empty-state.is-error .empty-mark { background: var(--ink); color: #F5F3EA; border-color: var(--ink); }
.empty-state.is-success { border-left: 2px solid var(--moss); }
.empty-state.is-success .empty-mark { background: var(--moss); color: #fff; border-color: var(--moss); }
.note.bad::before { content: "Error"; display: inline-block; margin-right: 8px; padding: 0 6px;
  font: 600 9px var(--mono); letter-spacing: .1em; text-transform: uppercase; background: var(--ink); color: #F5F3EA; border-radius: 2px; }
.note.ok { border-left-color: var(--moss); }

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

/* 10 mobile: data bar actions wrap instead of overflowing */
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
    --ink: #253B37; --mist: #8aa; --wash: #f6f6f6; }
  .stApp, main.stMain, [data-testid="stAppViewContainer"], [data-testid="stMain"], section.main
    { height: auto !important; overflow: visible !important; position: static !important; }
  .stApp { background: #fff !important; }
  .site-head, .st-key-databar, .st-key-cookie_banner, .to-top, .skip-link, .mobile-nav,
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
:root { --canvas: #0F1917; --surface: #16231F; --sage: #1F302B; --mist: #BFD4D8; --lavender: #8F88AD;
  --line: #2B3E39; --text: #E8EFE9; --secondary: #A5B9AC; --moss: #829B87; --ink: #2E4843;
  --hairline: rgba(232, 239, 233, .14); --wash: rgba(232, 239, 233, .035); --bad: #E8EFE9; color-scheme: dark; }
.stApp, .stApp [data-testid="stMarkdownContainer"], .stApp [data-testid="stWidgetLabel"] p,
.stApp label, .stApp [data-testid="stCaptionContainer"], .stApp [data-testid="stExpander"] summary,
.stApp [data-testid="stExpander"] p, .stApp [data-testid="stToast"] { color: var(--text); }
.kpi, .kpi-value, .dark-panel, .dark-value, .split-row b, .nav-cta, .brand-mark-frame, .menu-toggle,
.skip-link, .to-top, .empty-state.is-error .empty-mark { color: #F5F3EA; }
.kpi:first-child { background: #3A5A53; }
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
