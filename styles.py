"""Dashboard CSS. Extracted from dashboard.py for maintainability."""

CSS = """
<style>
@import url('https://fonts.googleapis.com/css2?family=Instrument+Sans:ital,wght@0,400..700;1,400..700&family=Instrument+Serif:ital@0;1&family=JetBrains+Mono:wght@400;500;600&display=swap');

/* ============================================================
   Carbon Cascade — command center
   Warm paper, forest ink, one lime signal.
   ============================================================ */

:root {
  /* Reference: carbon-cascade.html dashboard style */
  --paper: #F5F3EC;
  --paper-2: #EFECE2;
  --surface: #FBFAF5;
  --card: #FFFFFF;
  --canvas: #F5F3EC;
  --white: #FFFFFF;

  --ink: #121A16;
  --ink-2: #36443C;
  --text: #121A16;
  --muted: #5F6B63;
  --secondary: #5F6B63;
  --caption: #5F6B63;
  --line: #DFDBD0;
  --line-2: #CFCABD;

  --forest: #123C2D;
  --forest-deep: #0C271E;
  --forest-2: #1A5540;
  --emphasis: #1B6B4A;
  --lime: #C9F26B;
  --lime-wash: #EDF7D2;

  --data-local: #14513B;
  --data-cloud: #9DB9E6;
  --data-other: #D9D3C2;
  --track: #ECE8DE;

  --sky: #3F7FA8;
  --sky-wash: #E8F0F5;
  --terra: #A9502F;
  --terra-wash: #F7E9E2;
  --amber: #B9822B;
  --amber-wash: #F7EFDA;
  --forest-wash: #EDF1E6;
  --sage: #EFF2E6;
  --mist: #DDE7DC;
  --lavender: #E8F0F5;
  --moss: #14513B;
  --local: #14513B;
  --bad: #A9502F;
  --wash: rgba(18, 60, 45, .04);

  --glow: rgba(201, 242, 107, .18);
  --glow-2: rgba(20, 81, 59, .05);
  --card-shadow: 0 1px 2px rgba(18, 26, 22, .03), 0 18px 40px -24px rgba(18, 26, 22, .25);
  --overlay: rgba(10, 18, 15, .42);

  --sans: 'Instrument Sans', ui-sans-serif, -apple-system, BlinkMacSystemFont, 'Segoe UI', sans-serif;
  --serif: 'Instrument Serif', Georgia, 'Times New Roman', serif;
  --mono: 'JetBrains Mono', ui-monospace, SFMono-Regular, Menlo, monospace;

  --fs-micro: 11px;
  --fs-small: 12.5px;
  --fs-body: 14.5px;
  --fs-lede: 16px;
  --fs-title: 17px;
  --fs-card-title: 26px;
  --fs-value: 32px;
  --fs-display: 44px;

  --radius: 12px;
  --radius-sm: 10px;
  --ease: cubic-bezier(.22, 1, .36, 1);
  --head-actions-width: 232px;
}

/* Base ------------------------------------------------------- */
html { color-scheme: light; scroll-padding-top: 96px; scroll-behavior: smooth; }
html, body { overflow-x: hidden; }
.stApp, .stApp *, .stApp *::before, .stApp *::after { box-sizing: border-box; }
.stApp {
  background:
    radial-gradient(900px 480px at 82% -10%, var(--glow), transparent 65%),
    radial-gradient(700px 520px at -5% 30%, var(--glow-2), transparent 70%),
    var(--paper);
  background-repeat: no-repeat;
  color: var(--text);
  font-family: var(--sans);
  font-size: var(--fs-body);
  -webkit-font-smoothing: antialiased;
  text-rendering: optimizeLegibility;
}
.stApp p, .stApp label, .stApp input, .stApp textarea, .stApp button,
.stApp select, .stApp li, .stApp a,
.stApp h1, .stApp h2, .stApp h3, .stApp h4, .stApp h5, .stApp h6 { font-family: var(--sans); }
.stApp p { line-height: 1.6; }
.stApp :is(h1, h2, h3, h4) { color: var(--ink); letter-spacing: -.025em; }
.stApp a { color: var(--forest); }
.stApp :is(code, pre, kbd, .kpi-label, .kpi-value, .kpi-delta, .tag,
  .stage .row b, .page-meta, .page-eyebrow, .db-chip, .head-status,
  .nav-item i, .share-row b, .lead-label, .lead-value, .lead-sub,
  .panel-note, .chart-axis, .legend, .dark-value, .dark-copy,
  .split-row, .flow-step, .micro, .step-num, .route-count,
  .metric-value, .metric-foot, .status-item, .status-note,
  .chart-badge, .axis-text, .donut-label, .journey-row,
  .brand-sub, .brand-meta, .databar-label, .ph-stat .micro) {
  font-family: var(--mono);
  font-variant-numeric: tabular-nums;
  font-feature-settings: "liga" 0, "calt" 0;
  font-variant-ligatures: none;
}
/* Prevent glyph/ligature rendering artifacts in Chromium */
.stApp, .stApp * {
  font-feature-settings: "liga" 0, "calt" 0;
  font-variant-ligatures: none;
}
::selection { background: var(--lime); color: var(--forest-deep); }
.stApp :is(button, a, input, select, textarea):focus-visible {
  outline: 2px solid var(--forest-2); outline-offset: 3px; border-radius: 6px;
}

/* Streamlit chrome ------------------------------------------ */
[data-testid="stHeader"], [data-testid="stToolbar"], [data-testid="stDecoration"],
[data-testid="stStatusWidget"], [data-testid="stSidebar"],
[data-testid="stSidebarCollapsedControl"], [data-testid="stBottomBlockContainer"],
.stAppHeader, [data-testid="stAppDeployButton"], footer { display: none !important; }
[data-testid="stAppViewContainer"], [data-testid="stMain"] { background: var(--canvas); }
[data-testid="stMainBlockContainer"] {
  max-width: 1360px;
  margin: 0 auto;
  padding: 0 clamp(20px, 3.4vw, 56px) 0;
  background: var(--canvas);
}
.stApp [data-testid="stVerticalBlock"] { gap: 1rem; }
.stApp [data-testid="stHtml"] { margin: 0; }
.stApp [data-testid="stMarkdownContainer"] > :first-child { margin-top: 0; }
.stApp [data-testid="stCaptionContainer"] { opacity: 1; }
.stApp [data-testid="stCaptionContainer"] p { color: var(--muted); font-size: 12px; line-height: 1.5; }

/* Top rail --------------------------------------------------- */
.stApp .st-key-sitehead { position: sticky; top: 0; z-index: 100; background: var(--canvas); }
.site-head { position: relative; background: var(--canvas); }
.header-main {
  display: flex; align-items: center; gap: 18px;
  min-height: 66px; padding: 0;
}
.brand { display: inline-flex; align-items: center; gap: 11px; min-width: 0; color: var(--ink); text-decoration: none; }
.brand:hover { color: var(--ink); }
.brand-mark-frame {
  position: relative; width: 32px; height: 32px; flex: 0 0 32px;
  display: inline-flex; align-items: center; justify-content: center;
  border-radius: 8px; background: var(--forest); color: var(--paper);
  font: 600 11px/1 var(--mono); letter-spacing: -.02em;
  transition: transform 200ms var(--ease), background-color 200ms var(--ease);
}
.brand-mark-frame i {
  position: absolute; right: -3px; bottom: -3px;
  width: 10px; height: 10px; border-radius: 50%;
  background: var(--lime); border: 2px solid var(--canvas);
}
.brand:hover .brand-mark-frame { transform: translateY(-1px); background: var(--forest-2); }
.brand-copy { min-width: 0; }
.brand-title { display: block; font-size: 11.5px; font-weight: 600; line-height: 1.15;
  letter-spacing: .13em; text-transform: uppercase; color: var(--ink); }
.brand-sub { display: block; margin-top: 3px; color: var(--muted);
  font: 400 9px/1 var(--mono); letter-spacing: .15em; text-transform: uppercase; }

.head-action-slot { margin-left: auto; width: var(--head-actions-width); height: 38px; flex: 0 0 var(--head-actions-width); }
.st-key-sitehead .st-key-headactions {
  position: absolute; top: 14px; right: 0; z-index: 120;
  display: flex; align-items: center; justify-content: flex-end; gap: 8px;
  width: var(--head-actions-width) !important; height: 38px; pointer-events: none;
}
.st-key-headactions > div, .st-key-headactions > div > div { flex: 0 0 auto !important; width: auto !important; pointer-events: auto; }
.st-key-headactions button, .st-key-headactions [data-testid="stButton"] button {
  display: inline-flex !important; align-items: center; gap: 8px;
  height: 36px !important; min-height: 36px !important; padding: 0 12px !important;
  border-radius: 8px !important; font-size: 12px; font-weight: 500; box-shadow: none;
  transition: background-color .18s ease, border-color .18s ease, color .18s ease, transform .18s ease;
}
.st-key-navtools button {
  border: 1px solid var(--ink) !important; background: var(--ink) !important; color: var(--paper) !important;
}
.st-key-navtools button:hover {
  background: var(--forest) !important; border-color: var(--forest) !important; color: var(--paper) !important; transform: translateY(-1px);
}
.st-key-headactions button p { color: inherit !important; font-size: inherit; font-weight: 500; margin: 0; }
.st-key-headactions [data-testid="stIconMaterial"] { font-size: 15px; opacity: .9; }

.nav-row { display: flex; align-items: center; gap: 18px; min-height: 46px; border-top: 1px solid var(--line); }
.nav, .main-nav {
  display: flex; align-items: center; gap: 2px; min-width: 0;
  overflow: visible; margin-left: -11px;
}
.mobile-panel .nav { overflow-x: auto; scrollbar-width: none; }
.mobile-panel .nav::-webkit-scrollbar { display: none; }
.nav-item {
  position: relative; display: inline-flex; align-items: center;
  height: 46px; padding: 0 11px;
  color: var(--muted); font-size: 12.5px; font-weight: 500; line-height: 1.2;
  white-space: nowrap; text-decoration: none; transition: color .18s ease;
}
.nav-item i { display: none; }
.nav-item::after {
  content: ""; position: absolute; left: 11px; right: 11px; bottom: -1px; height: 2px;
  border-radius: 2px 2px 0 0; background: var(--ink);
  transform: scaleX(0); transform-origin: left; transition: transform 200ms var(--ease);
}
.nav-item:hover { color: var(--ink); }
.nav-item.is-active { color: var(--ink); font-weight: 600; }
.nav-item.is-active::after { transform: scaleX(1); }
.nav-item:focus-visible { outline-offset: -2px; }

.nav-proof { position: relative; display: inline-flex; }
.nav-proof > summary {
  position: relative; display: inline-flex; align-items: center; gap: 5px;
  height: 46px; padding: 0 11px; list-style: none; cursor: pointer;
  color: var(--muted); font-size: 12.5px; font-weight: 500; line-height: 1.2;
  white-space: nowrap;
}
.nav-proof > summary::-webkit-details-marker, .nav-proof > summary::marker { display: none; content: ""; }
.nav-proof > summary svg { width: 11px; height: 11px; transition: transform .2s var(--ease); }
.nav-proof[open] > summary svg { transform: rotate(180deg); }
.nav-proof > summary::after {
  content: ""; position: absolute; left: 11px; right: 11px; bottom: -1px; height: 2px;
  border-radius: 2px 2px 0 0; background: var(--ink);
  transform: scaleX(0); transform-origin: left; transition: transform 200ms var(--ease);
}
.nav-proof:hover > summary { color: var(--ink); }
.nav-proof.is-active > summary { color: var(--ink); font-weight: 600; }
.nav-proof.is-active > summary::after { transform: scaleX(1); }
.proof-panel {
  position: absolute; top: calc(100% + 1px); left: 0; z-index: 120;
  min-width: 214px; padding: 7px; border: 1px solid var(--line); border-radius: 11px;
  background: var(--card); box-shadow: 0 22px 48px -18px rgba(18, 26, 22, .32);
  animation: cc-in 160ms var(--ease) backwards;
}
.proof-panel nav { display: grid; gap: 1px; }
.proof-panel .nav-item { height: auto; min-height: 36px; padding: 8px 10px; border-radius: 7px; font-size: 12px; }
.proof-panel .nav-item::after { display: none; }
.proof-panel .nav-item.is-active { background: var(--sage); color: var(--ink); }
.mobile-panel .nav-proof { display: none; }

.mobile-nav { display: none; }
.menu-toggle {
  display: inline-flex; align-items: center; gap: 9px; min-height: 36px; padding: 8px 12px;
  border: 1px solid var(--line); border-radius: 8px; background: transparent;
  color: var(--ink-2); font: 500 12px var(--sans); cursor: pointer; list-style: none;
}
.menu-toggle::-webkit-details-marker { display: none; }
.menu-toggle::marker { content: ""; }
.menu-label::after { content: "Menu"; }
.mobile-nav[open] .menu-label::after { content: "Close"; }
.menu-icon { display: grid; gap: 3px; width: 13px; flex: 0 0 13px; }
.menu-icon span { display: block; height: 1px; background: currentColor; transition: transform .18s var(--ease), opacity .18s var(--ease); }
.mobile-nav[open] .menu-icon span:nth-child(1) { transform: translateY(4px) rotate(45deg); }
.mobile-nav[open] .menu-icon span:nth-child(2) { opacity: 0; }
.mobile-nav[open] .menu-icon span:nth-child(3) { transform: translateY(-4px) rotate(-45deg); }
.mobile-panel {
  position: absolute; top: calc(100% + 1px); left: 0; right: 0; z-index: 110;
  padding: 10px; border: 1px solid var(--line); border-radius: 14px;
  background: var(--card); box-shadow: 0 24px 50px -18px rgba(18, 26, 22, .35);
  animation: cc-in 180ms var(--ease) backwards;
}
.mobile-panel .nav { display: grid; grid-template-columns: 1fr; width: 100%; gap: 1px; overflow: visible; margin-left: 0; }
.mobile-panel .nav-item { width: 100%; height: auto; min-height: 44px; padding: 10px 12px; font-size: 13px; }
.mobile-panel .nav-item::after { display: none; }
.mobile-panel .nav-item.is-active { background: var(--sage); border-radius: 8px; }

/* Utility bar ------------------------------------------------ */
.st-key-databar {
  display: flex; align-items: center; justify-content: flex-end; gap: 10px; min-height: 44px;
  padding: 6px 0; border-bottom: 1px solid color-mix(in srgb, var(--line) 72%, transparent);
}
.st-key-databar > div { flex: 0 0 auto !important; width: auto !important; }
.st-key-databar > div:has(.databar-spacer) { flex: 1 1 auto !important; min-width: 0; }
.databar-spacer { flex: 1 1 auto !important; min-width: 0; }
.st-key-databar button, .st-key-databar [data-testid="stButton"] button,
.st-key-databar [data-testid="stBaseButton-secondary"] {
  min-height: 32px; border-radius: 999px; border: 1px solid var(--line);
  background: var(--card); color: var(--ink); font-size: 11.5px; font-weight: 600;
  box-shadow: none;
}
.st-key-databar button:hover, .st-key-databar [data-testid="stButton"] button:hover,
.st-key-databar [data-testid="stBaseButton-secondary"]:hover {
  background: var(--surface); border-color: var(--line-2); color: var(--ink);
}
.st-key-databar button p, .st-key-databar [data-testid="stButton"] button p,
.st-key-databar [data-testid="stBaseButton-secondary"] p { color: var(--ink); font-weight: 600; }
.st-key-databar [data-testid="stLinkButton"] a {
  display: inline-flex; align-items: center; min-height: 32px; padding: 0 12px;
  border: 1px solid var(--line); border-radius: 999px; background: var(--card);
  color: var(--ink) !important; font-size: 11.5px; text-decoration: none !important;
}

.evidence-bar { display: flex; flex-wrap: wrap; align-items: center; gap: 8px; margin: 12px 0 0; }
.evidence-chip {
  display: inline-flex; align-items: center; gap: 6px; padding: 6px 10px;
  border: 1px solid var(--line); border-radius: 999px; background: var(--card);
  font: 500 10px/1.2 var(--mono); color: var(--muted); white-space: nowrap;
}
.evidence-chip b { color: var(--ink); font-weight: 600; }
.evidence-chip i { width: 5px; height: 5px; border-radius: 50%; background: var(--emphasis); }
.evidence-chip.warn { border-color: rgba(185, 130, 43, .45); background: var(--amber-wash); color: var(--ink-2); }
.evidence-chip.warn i { background: var(--amber); }
.evidence-note { margin-left: auto; font: 400 10px/1.3 var(--mono); color: var(--muted); }

.decision-receipt { margin: 16px 0 4px; padding: 18px 20px; border: 1px solid var(--line);
  border-radius: 14px; background: var(--card); }
.decision-head { display: flex; align-items: baseline; justify-content: space-between; gap: 12px; }
.decision-head .micro { color: var(--emphasis); }
.decision-head b { font: 500 11px/1.2 var(--mono); color: var(--ink-2); }
.decision-flow { display: grid; grid-template-columns: repeat(6, minmax(0, 1fr)); gap: 10px; margin-top: 14px; }
.decision-step { position: relative; min-width: 0; padding: 10px 9px; border: 1px solid var(--line);
  border-radius: 9px; background: var(--surface); }
.decision-step + .decision-step::before { content: "→"; position: absolute; left: -9px; top: 50%;
  transform: translateY(-50%); color: var(--emphasis); font: 600 12px/1 var(--mono); }
.decision-step span { display: block; font: 500 9px/1.2 var(--mono); letter-spacing: .04em;
  text-transform: uppercase; color: var(--muted); }
.decision-step b { display: block; margin-top: 6px; font-size: 12px; font-weight: 600; color: var(--ink);
  overflow-wrap: anywhere; }
.decision-step small { display: block; margin-top: 4px; font: 400 9px/1.35 var(--mono);
  color: var(--muted); overflow-wrap: anywhere; }
.decision-foot { display: grid; grid-template-columns: minmax(0, 1.5fr) minmax(0, 1fr); gap: 16px;
  margin-top: 12px; padding-top: 12px; border-top: 1px solid var(--line);
  font: 400 10px/1.5 var(--mono); color: var(--muted); overflow-wrap: anywhere; }
.decision-foot b { color: var(--ink-2); font-weight: 600; }
.st-key-receipt_download { margin: -6px 0 10px; }

.classify-result { display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between;
  gap: 10px; margin-top: 10px; padding: 11px 13px; border: 1px solid var(--line);
  border-radius: 9px; background: var(--surface); font: 400 11px/1.45 var(--mono); color: var(--muted); }
.classify-result b { color: var(--ink); font-weight: 600; }
.classify-result small { font-size: 9px; color: var(--muted); }

.race-progress { display: flex; flex-wrap: wrap; gap: 8px; margin: 14px 0 4px; }
.race-step { display: inline-flex; align-items: center; gap: 8px; padding: 7px 10px;
  border: 1px solid var(--line); border-radius: 999px; background: var(--card);
  font: 500 10px/1.2 var(--mono); color: var(--muted); }
.race-step i { display: inline-flex; align-items: center; justify-content: center; width: 16px; height: 16px;
  border-radius: 50%; background: var(--line); color: var(--paper); font-style: normal; font-size: 10px; }
.race-step b { color: var(--ink-2); font-weight: 600; }
.race-step.is-running i { background: var(--data-cloud); }
.race-step.is-done i { background: var(--data-local); }
.race-step.is-timeout, .race-step.is-error { border-color: rgba(185, 130, 43, .45); background: var(--amber-wash); }
.race-step.is-timeout i, .race-step.is-error i { background: var(--amber); }

.race-panel,
.st-key-race_playground,
.st-key-race_judge {
  margin: 18px 0 24px; padding: 20px;
  border: 1px solid color-mix(in srgb, var(--lime) 48%, var(--line));
  border-radius: 16px;
  background: linear-gradient(180deg, color-mix(in srgb, var(--lime) 10%, var(--card)), var(--card));
}
.race-head { display: flex; align-items: flex-start; justify-content: space-between; gap: 16px; }
.race-head .micro { color: var(--forest-2); }
.race-head h3 { margin: 7px 0 0; font-size: 19px; letter-spacing: -.025em; color: var(--ink); }
.race-head p { margin: 6px 0 0; max-width: 64ch; font-size: 12px; line-height: 1.55; color: var(--muted); }
.race-badge { flex: 0 0 auto; padding: 5px 9px; border: 1px solid var(--line); border-radius: 4px; font: 500 10px/1 var(--mono); letter-spacing: .08em; text-transform: uppercase; color: var(--muted); }
.race-grid { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 14px; margin-top: 16px; }
.race-card { min-width: 0; padding: 16px; border: 1px solid var(--line); border-radius: 12px; background: var(--card); }
.race-card.local { border-top: 3px solid var(--data-local); }
.race-card.cloud { border-top: 3px solid var(--data-cloud); }
.race-name { display: flex; align-items: baseline; justify-content: space-between; gap: 10px; }
.race-name b { font-size: 13px; font-weight: 600; color: var(--ink); }
.race-name span { font: 500 10px/1 var(--mono); color: var(--muted); }
.race-hero { margin: 14px 0 12px; font: 600 clamp(22px, 2.4vw, 30px)/1.05 var(--mono); letter-spacing: -.04em; color: var(--ink); }
.race-hero small { margin-left: 6px; font: 400 11px/1 var(--mono); letter-spacing: 0; color: var(--muted); }
.race-rows { display: grid; gap: 7px; }
.race-row { display: flex; align-items: baseline; justify-content: space-between; gap: 12px; font: 400 11px/1.3 var(--mono); color: var(--muted); }
.race-row b { color: var(--ink-2); font-weight: 500; text-align: right; }
.race-verdict { margin-top: 14px; padding: 12px 14px; border: 1px solid var(--line); border-radius: 10px; background: var(--surface); font-size: 12px; line-height: 1.5; color: var(--ink-2); }
.race-verdict b { color: var(--emphasis); }
.race-caveat { margin: 10px 0 0; font: 400 10px/1.5 var(--mono); color: var(--muted); }
.race-empty { margin-top: 14px; padding: 14px; border: 1px dashed var(--line-2); border-radius: 10px; color: var(--muted); font-size: 12px; line-height: 1.5; }
.race-replay { margin-top: 14px; padding: 9px 12px; border: 1px solid var(--line); border-radius: 9px;
  background: var(--surface); color: var(--muted); font: 400 10px/1.5 var(--mono); }
.race-replay b { color: var(--ink-2); font-weight: 600; }

/* Live/static provenance + benchmark evidence -------------------------------- */
.status-tag { display: inline-block; margin-left: 6px; padding: 2px 6px; border-radius: 999px;
  border: 1px solid var(--line); font: 500 9px/1 var(--mono); letter-spacing: .08em; color: var(--muted); }
.status-tag.is-live { color: var(--emphasis); border-color: color-mix(in srgb, var(--emphasis) 45%, var(--line));
  background: color-mix(in srgb, var(--emphasis) 10%, transparent); }
.est-badge { display: inline-block; padding: 2px 6px; border-radius: 4px;
  border: 1px solid color-mix(in srgb, var(--amber) 55%, var(--line));
  background: color-mix(in srgb, var(--amber) 14%, transparent); color: var(--amber);
  font: 600 9px/1 var(--mono); letter-spacing: .08em; }
.race-delta { margin-top: 12px; padding: 12px 14px; border: 1px solid color-mix(in srgb, var(--amber) 38%, var(--line));
  border-radius: 10px; background: var(--amber-wash); color: var(--ink-2); font-size: 12px; line-height: 1.55; }
.race-delta small { display: block; margin-top: 6px; color: var(--muted); font-size: 10.5px; }
.evidence-band { margin: 8px 0 22px; padding: 20px; border: 1px solid var(--line);
  border-radius: 16px; background: var(--card); }
.evidence-head .micro { color: var(--emphasis); }
.evidence-head h3 { margin: 6px 0 0; font-size: 20px; letter-spacing: -.03em; color: var(--ink); }
.evidence-head p { margin: 6px 0 0; max-width: 80ch; font-size: 12px; line-height: 1.55; color: var(--muted); }
.evidence-grid { display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 10px; margin-top: 16px; }
.evidence-card { min-width: 0; padding: 14px; border: 1px solid var(--line); border-radius: 10px;
  background: var(--surface); }
.evidence-card span { display: block; font: 500 9.5px/1 var(--mono); letter-spacing: .08em;
  text-transform: uppercase; color: var(--muted); }
.evidence-card b { display: block; margin-top: 8px; font: 600 clamp(14px, 1.5vw, 20px)/1.2 var(--mono);
  letter-spacing: -.03em; color: var(--ink); overflow-wrap: anywhere; }
.evidence-card small { display: block; margin-top: 6px; font-size: 10px; color: var(--muted); }
.bench-table { width: 100%; margin-top: 14px; border-collapse: collapse;
  font: 400 11px/1.4 var(--mono); color: var(--ink-2); }
.bench-table th { text-align: left; padding: 7px 8px; border-bottom: 1px solid var(--line);
  color: var(--muted); font-weight: 500; text-transform: uppercase; letter-spacing: .06em; font-size: 9.5px; }
.bench-table td { padding: 7px 8px; border-bottom: 1px solid var(--line-2); }
.bench-table td:nth-child(2) { text-align: right; }
.evidence-grid-note { margin-top: 10px; font: 400 10px/1.5 var(--mono); color: var(--muted); }
.evidence-delta { margin-top: 12px; padding: 12px 14px; border-radius: 10px;
  border: 1px solid color-mix(in srgb, var(--amber) 38%, var(--line));
  background: var(--amber-wash); font-size: 12px; line-height: 1.55; color: var(--ink-2); }
.evidence-delta small { display: block; margin-top: 6px; color: var(--muted); font-size: 10.5px; }
@media (max-width: 980px) { .evidence-grid { grid-template-columns: 1fr 1fr; } }
@media (max-width: 560px) { .evidence-grid { grid-template-columns: 1fr; } .bench-table { font-size: 10px; } }

.judge-screen { display: grid; gap: 18px; margin: 18px 0 26px; }
.judge-lead { padding: 28px; border: 1px solid var(--line); border-radius: 18px; background: linear-gradient(135deg, var(--forest-deep), var(--forest) 60%, var(--forest-2)); color: #F4F8F5; }
.judge-lead .micro { color: var(--lime); }
.judge-lead h2 {
  position: relative; z-index: 0; display: block; width: fit-content; isolation: isolate;
  margin: 12px 0 10px; max-width: min(22ch, 100%); padding: 0;
  font-size: clamp(28px, 3.4vw, 44px); line-height: 1.04; font-weight: 600;
  letter-spacing: -.04em; color: #F4F8F5;
}
.judge-lead h2::before { display: none; }
.judge-lead p { margin: 0; max-width: 76ch; font-size: 14px; line-height: 1.65; color: #C8D8CE; }
.judge-flow { display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 12px; }
.judge-flow > div { padding: 16px; border: 1px solid var(--line); border-radius: 12px; background: var(--card); }
.judge-flow .micro { color: var(--emphasis); }
.judge-flow b { display: block; margin-top: 8px; font-size: 13px; font-weight: 600; color: var(--ink); }
.judge-flow p { margin: 5px 0 0; font-size: 11px; line-height: 1.5; color: var(--muted); }
.judge-method { padding: 18px 20px; border: 1px solid var(--line); border-radius: 12px; background: var(--surface); }
.judge-method .micro { color: var(--emphasis); }
.judge-method ul { margin: 10px 0 0; padding-left: 18px; color: var(--ink-2); font-size: 12px; line-height: 1.7; }
.judge-links { display: flex; flex-wrap: wrap; gap: 8px; }
.judge-links a {
  display: inline-flex; align-items: center; min-height: 34px; padding: 0 12px;
  border: 1px solid var(--line); border-radius: 999px; background: var(--card);
  color: var(--ink); font-size: 11.5px; font-weight: 600; text-decoration: none;
}
.judge-links a:hover { border-color: var(--emphasis); background: var(--sage); }
.judge-links a.primary { background: var(--ink); color: var(--paper); border-color: var(--ink); }

/* Overlays --------------------------------------------------- */
[data-testid="stPopover"] { border: 1px solid var(--line) !important;
  background: var(--card) !important; border-radius: 14px !important;
  box-shadow: 0 26px 60px -24px rgba(18, 26, 22, .4) !important; }
[data-testid="stPopover"] [data-testid="stTextInputRootElement"],
[data-testid="stPopover"] [data-testid="stNumberInputContainer"] {
  border: 1px solid var(--line); border-radius: 9px; background: var(--surface); }
[data-testid="stPopover"] [data-testid="stTextInputField"] input,
[data-testid="stPopover"] [data-testid="stNumberInputField"] { color: var(--ink); }
[data-testid="stWidgetLabel"] p { color: var(--ink); font-size: 12.5px; }

/* Hero ------------------------------------------------------- */
.hero { padding: 32px 0 0; }
.hero-grid {
  display: grid;
  grid-template-columns: minmax(0, 1.08fr) minmax(0, .92fr);
  gap: clamp(32px, 5vw, 72px);
  align-items: center;
}
.hero-copy { min-width: 0; }
.micro {
  font: 500 12px/1.2 var(--mono);
  letter-spacing: .14em;
  text-transform: uppercase;
  color: var(--muted);
}
.kicker, .eyebrow { display: flex; align-items: center; gap: 9px; margin: 0 0 22px; }
.pulse {
  position: relative; width: 6px; height: 6px; border-radius: 50%;
  background: var(--emphasis); flex: 0 0 6px;
}
.pulse::after {
  content: ""; position: absolute; inset: -4px; border-radius: 50%;
  border: 1px solid var(--emphasis); opacity: .5;
  animation: pulse 2.4s ease-out infinite;
}
@keyframes pulse {
  0% { transform: scale(.55); opacity: .55; }
  70% { transform: scale(1.5); opacity: 0; }
  100% { opacity: 0; }
}

.hero-title, .hero h1 {
  max-width: 13em; margin: 0;
  font-size: clamp(42px, 5.1vw, 66px);
  line-height: .98;
  font-weight: 600;
  letter-spacing: -.045em;
  text-wrap: balance;
  color: var(--ink);
}
.hero-title em, .hero h1 em {
  font-family: var(--serif);
  font-style: italic; font-weight: 400;
  font-size: 1.05em; letter-spacing: -.015em;
  color: var(--emphasis);
}
.hero-lede, .lede {
  max-width: 48ch; margin-top: 26px;
  font-size: 16px; line-height: 1.65;
  color: var(--ink-2);
}
.hero-actions { display: flex; flex-wrap: wrap; gap: 10px; margin-top: 32px; }
.btn {
  display: inline-flex; align-items: center; justify-content: center; gap: 9px;
  height: 46px; padding: 0 20px;
  border: 1px solid transparent; border-radius: 999px;
  font-size: 13.5px; font-weight: 600; text-decoration: none;
  transition: background-color .2s ease, color .2s ease, border-color .2s ease, transform .2s ease;
}
.btn svg { width: 14px; height: 14px; transition: transform .2s var(--ease); }
.btn.primary { background: var(--ink); color: var(--paper); }
.btn.primary:hover { background: var(--forest); color: var(--paper); transform: translateY(-1px); }
.btn.primary:hover svg { transform: translateX(3px); }
.btn.ghost { border-color: var(--line-2); color: var(--ink); }
.btn.ghost:hover { border-color: var(--ink); background: var(--surface); color: var(--ink); }
.hero-note {
  margin-top: 20px;
  font: 400 10.5px/1.6 var(--mono);
  color: var(--muted);
}
.hero-note b { font-weight: 500; color: var(--ink-2); }
/* The hero renders through st.markdown so real <svg> survives; these restore
   the card/hero typography that Streamlit's markdown <p> defaults would win. */
.stMarkdown .hero .kicker { font-size: 12px; line-height: 1.6; }
.stMarkdown .hero .hero-lede { margin-top: 26px; font-size: 16px; line-height: 1.6; }
.stMarkdown .hero .hero-note { margin-top: 20px; font-size: 10.5px; line-height: 1.6; }
.stMarkdown .hero .step p { margin-top: 4px; max-width: 34ch; font-size: 12px; line-height: 1.5; }

/* Route card ------------------------------------------------ */
.route-card {
  background: var(--card);
  border: 1px solid var(--line);
  border-radius: 16px;
  padding: 16px;
  box-shadow: var(--card-shadow);
  overflow: hidden;
}
.route-head {
  display: flex; align-items: center; justify-content: space-between;
  gap: 12px; padding: 3px 4px 8px;
}
.route-count {
  display: inline-flex; align-items: center; gap: 6px;
  font: 500 9.5px/1 var(--mono); color: var(--muted);
}
.route-count i { width: 5px; height: 5px; border-radius: 50%; background: var(--emphasis); }
.route-svg { width: 100%; height: auto; }

.grid-dot { fill: var(--ink); opacity: .15; }
.node-fill { fill: var(--card); stroke: var(--line-2); stroke-width: 1; }
.node-dark { fill: var(--forest); }
.node-title { font-family: var(--mono); font-size: 12px; letter-spacing: .13em; fill: var(--muted); }
.node-name { font-family: var(--sans); font-size: 13px; font-weight: 600; fill: var(--ink); }
.node-meta { font-family: var(--mono); font-size: 8.5px; fill: var(--muted); }
.router-label { font-family: var(--mono); font-size: 19px; font-weight: 600; fill: var(--paper); letter-spacing: .03em; }
.router-sub { font-family: var(--mono); font-size: 10px; letter-spacing: .18em; fill: var(--paper); opacity: .62; }
.flow { fill: none; stroke: var(--line-2); stroke-width: 1.2; }
.flow-dash {
  fill: none; stroke: var(--emphasis); stroke-width: 1.4;
  stroke-dasharray: 3 7; opacity: .85;
  animation: flow 1.8s linear infinite;
}
@keyframes flow { to { stroke-dashoffset: -20; } }
.path-label { font-family: var(--mono); font-size: 10px; letter-spacing: .14em; fill: var(--muted); }
.end-local { fill: var(--data-local); }
.end-cloud { fill: var(--data-cloud); }

.route-foot {
  display: grid; grid-template-columns: auto 1fr auto;
  gap: 12px; align-items: center;
  margin-top: 4px; padding: 13px 4px 2px;
  border-top: 1px solid var(--line);
}
.route-foot b {
  font: 500 11px/1 var(--mono);
  font-variant-numeric: tabular-nums;
}
.mini-track { height: 4px; border-radius: 2px; background: var(--track); overflow: hidden; }
.mini-track i { display: block; height: 100%; background: var(--data-local); border-radius: 2px; }

/* Steps ------------------------------------------------------ */
.steps {
  display: grid; grid-template-columns: repeat(3, minmax(0, 1fr));
  margin-top: 56px; padding: 24px 0 26px;
  border-top: 1px solid var(--line);
}
.step {
  display: grid; grid-template-columns: 30px minmax(0, 1fr);
  gap: 12px; padding: 0 28px;
  border-left: 1px solid var(--line);
}
.step:first-child { padding-left: 0; border-left: 0; }
.step-num {
  padding-top: 3px;
  font: 500 9.5px/1 var(--mono);
  letter-spacing: .1em; color: var(--muted);
}
.step b { font-size: 13px; font-weight: 600; letter-spacing: -.01em; }
.step p { margin-top: 4px; max-width: 34ch; font-size: 12px; line-height: 1.5; color: var(--muted); }

/* Metrics ---------------------------------------------------- */
.metrics {
  display: grid;
  grid-template-columns: 1.45fr repeat(4, minmax(0, 1fr));
  border-top: 1px solid var(--line);
  border-bottom: 1px solid var(--line);
}
.metric { min-width: 0; padding: 26px 24px 28px; border-left: 1px solid var(--line); }
.metric:first-child { padding-left: 0; border-left: 0; }
.metric .micro { display: block; margin-bottom: 14px; }
.metric-value {
  font-size: 34px; font-weight: 600; line-height: 1;
  letter-spacing: -.04em;
  font-variant-numeric: tabular-nums; white-space: nowrap; color: var(--ink);
}
.metric.lead .metric-value { font-size: 58px; letter-spacing: -.05em; }
.metric-value .unit { margin-left: 3px; font-size: .42em; font-weight: 500; letter-spacing: 0; color: var(--muted); }
.metric-value.na { color: var(--muted); font-size: 30px; }
.metric-foot { display: flex; align-items: center; flex-wrap: wrap; gap: 7px; margin-top: 10px; font-size: 12px; line-height: 1.4; color: var(--muted); }
.delta { display: inline-flex; align-items: center; padding: 2px 6px; border-radius: 4px; background: var(--lime-wash); color: var(--forest); font: 600 9.5px/1.5 var(--mono); }
.spark { display: flex; height: 4px; margin-top: 18px; border-radius: 2px; background: var(--track); overflow: hidden; }
.spark i { display: block; height: 100%; }
.spark .local { background: var(--data-local); }
.spark .cloud { background: var(--data-cloud); }

.telemetry { padding: 56px 0 0; scroll-margin-top: 96px; }
.telemetry-head { display: flex; align-items: flex-end; justify-content: space-between; gap: 24px; margin-bottom: 26px; }
.telemetry-head .micro { display: block; margin-bottom: 10px; }
.telemetry-head h2 { margin: 0; font-size: clamp(24px, 2.5vw, 32px); line-height: 1.1; font-weight: 600; letter-spacing: -.035em; text-wrap: balance; color: var(--ink); }
.telemetry-head p { max-width: 58ch; margin-top: 10px; font-size: 13px; line-height: 1.55; color: var(--muted); }
.telemetry-meta { flex: 0 0 auto; font: 400 10px/1.7 var(--mono); color: var(--muted); text-align: right; }
.meta-dot { display: inline-block; width: 5px; height: 5px; margin-right: 6px; border-radius: 50%; background: var(--emphasis); vertical-align: 1px; }

.charts-grid { display: grid; grid-template-columns: repeat(12, minmax(0, 1fr)); gap: 16px; }
.chart-card { display: flex; flex-direction: column; min-width: 0; padding: 20px 20px 18px; background: var(--card); border: 1px solid var(--line); border-radius: var(--radius); transition: border-color .2s ease; }
.chart-card:hover { border-color: var(--line-2); }
.span-5 { grid-column: span 5; } .span-4 { grid-column: span 4; } .span-3 { grid-column: span 3; }
.chart-head { display: flex; align-items: flex-start; justify-content: space-between; gap: 12px; margin-bottom: 16px; }
.chart-head h3, .chart-head .card-title { margin: 0; font-size: 14px; font-weight: 600; letter-spacing: -.012em; color: var(--ink); }
.chart-head p { margin: 4px 0 0; font-size: 11px; color: var(--muted); }
.chart-badge { flex: 0 0 auto; padding: 4px 8px; border: 1px solid var(--line); border-radius: 4px; font: 500 12px/1.3 var(--mono); letter-spacing: .1em; text-transform: uppercase; color: var(--muted); white-space: nowrap; }
.chart-svg { width: 100%; height: auto; overflow: visible; }
.axis-text { font-family: var(--mono); font-size: 12px; fill: var(--muted); }
.grid-line { stroke: var(--line); stroke-width: 1; stroke-dasharray: 2 4; }
.baseline { stroke: var(--line-2); stroke-width: 1; }
.bar-local { fill: var(--data-local); background: var(--data-local); }
.bar-cloud { fill: var(--data-cloud); background: var(--data-cloud); }
.bar-baseline { fill: var(--terra); background: var(--terra); }
.bar-cascade { fill: var(--emphasis); background: var(--emphasis); }
.bar-pass { fill: var(--emphasis); background: var(--emphasis); }
.bar-fail { fill: var(--terra); background: var(--terra); }
.bar-unrated { fill: var(--line-2); background: var(--line-2); }
.bar-total { font-family: var(--mono); font-size: 9px; font-weight: 500; fill: var(--ink-2); }
.chart-svg rect[class*="bar-"] {
  transform-box: fill-box; transform-origin: 50% 100%;
  animation: grow .9s var(--ease) both;
}
@keyframes grow { from { transform: scaleY(0); } to { transform: scaleY(1); } }

.legend { display: flex; flex-wrap: wrap; gap: 16px; margin-top: auto; padding-top: 14px; border-top: 1px solid var(--line); }
.legend span { display: inline-flex; align-items: center; gap: 6px; font: 400 10px/1 var(--mono); color: var(--muted); }
.legend i { width: 7px; height: 7px; border-radius: 2px; }
.legend .legend-total { margin-left: auto; color: var(--ink-2); }

/* Shared SVG chart cards (Command center, Benchmark, Models, Routing). */
.span-12 { grid-column: span 12; }
.span-6 { grid-column: span 6; }
.benchmark-charts { margin: 12px 0 18px; }
.bar-total.na { fill: var(--muted); }
.benchmark-na { display: grid; place-items: center; min-height: 172px; margin: 0; color: var(--muted); font: 400 12px/1.5 var(--mono); text-align: center; }

.split-body { display: grid; grid-template-columns: 142px minmax(0, 1fr); gap: 10px; align-items: center; flex: 1; }
.donut { width: 100%; height: auto; }
.donut-value { font-family: var(--sans); font-size: 27px; font-weight: 600; letter-spacing: -.04em; fill: var(--ink); text-anchor: middle; }
.donut-label { font-family: var(--mono); font-size: 10px; letter-spacing: .16em; fill: var(--muted); text-anchor: middle; }
.donut-legend, .split-legend { display: grid; gap: 13px; }
.donut-row, .split-row { display: grid; grid-template-columns: 8px minmax(0, 1fr) auto; gap: 9px; align-items: center; }
.donut-row > i, .split-row > i { width: 7px; height: 7px; border-radius: 50%; }
.donut-row .name, .split-row .name { display: block; font-size: 11.5px; line-height: 1.2; color: var(--ink-2); }
.donut-row small, .split-row small { display: block; margin-top: 2px; font: 400 12px/1.2 var(--mono); color: var(--muted); }
.donut-row b, .split-row b { font: 500 11px/1 var(--mono); font-variant-numeric: tabular-nums; color: var(--ink); }
.split-foot { display: flex; align-items: center; justify-content: space-between; margin-top: 14px; padding-top: 12px; border-top: 1px solid var(--line); font: 400 12px/1 var(--mono); color: var(--muted); }
.split-foot b { font-weight: 500; color: var(--ink-2); }

.journey { display: grid; align-content: start; flex: 1; }
.journey-row { display: grid; grid-template-columns: minmax(0, 1fr) auto; gap: 10px; align-items: baseline; padding: 10px 0 12px; border-bottom: 1px solid var(--line); }
.journey-row:first-child { padding-top: 2px; }
.journey-row:last-of-type { border-bottom: 0; }
.j-label { display: flex; align-items: center; gap: 8px; font-size: 12px; color: var(--ink-2); }
.j-dot { width: 5px; height: 5px; border-radius: 50%; background: var(--data-local); flex: 0 0 5px; }
.journey-row b { font: 500 13px/1 var(--mono); font-variant-numeric: tabular-nums; color: var(--ink); }
.j-track { grid-column: 1 / -1; height: 2px; border-radius: 1px; background: var(--track); overflow: hidden; }
.j-track i { display: block; height: 100%; background: var(--data-local); border-radius: 1px; }
.journey-row.incomplete .j-dot { background: var(--data-cloud); }
.journey-row.incomplete .j-track i { background: var(--data-cloud); }
.journey-foot { display: flex; align-items: center; justify-content: space-between; margin-top: 14px; padding-top: 12px; border-top: 1px solid var(--line); font: 400 12px/1 var(--mono); color: var(--muted); }
.journey-foot b { font-weight: 500; color: var(--ink-2); }
.journey-foot span { opacity: .7; }

/* Playground hero -------------------------------------------- */
.playground-hero {
  display: grid; grid-template-columns: minmax(0, 1.5fr) minmax(0, 1fr);
  gap: 24px; align-items: end; padding: clamp(28px, 4vw, 48px) 0 28px;
  border-bottom: 1px solid var(--line);
}
.playground-hero-copy { min-width: 0; }
/* Keep command-center hero matching reference; playground-hero only used on other contexts */
.playground-hero .hero-title { max-width: 13em; }
.playground-hero .hero-lede { max-width: 48ch; }
.playground-hero-stats {
  display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 10px;
}
.ph-stat {
  padding: 14px 16px; border: 1px solid var(--line); border-radius: 14px;
  background: var(--card);
}
.ph-stat .micro { display: block; margin-bottom: 6px; }
.ph-stat b {
  display: block; font-family: var(--mono); font-size: clamp(16px, 1.8vw, 22px);
  font-weight: 500; letter-spacing: -.03em; color: var(--ink); line-height: 1.2;
}

/* Proof summary ---------------------------------------------- */
.proof-split { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 12px; }
.proof-split > div { padding: 16px 18px; border: 1px solid var(--line); border-radius: 12px; background: var(--card); }
.proof-split .micro { color: var(--emphasis); }
.proof-split ul { margin: 10px 0 0; padding-left: 18px; color: var(--ink-2); font-size: 12px; line-height: 1.7; }
.proof-split .does-not { border-color: rgba(185, 130, 43, .35); background: var(--amber-wash); }
.baseline-note { display: flex; flex-wrap: wrap; align-items: center; gap: 8px;
  margin: 2px 0 8px; padding: 9px 12px; border: 1px solid rgba(185, 130, 43, .45);
  border-radius: 9px; background: var(--amber-wash); font: 400 10.5px/1.45 var(--mono); color: var(--ink-2); }
.baseline-note b { color: var(--ink); }

/* Footer ----------------------------------------------------- */
.site-footer { margin: 36px 0 0; border-top: 1px solid var(--line); }
.foot-top { display: flex; flex-wrap: wrap; align-items: center;
  justify-content: space-between; gap: 14px 28px; padding: 20px 0; }
.foot-brand { display: flex; gap: 11px; align-items: center; }
.foot-mark { display: inline-flex; align-items: center; justify-content: center;
  width: 28px; height: 28px; flex: 0 0 28px; border-radius: 8px;
  background: var(--sage); color: var(--forest); font-family: var(--mono);
  font-size: 9.5px; font-weight: 600; }
.foot-brand b { display: block; font-size: 11px; font-weight: 600; letter-spacing: .12em; color: var(--ink); }
.foot-brand p { margin: 3px 0 0; max-width: 52ch; color: var(--muted); font-size: 11.5px; line-height: 1.55; }
.foot-links { display: flex; flex-wrap: wrap; gap: 6px 20px; }
.foot-links a { display: inline-flex; align-items: center; min-height: 40px;
  color: var(--ink-2); font-size: 12px; text-decoration: underline;
  text-underline-offset: 4px; text-decoration-color: var(--line-2); transition: color 140ms var(--ease); }
.foot-links a:hover { color: var(--ink); text-decoration-color: var(--ink); }
.foot-base { display: flex; flex-wrap: wrap; justify-content: space-between; gap: 8px 16px;
  padding: 9px 0 18px; border-top: 1px solid var(--line);
  color: var(--muted); font-family: var(--mono); font-size: 9px; line-height: 1.6; letter-spacing: .02em; }

/* Streamlit widgets ----------------------------------------- */
.stApp [data-testid="stVerticalBlockBorderWrapper"] {
  border: 1px solid var(--line) !important; border-radius: 18px !important;
  background: var(--card); box-shadow: var(--card-shadow); padding: 6px 8px;
}
.stApp [data-testid="stVerticalBlockBorderWrapper"] [data-testid="stVerticalBlock"] { gap: 0.7rem; }
.stApp [data-testid="stBaseButton-primary"] {
  min-height: 42px; border-radius: 999px; border: 1px solid var(--forest);
  background: var(--forest); color: var(--paper); box-shadow: none;
  font-weight: 600; transition: background-color 160ms var(--ease), transform 160ms var(--ease);
}
.stApp [data-testid="stBaseButton-primary"] p { color: var(--paper); font-weight: 600; }
.stApp [data-testid="stBaseButton-primary"]:hover { background: var(--forest-2); border-color: var(--forest-2); transform: translateY(-1px); }
.stApp [data-testid="stBaseButton-secondary"], .stApp [data-testid="stButton"] button {
  min-height: 38px; border-radius: 999px; border: 1px solid var(--line);
  background: var(--card); color: var(--ink); font-weight: 600;
  transition: border-color 160ms var(--ease), background-color 160ms var(--ease);
}
.stApp [data-testid="stBaseButton-secondary"] p, .stApp [data-testid="stButton"] button p { color: var(--ink); font-weight: 600; }
.stApp [data-testid="stBaseButton-secondary"]:hover, .stApp [data-testid="stButton"] button:hover {
  border-color: var(--line-2); background: var(--surface); color: var(--ink);
}
.stApp [data-testid="stDownloadButton"] button {
  min-height: 38px; border-radius: 999px; border: 1px solid var(--forest);
  background: var(--forest); color: var(--paper); }
.stApp [data-testid="stDownloadButton"] button p { color: var(--paper); font-weight: 600; }
.stApp [data-testid="stLinkButton"] a { min-height: 38px; border-radius: 999px;
  border: 1px solid var(--line); background: var(--card); color: var(--ink) !important;
  font-size: 12px; font-weight: 600; text-decoration: none !important; }
.stApp [data-testid="stIconMaterial"] { font-size: 16px; line-height: 1; opacity: .85; }
.stApp :is(button, a):hover [data-testid="stIconMaterial"] { opacity: 1; }

.stApp [data-baseweb="input"], .stApp [data-baseweb="textarea"],
.stApp [data-baseweb="select"] > div, .stApp [data-testid="stNumberInputContainer"] {
  background: var(--surface) !important; border: 1px solid var(--line) !important;
  border-radius: 10px !important; box-shadow: none !important;
}
.stApp [data-baseweb="input"]:focus-within, .stApp [data-baseweb="textarea"]:focus-within,
.stApp [data-baseweb="select"] > div:focus-within {
  border-color: var(--forest-2) !important; box-shadow: 0 0 0 3px rgba(28, 92, 67, .12) !important;
}
.stApp input, .stApp textarea { color: var(--ink) !important; font-family: var(--sans); font-size: 13.5px; }
.stApp input::placeholder, .stApp textarea::placeholder { color: var(--muted); opacity: .8; }
.stApp [data-testid="stWidgetLabel"] p { font-size: 12px; font-weight: 500; color: var(--ink-2); }

.stApp [data-testid="stTabs"] [data-baseweb="tab-list"] { gap: 18px; border-bottom: 1px solid var(--line); }
.stApp [data-testid="stTabs"] [data-baseweb="tab"] { padding: 6px 0 10px; color: var(--muted);
  font-size: 12.5px; font-weight: 600; }
.stApp [data-testid="stTabs"] [aria-selected="true"] { color: var(--ink); }
.stApp [data-testid="stTabs"] [data-baseweb="tab-highlight"] { background: var(--ink); height: 2px; }
.stApp [data-testid="stTabs"] [data-baseweb="tab-border"] { display: none; }

.stApp [data-testid="stExpander"] { border: 1px solid var(--line); border-radius: 14px;
  background: var(--card); overflow: hidden; }
.stApp [data-testid="stExpander"] summary { padding: 12px 16px; }
.stApp [data-testid="stExpander"] summary:hover { background: var(--surface); }
.stApp [data-testid="stExpander"] summary p { font-size: 12.5px; font-weight: 600; color: var(--ink); }
.stApp [data-testid="stExpander"] [data-testid="stExpanderDetails"] { padding: 0 16px 10px; }
.stApp [data-testid="stExpander"] li { font-size: 12.5px; line-height: 1.6; color: var(--ink-2); }

.stApp [data-testid="stDataFrame"] { max-width: 100%; overflow: hidden;
  border: 1px solid var(--line); border-radius: 14px; }
.stApp [data-testid="stDataFrame"] [role="columnheader"] {
  background: var(--sage); color: var(--ink); font-family: var(--sans);
  font-weight: 600; letter-spacing: .06em; font-size: 9px; text-transform: uppercase;
  font-variant-numeric: tabular-nums; }
.stApp [data-testid="stDataFrame"] [role="gridcell"] { color: var(--ink-2);
  font-size: 12px; font-variant-numeric: tabular-nums; }
.stApp [data-testid="stDataFrame"] tbody tr:nth-child(even) [role="gridcell"] { background: var(--wash); }
.stApp [data-testid="stDataFrame"] tbody tr:hover [role="gridcell"] { background: var(--sage); }

/* KPIs / sections / notes ------------------------------------ */
.stApp .kpis { display: grid; grid-template-columns: repeat(auto-fit, minmax(210px, 1fr)); gap: 14px; margin: 14px 0 24px; }
.stApp .kpi { min-width: 0; padding: 18px 18px 16px; background: var(--card); border: 1px solid var(--line); border-radius: var(--radius); box-shadow: 0 1px 1px rgba(18,26,22,.02); }
.stApp .kpi-label { font: 500 10px/1.4 var(--mono); letter-spacing: .1em; text-transform: uppercase; color: var(--muted); }
.stApp .kpi-value { margin-top: 10px; font: 600 clamp(28px, 3vw, 34px)/1.05 var(--sans); letter-spacing: -.04em; color: var(--ink); font-variant-numeric: tabular-nums; }
.stApp .kpi-value.na { color: var(--muted); font-size: 28px; }
.stApp .kpi-sub { margin-top: 8px; font-size: 12px; line-height: 1.45; color: var(--muted); }
.stApp .kpi-delta { margin-top: 10px; font: 500 10px/1.4 var(--mono); color: var(--emphasis); }
.stApp .kpi--green { border-top: 2px solid var(--data-local); }
.stApp .kpi--cyan { border-top: 2px solid var(--sky); }
.stApp .kpi--amber { border-top: 2px solid var(--amber); }
.stApp .kpi--blue { border-top: 2px solid var(--data-cloud); }

.stApp .sec { margin: 28px 0 14px; }
.stApp .sec h2 { margin: 0; font-size: clamp(20px, 2vw, 26px); line-height: 1.15; font-weight: 600; letter-spacing: -.03em; color: var(--ink); }
.stApp .sec p { margin: 8px 0 0; max-width: 72ch; font-size: 13px; line-height: 1.55; color: var(--muted); }

.stApp .note { margin: 14px 0 20px; padding: 14px 16px; border: 1px solid var(--line); border-left: 3px solid var(--data-local); border-radius: 12px; background: var(--surface); font-size: 13px; line-height: 1.55; color: var(--ink-2); }
.stApp .note.warn { border-left-color: var(--amber); background: color-mix(in srgb, var(--amber-wash) 55%, var(--surface)); }
.stApp .note.bad { border-left-color: var(--terra); background: color-mix(in srgb, var(--terra-wash) 55%, var(--surface)); }
.stApp .note b { color: var(--ink); }
.stApp .note code { font-family: var(--mono); font-size: .95em; background: rgba(18,26,22,.04); padding: 1px 4px; border-radius: 4px; }

/* Model comparison: verdict strip + diff table ---------------- */
.cmp-verdict {
  display: grid; grid-template-columns: minmax(0, 1.5fr) minmax(210px, .5fr);
  gap: 22px; align-items: end; margin: 10px 0 18px; padding: 20px 22px;
  background: var(--card); border: 1px solid var(--line); border-radius: var(--radius);
  box-shadow: 0 12px 32px -26px rgba(18, 26, 22, .55);
}
.cmp-verdict .micro { color: var(--emphasis); }
.cmp-verdict-title {
  margin: 10px 0 0; font-size: clamp(18px, 2vw, 24px); line-height: 1.32;
  font-weight: 600; letter-spacing: -.025em; color: var(--ink); text-wrap: balance;
}
.cmp-verdict-side { border-left: 1px solid var(--line); padding-left: 22px; }
.cmp-verdict-side b { display: block; font: 600 clamp(30px, 3.6vw, 44px)/1 var(--mono); letter-spacing: -.045em; color: var(--emphasis); }
.cmp-verdict-side span { display: block; margin-top: 9px; font-size: 11px; line-height: 1.5; color: var(--muted); }

.cmp-table-wrap {
  overflow-x: auto; background: var(--card);
  border: 1px solid var(--line); border-radius: var(--radius);
}
.cmp-table-wrap:focus-visible { outline: 2px solid var(--emphasis); outline-offset: 2px; }
.cmp-table { width: 100%; min-width: 760px; border-collapse: collapse; font-size: 12.5px; }
.cmp-table thead th {
  padding: 13px 15px; text-align: left; border-bottom: 1px solid var(--line);
  background: var(--surface); font: 500 10px/1.3 var(--mono);
  letter-spacing: .1em; text-transform: uppercase; color: var(--muted);
}
.cmp-table thead th:nth-child(2), .cmp-table thead th:nth-child(4) { text-align: right; }
.cmp-table thead th:nth-child(3) { text-align: center; }
.cmp-table tbody td { padding: 11px 15px; border-bottom: 1px solid var(--line-2); vertical-align: middle; }
.cmp-table tbody tr:last-child td { border-bottom: 0; }
.cmp-table tbody tr:hover td { background: var(--wash); }
.cmp-table tbody tr.cmp-group th {
  padding: 9px 15px; border-top: 1px solid var(--line); border-bottom: 1px solid var(--line);
  background: var(--forest-wash); color: var(--forest-2); text-align: left;
  font: 500 10px/1.2 var(--mono); letter-spacing: .11em; text-transform: uppercase;
}
.cmp-metric { min-width: 230px; }
.cmp-metric b { display: block; font-size: 12.5px; font-weight: 600; color: var(--ink); }
.cmp-metric small { display: block; margin-top: 3px; font: 400 10px/1.35 var(--mono); color: var(--muted); }
.cmp-num { width: 150px; text-align: right; white-space: nowrap; font: 500 12px/1.2 var(--mono); font-variant-numeric: tabular-nums; color: var(--ink); }
.cmp-num.na { color: var(--muted); font-weight: 400; }
.cmp-track { display: block; height: 5px; margin-top: 7px; border-radius: 999px; background: var(--track); overflow: hidden; }
.cmp-track i { display: block; height: 100%; border-radius: inherit; }
.cmp-track i.local { background: var(--data-local); }
.cmp-track i.cloud { background: var(--data-cloud); }
.cmp-track.na i { width: 100%; background: repeating-linear-gradient(135deg, var(--line-2) 0 4px, transparent 4px 8px); }
.cmp-diff { width: 170px; text-align: center; }
.cmp-badge {
  display: inline-block; padding: 4px 8px; border: 1px solid var(--line); border-radius: 4px;
  background: var(--card); color: var(--ink-2); white-space: nowrap;
  font: 500 10px/1 var(--mono);
}
.cmp-badge.good { color: var(--emphasis); border-color: rgba(27, 107, 74, .35); background: rgba(27, 107, 74, .05); }
.cmp-badge.warn { color: var(--terra); border-color: rgba(169, 80, 47, .32); background: rgba(169, 80, 47, .05); }
.cmp-badge.tie { color: var(--muted); }
.cmp-diff small { display: block; margin-top: 5px; font: 400 9.5px/1.2 var(--mono); color: var(--muted); }
.cmp-note { margin: 10px 0 0; font-size: 11px; line-height: 1.5; color: var(--muted); }

.stApp .share-panel { padding: 18px 20px; border: 1px solid var(--line); border-radius: var(--radius); background: var(--card); }
.stApp .share-row { display: grid; grid-template-columns: minmax(140px,180px) minmax(0,1fr) 52px; gap: 12px; align-items: center; padding: 10px 0; border-bottom: 1px solid color-mix(in srgb, var(--line) 70%, transparent); font-size: 12px; color: var(--ink-2); }
.stApp .share-row:last-child { border-bottom: 0; padding-bottom: 0; }
.stApp .share-row b { font: 500 11px/1 var(--mono); color: var(--ink); text-align: right; font-variant-numeric: tabular-nums; }
.stApp .share-bar { height: 6px; border-radius: 999px; background: var(--track); overflow: hidden; }
.stApp .share-bar i { display: block; height: 100%; border-radius: 999px; }
.stApp .share-bar i.local { background: var(--data-local); }

/* Routing flow ------------------------------------------------ */
.stApp .routing-flow {
  display: grid; grid-template-columns: repeat(6, minmax(0,1fr)); gap: 12px; margin: 14px 0 24px;
}
.stApp .routing-flow .stage {
  min-width: 0; padding: 16px 14px; background: var(--card);
  border: 1px solid var(--line); border-radius: var(--radius);
}
.stApp .routing-flow .stage h2 {
  margin: 0 0 12px; padding-bottom: 10px; border-bottom: 1px solid var(--line);
  font: 600 12px/1.35 var(--sans); letter-spacing: -.01em; color: var(--ink);
}
.stApp .routing-flow .row {
  display: flex; justify-content: space-between; align-items: baseline; gap: 10px;
  padding: 6px 0; font-size: 12px; color: var(--muted);
}
.stApp .routing-flow .row span { min-width: 0; }
.stApp .routing-flow .row b {
  flex: 0 0 auto; font: 600 12px/1 var(--mono); font-variant-numeric: tabular-nums; color: var(--ink);
}
.stApp .routing-flow .row b.tone-green { color: var(--data-local); }
.stApp .routing-flow .row b.tone-cyan { color: var(--sky); }
.stApp .routing-flow .row b.tone-blue { color: #5d78b6; }
.stApp .routing-flow .row b.tone-amber { color: var(--amber); }
.stApp .routing-flow .row b.tone-red { color: var(--terra); }
.stApp .routing-flow .row b.tone-grey { color: var(--muted); }
.stApp .routing-flow .row b.tone-ink { color: var(--ink); }
@media (max-width: 1180px) { .stApp .routing-flow { grid-template-columns: repeat(3, minmax(0,1fr)); } }
@media (max-width: 760px) { .stApp .routing-flow { grid-template-columns: 1fr; } }

.stApp [data-testid="stPlotlyChart"] { border: 1px solid var(--line); border-radius: 16px;
  background: var(--card); padding: 10px 10px 4px; }
.stApp [data-testid="stPlotlyChart"] .modebar { opacity: .5; transition: opacity 140ms var(--ease); }
.stApp [data-testid="stPlotlyChart"]:hover .modebar, .stApp [data-testid="stPlotlyChart"] .modebar:focus-within { opacity: 1; }

.stApp [data-testid="stAlert"] { border-radius: 12px; border: 1px solid var(--line); }
.stApp [data-testid="stToast"] { border-radius: 12px; }
.stApp hr { border-color: var(--line); }
.stApp [data-testid="stSpinner"] { color: var(--muted); font-family: var(--mono); font-size: 11px; }
.stApp [data-testid="stMetric"] { border-left: 1px solid var(--line); padding-left: 14px; }

/* Page headers, sections, layers and notes ---------------------- */
.page-head { margin: 20px 0 6px; }
.page-eyebrow {
  display: flex; align-items: center; gap: 12px;
  color: var(--muted); font-size: var(--fs-micro); line-height: 15px;
  letter-spacing: .1em; text-transform: uppercase;
}
.page-eyebrow b { color: var(--emphasis); font-weight: 600; }
.page-eyebrow i { flex: 1 1 auto; height: 1px; background: var(--line); }
.page-title-row {
  display: flex; align-items: baseline; justify-content: space-between;
  gap: 24px; margin-top: 10px;
}
.page-head h1 {
  margin: 0; max-width: 24ch; color: var(--ink);
  font-family: var(--sans); font-size: var(--fs-display); font-weight: 600;
  line-height: 1.06; letter-spacing: -.03em; text-wrap: balance;
}
.page-meta {
  padding: 6px 9px; border: 1px solid var(--line); border-radius: var(--radius-sm);
  background: var(--surface); color: var(--muted); font-size: var(--fs-micro);
  letter-spacing: .08em; text-transform: uppercase; white-space: nowrap;
}
.page-head p {
  margin: 8px 0 0; max-width: 76ch; color: var(--muted);
  font-size: var(--fs-lede); line-height: 1.6;
}
.sec {
  counter-increment: sec; display: grid;
  grid-template-columns: 36px minmax(0, 1fr); gap: 10px; align-items: start;
  margin: 24px 0 10px;
}
.sec::before {
  content: counter(sec, decimal-leading-zero); padding-top: 4px;
  color: var(--emphasis); font-family: var(--mono);
  font-size: var(--fs-micro); letter-spacing: .06em;
}
.sec h2 {
  grid-column: 2; margin: 0; font-size: var(--fs-title);
  font-weight: 600; line-height: 23px; letter-spacing: -.015em;
}
.sec p {
  grid-column: 2; margin: 4px 0 0; color: var(--muted);
  font-size: var(--fs-small); line-height: 20px;
}
.layer {
  display: grid; grid-template-columns: 220px minmax(0, 1fr); gap: 20px;
  align-items: start; padding: 13px 16px; border: 1px solid var(--line);
  border-top: 0; border-radius: var(--radius-sm); background: var(--surface);
  transition: background-color 140ms var(--ease);
}
.layer:first-of-type { border-top: 1px solid var(--line); }
.layer:hover { background: var(--sage); }
.layer h2 { margin: 0; font-size: 14px; font-weight: 600; }
.layer h2::before { content: "— "; color: var(--emphasis); }
.layer p { margin: 0; color: var(--text); font-size: var(--fs-small); line-height: 20px; }
.tag {
  display: inline-block; margin: 0 4px 4px 0; padding: 2px 6px;
  border: 1px solid var(--line); border-radius: var(--radius-sm);
  background: var(--forest-wash); color: var(--forest);
  font-family: var(--mono); font-size: var(--fs-micro); line-height: 17px;
}
a.tag {
  text-decoration: none;
  transition: border-color 140ms var(--ease), background-color 140ms var(--ease);
}
a.tag:hover { border-color: var(--emphasis); background: var(--lime-wash); }
a.tag:focus-visible { outline: 2px solid var(--forest-2); outline-offset: 2px; }
.note {
  margin: 12px 0; padding: 14px 16px; border: 1px solid var(--line);
  border-radius: var(--radius); border-left: 2px solid var(--forest);
  background: var(--surface); color: var(--text);
  font-size: var(--fs-small); line-height: 20px;
}
.note.warn { border-left-color: var(--amber); background: var(--amber-wash); }
.note.bad { border-left-color: var(--terra); background: var(--terra-wash); }
.note b { color: var(--text); font-weight: 600; }
.note code {
  padding: 0 4px; border: 1px solid var(--line); color: var(--forest);
  font-family: var(--mono); font-size: var(--fs-micro);
}
.note ul { margin: 7px 0 0 18px; padding: 0; }
.note li { margin: 4px 0; }
.empty-state {
  display: flex; align-items: center; gap: 14px; margin: 12px 0;
  padding: 16px; border: 1px solid var(--line); border-radius: var(--radius);
  background: var(--surface);
}
.empty-state.is-error { border-left: 2px solid var(--terra); background: var(--terra-wash); }
.empty-mark {
  width: 30px; height: 30px; flex: 0 0 30px; display: grid; place-items: center;
  border: 1px solid var(--line); border-radius: var(--radius-sm);
  background: var(--sage); color: var(--text);
  font-family: var(--mono); font-size: 14px;
}
.empty-copy b { display: block; color: var(--forest); font-size: 14px; font-weight: 600; }
.empty-copy p {
  margin: 5px 0 0; color: var(--muted); font-size: var(--fs-small); line-height: 20px;
}
.stage {
  min-width: 0; padding: 12px 14px; border-radius: var(--radius-sm);
  background: var(--surface); transition: background-color 140ms var(--ease);
}
.stage:hover { background: var(--sage); }
.stage h2 { margin: 0 0 10px; color: var(--text); font-size: var(--fs-small); font-weight: 600; }
.status-dot {
  display: inline-block; width: 6px; height: 6px; margin-right: 6px;
  border-radius: 50%; background: var(--moss); vertical-align: 1px;
}
.status-dot.is-off { background: var(--muted); }
.status-dot.is-warn { background: var(--ink); }

@keyframes cc-in { from { opacity: 0; transform: translateY(5px); } to { opacity: 1; transform: none; } }
.page-head, .share-panel, .stage, .layer, .note, .site-footer, .chart-card, .kpi {
  animation: cc-in 260ms var(--ease) backwards;
}
.anchor { display: block; height: 0; scroll-margin-top: 96px; }

/* Live system status bar (base, desktop) — mobile overrides below */
.status-bar { margin: 18px 0 10px; }
.status-inner { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 8px 18px; }
.status-item { display: inline-flex; align-items: center; gap: 6px; font-size: 12.5px; color: var(--ink-2); }
.status-item > span { color: var(--muted); }
.status-item b { color: var(--ink); font-weight: 600; }
.status-note { margin: 10px 0 0; font-size: 11.5px; color: var(--muted); line-height: 1.5; }

/* Responsive ------------------------------------------------- */
@media (max-width: 1180px) {
  :root { --head-actions-width: 220px; }
  .nav-row .nav { display: none; }
  .nav-row { justify-content: flex-start; min-height: 52px; }
  .mobile-nav { display: block; position: relative; }
  .hero-grid { grid-template-columns: 1fr; gap: 34px; }
  .route-card { width: 100%; max-width: 640px; justify-self: center; }
  .span-5, .span-4 { grid-column: span 6; }
  .span-3 { grid-column: span 12; }
  .flow { grid-template-columns: repeat(3, minmax(0, 1fr)); }
}
@media (max-width: 980px) {
  .metrics { grid-template-columns: 1fr 1fr; }
  .metric { padding: 20px 18px 22px; }
  .metric.lead { grid-column: 1 / -1; padding: 20px 0 22px; border-left: 0; }
  .metric:nth-child(2), .metric:nth-child(4) { padding-left: 0; border-left: 0; }
  .metric:nth-child(3), .metric:nth-child(5) { padding-right: 0; }
  .metric:nth-child(n+2) { border-top: 1px solid var(--line); }
  .playground-hero { grid-template-columns: 1fr; }
  .playground-hero-stats { grid-template-columns: repeat(2, minmax(0, 1fr)); }
  .telemetry-head { display: block; }
  .telemetry-meta { margin-top: 12px; text-align: left; }
  .share-row { grid-template-columns: 128px minmax(0, 1fr) 48px; }
  .judge-flow { grid-template-columns: repeat(2, minmax(0, 1fr)); }
  .race-grid { grid-template-columns: 1fr; }
  .decision-flow { grid-template-columns: repeat(3, minmax(0, 1fr)); }
}
@media (max-width: 760px) {
  .hero { padding-top: 30px; }
  .steps { grid-template-columns: 1fr; gap: 0; padding-top: 18px; }
  .step { padding: 14px 0; border-left: 0; border-top: 1px solid var(--line); }
  .step:first-child { border-top: 0; }
  .charts-grid { gap: 12px; }
  .span-6, .span-5, .span-4, .span-3 { grid-column: span 12; }
  .split-body { grid-template-columns: 132px minmax(0, 1fr); }
  .flow { grid-template-columns: 1fr; }
  .layer { grid-template-columns: 1fr; gap: 7px; }
  .page-title-row { flex-direction: column; gap: 8px; }
  .page-head h1 { font-size: 30px; }
  .cmp-verdict { grid-template-columns: 1fr; align-items: start; }
  .cmp-verdict-side { border-left: 0; border-top: 1px solid var(--line); padding-left: 0; padding-top: 14px; }
  .evidence-note { margin-left: 0; width: 100%; }
  .judge-flow { grid-template-columns: 1fr; }
  .proof-split { grid-template-columns: 1fr; }
  .judge-lead { padding: 22px; }
  .race-panel { padding: 16px; }
  .race-head { display: block; }
  .race-badge { display: inline-block; margin-top: 10px; }
  .decision-flow { grid-template-columns: repeat(2, minmax(0, 1fr)); }
  .decision-step + .decision-step::before { content: none; }
  .decision-foot { grid-template-columns: 1fr; gap: 8px; }
  .foot-top { align-items: flex-start; flex-direction: column; }
  .foot-links { flex-direction: column; gap: 0; }
  .foot-base { flex-direction: column; }
}
@media (max-width: 560px) {
  :root { --head-actions-width: 190px; }
  [data-testid="stMainBlockContainer"] { padding: 0 16px; }
  .brand-sub { display: none; }
  .brand-title { font-size: 11px; letter-spacing: .1em; }
  .header-main { min-height: 58px; gap: 12px; }
  .st-key-sitehead .st-key-headactions { top: 11px; gap: 6px; }
  .st-key-headactions [data-testid="stPopoverButton"] button,
  .st-key-headactions [data-testid="stButton"] button { min-height: 34px !important; height: 34px !important; padding: 0 10px !important; font-size: 11.5px; }
  .hero-title { font-size: 37px; }
  .hero-lede { font-size: 14.5px; margin-top: 20px; }
  .hero-actions { margin-top: 24px; }
  .btn { height: 44px; padding: 0 17px; font-size: 12.5px; }
  .route-card { padding: 12px; border-radius: 14px; }
  .node-title { font-size: 11.5px; }
  .node-name { font-size: 17px; }
  .node-meta { font-size: 14px; }
  .router-label { font-size: 26px; }
  .router-sub { font-size: 9px; }
  .path-label { display: none; }
  .meta-extra { display: none; }
  .metrics { grid-template-columns: 1fr; }
  .metric, .metric.lead { grid-column: auto; padding: 18px 0; border-left: 0; border-top: 1px solid var(--line); }
  .metric:first-child { border-top: 0; padding-top: 20px; }
  .metric.lead .metric-value { font-size: 48px; }
  .chart-card { padding: 16px 15px 14px; }
  .split-body { grid-template-columns: 118px minmax(0, 1fr); gap: 10px; }
  .donut-value { font-size: 24px; }
  .status-inner { display: grid; grid-template-columns: 1fr 1fr; gap: 8px 16px; }
  .status-item { display: block; }
  .share-row { grid-template-columns: 104px minmax(0, 1fr) 44px; }
  .stApp .kpis { grid-template-columns: 1fr; }
  .stApp .kpi, .stApp .kpi:first-child { padding: 16px 0; border-left: 0; border-top: 1px solid var(--line); }
  .stApp .kpi:first-child { border-top: 0; }
  .cmp-verdict { padding: 16px; }
  .cmp-verdict-title { font-size: 18px; }
}
@media (max-width: 400px) {
  .split-body { grid-template-columns: 1fr; }
  .donut { max-width: 150px; margin: 0 auto; }
  .donut-legend { gap: 9px; }
  .status-inner { grid-template-columns: 1fr; }
}

@media (prefers-reduced-motion: reduce) {
  html { scroll-behavior: auto; }
  *, *::before, *::after { animation-duration: .001ms !important;
    animation-delay: 0ms !important; transition-duration: .001ms !important; }
}

.energy-meter {
  position: relative; margin: 12px 0; padding: 10px 14px; border: 1px solid var(--line);
  border-radius: 10px; background: var(--surface); overflow: hidden;
}
.energy-meter-bar {
  position: absolute; inset: 0; width: 0%; background: linear-gradient(90deg, rgba(94,255,180,.3), rgba(91,168,255,.25));
  animation: energy-fill 1.8s ease-out forwards;
}
@keyframes energy-fill { from { width: 0%; } to { width: 100%; } }
.energy-meter-label {
  position: relative; z-index: 1; font: 600 13px/1.2 var(--mono); color: var(--ink);
  letter-spacing: .02em;
}
</style>
"""
