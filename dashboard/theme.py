"""Visual theme: aurora dark UI, glass cards, pill navigation, gradient buttons. Pure CSS + small HTML helpers."""
from __future__ import annotations

PAGE_ICONS = {
    "Overview": "📊", "Candidates": "👤", "Job Opportunities": "💼", "Recruiters": "🧑‍💼", "Resume Studio": "📄",
    "AI Customization": "✨", "Email Outreach": "✉️", "Follow-ups": "🔁", "Reply Management": "💬",
    "Analytics": "📈", "Integrations": "🔌", "Settings": "⚙️",
}
ACCENTS = ["#8b7cf6", "#4cc9f0", "#5be3a1", "#ffcf6b", "#ff8fa3", "#7aa2ff"]

CSS = """
<style>
@import url('https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700;800&family=JetBrains+Mono:wght@500&display=swap');
:root{
  --bg:#0b0c14; --bg2:#10121f; --card:rgba(25,28,48,.72); --card-solid:#171a2d; --line:rgba(139,124,246,.18);
  --line2:rgba(255,255,255,.07); --txt:#eceefb; --mut:#98a0c3; --purple:#8b7cf6; --blue:#4cc9f0; --green:#5be3a1;
  --amber:#ffcf6b; --red:#ff7b8a; --radius:16px; --glow:0 10px 30px -12px rgba(139,124,246,.55);
}
html, body, [class*="st-"], .stApp{font-family:'Inter',system-ui,-apple-system,'Segoe UI',sans-serif;}
.stApp{
  color:var(--txt);
  background:
    radial-gradient(900px 500px at 8% -8%, rgba(139,124,246,.22), transparent 60%),
    radial-gradient(800px 480px at 98% 2%, rgba(76,201,240,.15), transparent 55%),
    radial-gradient(700px 500px at 50% 112%, rgba(91,227,161,.08), transparent 60%),
    var(--bg);
  background-attachment:fixed;
}
header[data-testid="stHeader"]{background:transparent;}
#MainMenu, footer{visibility:hidden;}
.block-container{padding-top:2.2rem; padding-bottom:4rem; max-width:1500px; animation:fadeUp .45s ease both;}
@keyframes fadeUp{from{opacity:0;transform:translateY(10px)}to{opacity:1;transform:none}}
@media (prefers-reduced-motion:reduce){*{animation:none!important;transition:none!important}}
::-webkit-scrollbar{width:10px;height:10px}::-webkit-scrollbar-thumb{background:#2a2e4d;border-radius:10px}::-webkit-scrollbar-thumb:hover{background:#3b4070}

/* ---------- page header ---------- */
.ph{display:flex;align-items:center;gap:16px;margin:0 0 6px}
.ph-ico{width:52px;height:52px;border-radius:16px;display:grid;place-items:center;font-size:26px;
  background:linear-gradient(135deg,rgba(139,124,246,.35),rgba(76,201,240,.25));border:1px solid var(--line);box-shadow:var(--glow)}
.page-title{font-size:32px;font-weight:800;letter-spacing:-.025em;margin:0;line-height:1.1;
  background:linear-gradient(90deg,#fff 0%,#c9c2ff 45%,#7fdcff 100%);-webkit-background-clip:text;background-clip:text;color:transparent}
.page-sub{color:var(--mut);margin:2px 0 0;font-size:14.5px}
.ph-rule{height:1px;margin:16px 0 22px;background:linear-gradient(90deg,var(--purple),rgba(76,201,240,.4),transparent)}
h2,h3{letter-spacing:-.015em;font-weight:700}
.sec{display:flex;align-items:center;gap:10px;margin:26px 0 10px;font-weight:700;font-size:17px}
.sec:before{content:"";width:5px;height:20px;border-radius:4px;background:linear-gradient(180deg,var(--purple),var(--blue))}

/* ---------- sidebar ---------- */
[data-testid="stSidebar"]{background:linear-gradient(180deg,#0d0f1d 0%,#0a0b15 100%);border-right:1px solid var(--line)}
[data-testid="stSidebar"] > div:first-child{padding-top:1.1rem}
.brand{display:flex;align-items:center;gap:12px;padding:6px 6px 14px}
.brand-logo{width:44px;height:44px;border-radius:14px;display:grid;place-items:center;font-size:22px;
  background:linear-gradient(135deg,#7c6cf5,#37b6e6);box-shadow:var(--glow)}
.brand-name{font-weight:800;font-size:17px;letter-spacing:-.02em;line-height:1.1}
.brand-tag{color:var(--mut);font-size:11.5px;letter-spacing:.08em;text-transform:uppercase}
.mode-chip{display:flex;align-items:center;gap:8px;margin:2px 4px 14px;padding:9px 12px;border-radius:12px;font-size:12.5px;font-weight:600;border:1px solid}
.mode-chip i{width:8px;height:8px;border-radius:50%;display:inline-block;animation:pulse 2s infinite}
.mode-test{color:var(--green);background:rgba(91,227,161,.08);border-color:rgba(91,227,161,.3)}.mode-test i{background:var(--green)}
.mode-live{color:var(--red);background:rgba(255,123,138,.1);border-color:rgba(255,123,138,.4)}.mode-live i{background:var(--red)}
@keyframes pulse{0%{box-shadow:0 0 0 0 currentColor}70%{box-shadow:0 0 0 7px transparent}100%{box-shadow:0 0 0 0 transparent}}
.nav-label{color:var(--mut);font-size:11px;letter-spacing:.14em;text-transform:uppercase;margin:6px 8px 6px}
[data-testid="stSidebar"] [data-testid="stRadio"] > label{display:none}
[data-testid="stSidebar"] [role="radiogroup"]{gap:3px}
[data-testid="stSidebar"] [role="radiogroup"] > label{
  padding:10px 14px;border-radius:12px;border:1px solid transparent;cursor:pointer;transition:all .18s ease;width:100%;margin:0}
[data-testid="stSidebar"] [role="radiogroup"] > label > div:first-child{display:none}   /* hide radio dot */
[data-testid="stSidebar"] [role="radiogroup"] > label p{font-size:14.5px;font-weight:550;color:#c3c8e6;margin:0}
[data-testid="stSidebar"] [role="radiogroup"] > label:hover{background:rgba(139,124,246,.1);transform:translateX(3px)}
[data-testid="stSidebar"] [role="radiogroup"] > label:has(input:checked){
  background:linear-gradient(90deg,rgba(139,124,246,.28),rgba(76,201,240,.12));border-color:var(--line);box-shadow:inset 3px 0 0 var(--purple)}
[data-testid="stSidebar"] [role="radiogroup"] > label:has(input:checked) p{color:#fff;font-weight:700}
.side-foot{margin-top:18px;padding:12px;border-radius:14px;background:var(--card);border:1px solid var(--line2);font-size:12px;color:var(--mut)}
.side-foot b{color:var(--txt)}
.dot{display:inline-block;width:7px;height:7px;border-radius:50%;margin-right:7px}
.dot-ok{background:var(--green)}.dot-off{background:#5b6088}.dot-warn{background:var(--amber)}

/* ---------- KPI cards ---------- */
.kcard{position:relative;overflow:hidden;background:var(--card);backdrop-filter:blur(14px);border:1px solid var(--line2);
  border-radius:var(--radius);padding:16px 18px 15px;transition:transform .2s ease,border-color .2s ease,box-shadow .2s ease;margin-bottom:10px}
.kcard:before{content:"";position:absolute;left:0;top:0;height:3px;width:100%;background:var(--ac,var(--purple));opacity:.9}
.kcard:after{content:"";position:absolute;right:-30px;top:-30px;width:100px;height:100px;border-radius:50%;background:var(--ac,var(--purple));opacity:.10;filter:blur(8px)}
.kcard:hover{transform:translateY(-3px);border-color:var(--ac,var(--purple));box-shadow:0 14px 30px -16px var(--ac,var(--purple))}
.kcard .k{color:var(--mut);font-size:11.5px;text-transform:uppercase;letter-spacing:.09em;font-weight:600}
.kcard .v{font-size:30px;font-weight:800;margin-top:6px;letter-spacing:-.02em}
div[data-testid="stMetric"]{background:var(--card);border:1px solid var(--line2);border-radius:var(--radius);padding:14px 18px}

/* ---------- buttons ---------- */
.stButton>button,.stDownloadButton>button,.stLinkButton>a,[data-testid="stFormSubmitButton"]>button{
  border-radius:12px;font-weight:600;border:1px solid var(--line);background:rgba(255,255,255,.04);color:var(--txt);
  padding:.5rem 1rem;transition:all .18s ease;backdrop-filter:blur(8px)}
.stButton>button:hover,.stDownloadButton>button:hover,.stLinkButton>a:hover,[data-testid="stFormSubmitButton"]>button:hover{
  transform:translateY(-2px);border-color:var(--purple);background:rgba(139,124,246,.14);box-shadow:var(--glow);color:#fff}
.stButton>button:active{transform:translateY(0) scale(.98)}
.stButton>button[kind="primary"],[data-testid="stFormSubmitButton"]>button[kind="primaryFormSubmit"],.stDownloadButton>button[kind="primary"]{
  border:0;color:#fff;background:linear-gradient(110deg,#7c6cf5 0%,#5a8cf0 55%,#37b6e6 100%);background-size:160% 100%;box-shadow:var(--glow)}
.stButton>button[kind="primary"]:hover{background-position:100% 0;box-shadow:0 14px 34px -10px rgba(76,201,240,.65);filter:brightness(1.07)}
.stButton>button:disabled{opacity:.42;transform:none;box-shadow:none}
.stDownloadButton>button{border-color:rgba(91,227,161,.35)} .stDownloadButton>button:hover{border-color:var(--green);background:rgba(91,227,161,.12);box-shadow:0 10px 26px -12px var(--green)}

/* ---------- inputs ---------- */
[data-baseweb="input"],[data-baseweb="select"]>div,[data-baseweb="textarea"],[data-testid="stNumberInput"] [data-baseweb="input"]{
  border-radius:12px!important;background:rgba(255,255,255,.035)!important;border:1px solid var(--line2)!important;transition:all .15s}
[data-baseweb="input"]:focus-within,[data-baseweb="select"]>div:focus-within,[data-baseweb="textarea"]:focus-within{
  border-color:var(--purple)!important;box-shadow:0 0 0 3px rgba(139,124,246,.22)!important}
label[data-testid="stWidgetLabel"] p{font-weight:600;font-size:13px;color:#c9cdeb}
[data-testid="stFileUploaderDropzone"]{border-radius:14px;border:1.5px dashed rgba(139,124,246,.45);background:rgba(139,124,246,.05)}

/* ---------- tabs ---------- */
[data-testid="stTabs"] [role="tablist"]{gap:6px;border-bottom:1px solid var(--line2);padding-bottom:4px;flex-wrap:wrap}
[data-testid="stTabs"] button[role="tab"]{border-radius:10px;padding:8px 16px;font-weight:600;color:var(--mut);background:transparent;transition:all .15s;height:auto}
[data-testid="stTabs"] button[role="tab"]:hover{color:#fff;background:rgba(139,124,246,.1)}
[data-testid="stTabs"] button[role="tab"][aria-selected="true"]{color:#fff;background:linear-gradient(90deg,rgba(139,124,246,.3),rgba(76,201,240,.15));box-shadow:inset 0 -2px 0 var(--purple)}
[data-testid="stTabs"] [data-baseweb="tab-highlight"],[data-testid="stTabs"] [data-baseweb="tab-border"]{display:none}

/* ---------- containers ---------- */
[data-testid="stExpander"]{border:1px solid var(--line2)!important;border-radius:var(--radius)!important;background:var(--card);overflow:hidden;transition:border-color .2s}
[data-testid="stExpander"]:hover{border-color:var(--line)!important}
[data-testid="stExpander"] summary{font-weight:600;padding:12px 16px}
[data-testid="stVerticalBlockBorderWrapper"]:has(> div > [data-testid="stVerticalBlock"]){border-radius:var(--radius)}
div[data-testid="stAlert"]{border-radius:14px;border:1px solid var(--line2);backdrop-filter:blur(8px)}
[data-testid="stDataFrame"]{border:1px solid var(--line2);border-radius:14px;overflow:hidden}
hr{border:none;height:1px;background:linear-gradient(90deg,transparent,var(--line),transparent);margin:1.4rem 0}
code{font-family:'JetBrains Mono',monospace;background:rgba(139,124,246,.14);padding:1px 6px;border-radius:6px}
[data-baseweb="toggle"] div{transition:all .15s}

/* ---------- badges / empty states / attention ---------- */
.badge{display:inline-flex;align-items:center;gap:6px;padding:3px 11px;border-radius:999px;font-size:12px;font-weight:600;border:1px solid var(--line2);background:rgba(255,255,255,.04)}
.b-ok{color:var(--green);border-color:rgba(91,227,161,.4);background:rgba(91,227,161,.1)}
.b-warn{color:var(--amber);border-color:rgba(255,207,107,.4);background:rgba(255,207,107,.1)}
.b-err{color:var(--red);border-color:rgba(255,123,138,.4);background:rgba(255,123,138,.1)}
.b-info{color:var(--blue);border-color:rgba(76,201,240,.4);background:rgba(76,201,240,.1)}
.empty{text-align:center;padding:34px 20px;border:1.5px dashed var(--line);border-radius:18px;background:rgba(139,124,246,.04);color:var(--mut)}
.empty .ei{font-size:34px;margin-bottom:6px}.empty b{display:block;color:var(--txt);font-size:15px;margin-bottom:3px}
.att{display:flex;align-items:center;gap:10px;padding:10px 14px;margin-bottom:8px;border-radius:12px;background:var(--card);border:1px solid var(--line2);border-left:4px solid var(--c,var(--blue));font-size:13.5px}
.att-error{--c:var(--red)}.att-warning{--c:var(--amber)}.att-info{--c:var(--blue)}.att-success{--c:var(--green)}
.hero{padding:22px 24px;border-radius:20px;border:1px solid var(--line);margin-bottom:18px;
  background:linear-gradient(120deg,rgba(124,108,245,.25),rgba(55,182,230,.12) 60%,rgba(91,227,161,.08))}
</style>
"""


def sidebar_brand_html(test_mode: bool) -> str:
    chip = ("<div class='mode-chip mode-test'><i></i>TEST MODE · mail goes to test address</div>" if test_mode else
            "<div class='mode-chip mode-live'><i></i>LIVE MODE · real recruiters</div>")
    return ("<div class='brand'><div class='brand-logo'>📨</div><div><div class='brand-name'>Outreach Pro</div>"
            "<div class='brand-tag'>Recruitment automation</div></div></div>" + chip + "<div class='nav-label'>Navigation</div>")


def sidebar_footer_html(gmail_ok: bool, ai_names: list[str]) -> str:
    g = f"<span class='dot {'dot-ok' if gmail_ok else 'dot-off'}'></span>Gmail <b>{'connected' if gmail_ok else 'not connected'}</b>"
    a = (f"<span class='dot dot-ok'></span>AI <b>{', '.join(ai_names)}</b>" if ai_names
         else "<span class='dot dot-warn'></span>AI <b>no-AI mode</b>")
    return f"<div class='side-foot'>{g}<br>{a}</div>"


def page_header_html(title: str, sub: str = "") -> str:
    icon = PAGE_ICONS.get(title, "📌")
    return (f"<div class='ph'><div class='ph-ico'>{icon}</div><div><p class='page-title'>{title}</p>"
            f"<p class='page-sub'>{sub}</p></div></div><div class='ph-rule'></div>")


def kcard_html(label: str, value: object, idx: int = 0) -> str:
    return f"<div class='kcard' style='--ac:{ACCENTS[idx % len(ACCENTS)]}'><div class='k'>{label}</div><div class='v'>{value}</div></div>"


def empty_html(message: str, icon: str = "🗂️") -> str:
    return f"<div class='empty'><div class='ei'>{icon}</div><b>Nothing here yet</b>{message}</div>"
