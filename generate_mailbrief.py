#!/usr/bin/env python3
"""
MailBrief Generator
Fetches Gmail via Google API, categorises and summarises with Claude,
then writes a self-contained index.html to the repo root.
"""

import os
import json
import base64
import re
from datetime import datetime, timezone, timedelta
from email.utils import parsedate_to_datetime
import anthropic
from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build

# ── Config ────────────────────────────────────────────────────────────────────
IST = timezone(timedelta(hours=5, minutes=30))
NOW = datetime.now(IST)
DATE_LABEL = NOW.strftime("%a %d %b · %I:%M %p IST")
CUTOFF_24H = NOW - timedelta(hours=24)
CUTOFF_7D  = NOW - timedelta(days=7)

# Labels from your Gmail that indicate work/priority emails
WORK_LABELS   = {"Label_3", "Label_11", "Label_12"}   # Work, Work/Blue Star, Work/Outlook
FIN_LABELS    = {"Label_1"}                             # Financial
PERSONAL_LABELS = {"Label_2"}                           # Personal

# ── Gmail client ──────────────────────────────────────────────────────────────
def get_gmail_service():
    token_json = os.environ["GMAIL_TOKEN_JSON"]
    creds_data = json.loads(token_json)
    creds = Credentials(
        token=creds_data.get("token"),
        refresh_token=creds_data.get("refresh_token"),
        token_uri=creds_data.get("token_uri", "https://oauth2.googleapis.com/token"),
        client_id=creds_data.get("client_id"),
        client_secret=creds_data.get("client_secret"),
        scopes=creds_data.get("scopes", ["https://www.googleapis.com/auth/gmail.readonly"]),
    )
    return build("gmail", "v1", credentials=creds)


def fetch_messages(service, days: int, max_results: int = 60) -> list[dict]:
    cutoff = NOW - timedelta(days=days)
    date_str = cutoff.strftime("%Y/%m/%d")
    query = f"after:{date_str} in:inbox"

    results = service.users().messages().list(
        userId="me", q=query, maxResults=max_results
    ).execute()

    messages = results.get("messages", [])
    if not messages:
        return []

    emails = []
    for msg in messages:
        try:
            full = service.users().messages().get(
                userId="me", messageId=msg["id"], format="metadata",
                metadataHeaders=["From", "Subject", "Date"]
            ).execute()

            headers = {h["name"]: h["value"] for h in full.get("payload", {}).get("headers", [])}
            label_ids = set(full.get("labelIds", []))

            # Parse date
            raw_date = headers.get("Date", "")
            try:
                msg_time = parsedate_to_datetime(raw_date).astimezone(IST)
            except Exception:
                msg_time = NOW

            # Extract sender name
            from_raw = headers.get("From", "")
            sender_match = re.match(r'^"?([^"<]+)"?\s*<', from_raw)
            sender = sender_match.group(1).strip() if sender_match else from_raw.split("@")[0]

            emails.append({
                "id":       msg["id"],
                "sender":   sender[:50],
                "email":    from_raw,
                "subject":  headers.get("Subject", "(no subject)")[:120],
                "snippet":  full.get("snippet", "")[:100],
                "time":     msg_time.isoformat(),
                "time_obj": msg_time,
                "labels":   list(label_ids),
                "is_unread": "UNREAD" in label_ids,
                "is_work":   bool(label_ids & WORK_LABELS),
                "is_finance": bool(label_ids & FIN_LABELS),
                "is_personal": bool(label_ids & PERSONAL_LABELS),
            })
        except Exception as e:
            print(f"  Warning: could not fetch message {msg['id']}: {e}")
            continue

    # Sort newest first
    emails.sort(key=lambda e: e["time_obj"], reverse=True)
    return emails


# ── Claude AI ─────────────────────────────────────────────────────────────────
def categorise_emails(client: anthropic.Anthropic, emails: list[dict]) -> dict:
    """Returns dict of id -> {priority, tag}"""
    if not emails:
        return {}

    def chunk(lst, n):
        for i in range(0, len(lst), n):
            yield lst[i:i+n]

    result = {}
    for batch in chunk(emails, 30):
        payload = [{
            "id": e["id"],
            "from": e["sender"],
            "subject": e["subject"],
            "snippet": e["snippet"][:80],
            "is_work": e["is_work"],
            "is_finance": e["is_finance"],
        } for e in batch]

        resp = client.messages.create(
            model="claude-sonnet-4-5",
            max_tokens=1500,
            system="""Categorise emails for Ankan, senior MEP construction operations manager at Blue Star,
managing 25 projects across Chennai, Hyderabad, Bangalore, Kochi (clients: DLF, Apollo, My Home Grava, Deloitte, KOC, BSR).

Return ONLY a JSON array, no markdown, no backticks.
Schema: [{"id":"...","priority":"high|medium|low|info","tag":"action|finance|project|meeting|alert|info|promo"}]

Priority rules:
- high: immediate action needed — site emergencies, client escalations, work-order issues, payment alerts, bank fraud alerts, legal/compliance
- medium: needs response within 24h — project updates, meeting invites, approvals, vendor queries, SIP/investment confirmations, Pay Later dues, account statements, school/family action items
- low: FYIs — shipping updates, order confirmations, FASTag tolls, UPI transaction alerts, service downtime notices
- info: no action — newsletters, news digests, promotions, social notifications, marketing emails""",
            messages=[{"role": "user", "content": json.dumps(payload)}],
        )

        text = resp.content[0].text.strip()
        text = re.sub(r"```json|```", "", text).strip()
        s, e2 = text.find("["), text.rfind("]")
        if s != -1:
            try:
                cats = json.loads(text[s:e2+1])
                for c in cats:
                    if c.get("id"):
                        result[c["id"]] = {"priority": c.get("priority","info"), "tag": c.get("tag","info")}
            except json.JSONDecodeError:
                pass

    return result


def generate_summary(client: anthropic.Anthropic, emails: list[dict], cats: dict) -> str:
    if not emails:
        return "No emails in the last 24 hours."

    lines = []
    for e in emails[:35]:
        cat = cats.get(e["id"], {})
        lines.append(f"[{cat.get('priority','?')}] {e['sender']} | {e['subject']} | {e['snippet'][:70]}")

    resp = client.messages.create(
        model="claude-sonnet-4-5",
        max_tokens=350,
        system="""Executive inbox briefing for Ankan, senior MEP operations manager (Blue Star, South India).
Write 2-3 sentences only. Lead with the most critical action item, then finance/investment items, then anything else notable.
Use <strong> tags for max 2 critical highlights. Plain HTML only — no markdown, no lists, no preamble.""",
        messages=[{"role": "user", "content": f"{len(emails)} emails today:\n" + "\n".join(lines)}],
    )
    return resp.content[0].text.strip()


# ── HTML generation ───────────────────────────────────────────────────────────
def e(s: str) -> str:
    """HTML-escape a string."""
    return (str(s)
            .replace("&", "&amp;")
            .replace("<", "&lt;")
            .replace(">", "&gt;")
            .replace('"', "&quot;"))


def fmt_time(iso: str) -> str:
    try:
        d = datetime.fromisoformat(iso)
        diff = NOW - d
        mins = int(diff.total_seconds() / 60)
        if mins < 60:   return f"{mins}m ago"
        if mins < 1440: return f"{mins//60}h ago"
        if mins < 2880: return "Yesterday"
        return d.strftime("%-d %b")
    except Exception:
        return ""


def build_html(today: list[dict], week: list[dict], cats: dict, summary: str) -> str:
    high   = [x for x in today if cats.get(x["id"],{}).get("priority") == "high"]
    medium = [x for x in today if cats.get(x["id"],{}).get("priority") == "medium"]
    low    = [x for x in today if cats.get(x["id"],{}).get("priority") == "low"]
    info   = [x for x in today if cats.get(x["id"],{}).get("priority") not in ("high","medium","low")]

    week_priority = [x for x in week if cats.get(x["id"],{}).get("priority") in ("high","medium")]
    # deduplicate week vs today by id
    today_ids = {x["id"] for x in today}
    week_only = [x for x in week_priority if x["id"] not in today_ids]

    total_h = len(high)
    total_u = sum(1 for x in today if x.get("is_unread"))

    # summary bar percentages
    t = max(len(today), 1)
    bar_h  = round(len(high)/t*100)
    bar_m  = round(len(medium)/t*100)
    bar_l  = round(len(low)/t*100)
    bar_i  = 100 - bar_h - bar_m - bar_l

    def mail_item(em: dict, show_check: bool, is_new: bool = False) -> str:
        cat  = cats.get(em["id"], {"priority":"info","tag":"info"})
        tag  = cat.get("tag","info")
        tag_cls = {"action":"ta","finance":"tf","project":"tp","meeting":"tm","alert":"ta","promo":"tn","info":"tn"}.get(tag,"tn")
        new_badge = '<span class="nbadge">new</span>' if is_new else ""
        chk = f'<input type="checkbox" class="chk" id="c-{em["id"]}" onchange="tog(\'{em["id"]}\',this)">' if show_check else ""
        return f"""<div class="mi" id="mi-{em['id']}">
          {chk}
          <div class="mb">
            <div class="mt">
              <span class="mse">{e(em['sender'])}</span>
              <span class="tag {tag_cls}">{e(tag)}</span>
              {new_badge}
              <span class="mtime">{fmt_time(em['time'])}</span>
            </div>
            <div class="ms">{e(em['subject'])}</div>
            {f'<div class="mp">{e(em["snippet"][:90])}</div>' if em.get('snippet') else ''}
          </div>
        </div>"""

    def priority_block(items: list[dict], label: str, bg: str, dot: str, tc: str, delay: float, show_check: bool = False) -> str:
        if not items:
            return ""
        rows = "\n".join(mail_item(x, show_check) for x in items)
        return f"""<div class="pb" style="animation-delay:{delay}s">
          <div class="ph {bg}">
            <div class="pd {dot}"></div>
            <span class="pt {tc}">{label}</span>
            <span class="pct">{len(items)} mail{'s' if len(items)>1 else ''}</span>
          </div>
          <div class="{bg}">{rows}</div>
        </div>"""

    today_blocks = (
        priority_block(high,   "High Priority",   "bh","dh","th", 0.00) +
        priority_block(medium, "Needs Attention",  "bm","dm","tm", 0.06) +
        priority_block(low,    "Low Priority",     "bl","dl","tl", 0.12) +
        priority_block(info,   "Informational",    "bi","di","ti", 0.18)
    ) or '<div class="empty">📭 No emails in the last 24 hours.</div>'

    # Week list JS data
    week_js = json.dumps([{
        "id": x["id"], "sender": x["sender"], "subject": x["subject"],
        "snippet": x.get("snippet",""), "time": x["time"],
        "priority": cats.get(x["id"],{}).get("priority","medium"),
        "tag": cats.get(x["id"],{}).get("tag","info"),
    } for x in (week_priority)])

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>MailBrief — Inbox Intelligence</title>
<link rel="preconnect" href="https://fonts.googleapis.com">
<link href="https://fonts.googleapis.com/css2?family=DM+Serif+Display:ital@0;1&family=DM+Mono:wght@400;500&family=DM+Sans:wght@300;400;500;600&display=swap" rel="stylesheet">
<style>
  :root {{
    --bg:#f5f3ef;--bg2:#edeae4;--surface:#fff;--surface2:#f8f6f2;
    --border:#e2ddd6;--border2:#ccc8c0;
    --text:#1a1814;--text-sub:#6b6560;--text-dim:#a09890;
    --accent:#8a6c3a;--al:rgba(138,108,58,.10);--am:rgba(138,108,58,.2);
    --red:#b83232;--rl:rgba(184,50,50,.08);--rm:rgba(184,50,50,.15);
    --orange:#c0622b;--ol:rgba(192,98,43,.08);
    --green:#2d7d52;--gl:rgba(45,125,82,.08);
    --blue:#2d5fa0;--blue-l:rgba(45,95,160,.08);
    --purple:#6b4fa0;
    --shadow:0 1px 3px rgba(0,0,0,.06),0 1px 2px rgba(0,0,0,.04);
  }}
  *{{margin:0;padding:0;box-sizing:border-box}}
  body{{background:var(--bg);color:var(--text);font-family:'DM Sans',sans-serif;min-height:100vh}}

  .hdr{{display:flex;align-items:center;justify-content:space-between;
    padding:16px 24px 14px;border-bottom:1px solid var(--border);
    background:rgba(245,243,239,.96);backdrop-filter:blur(16px);
    position:sticky;top:0;z-index:100}}
  .logo{{display:flex;align-items:baseline;gap:9px}}
  .logo-text{{font-family:'DM Serif Display',serif;font-size:20px;color:var(--accent)}}
  .logo-sub{{font-size:9.5px;color:var(--text-dim);font-family:'DM Mono',monospace;text-transform:uppercase;letter-spacing:1.8px}}
  .hdr-r{{display:flex;align-items:center;gap:10px}}
  .ts{{font-size:11px;color:var(--text-dim);font-family:'DM Mono',monospace}}
  .auto-badge{{font-size:9px;font-family:'DM Mono',monospace;text-transform:uppercase;letter-spacing:.8px;
    background:var(--gl);color:var(--green);border:1px solid rgba(45,125,82,.25);
    padding:3px 7px;border-radius:4px}}

  .main{{max-width:860px;margin:0 auto;padding:22px 18px 60px}}

  .sl{{font-family:'DM Mono',monospace;font-size:9.5px;text-transform:uppercase;
    letter-spacing:2px;color:var(--text-dim);margin-bottom:12px;
    display:flex;align-items:center;gap:8px}}
  .sl::after{{content:'';flex:1;height:1px;background:var(--border)}}

  .stats{{display:grid;grid-template-columns:repeat(4,1fr);gap:10px;margin-bottom:22px}}
  .stat{{background:var(--surface);border:1px solid var(--border);border-radius:11px;
    padding:14px 16px;box-shadow:var(--shadow);animation:up .3s ease both}}
  .stat:nth-child(2){{animation-delay:.05s}}.stat:nth-child(3){{animation-delay:.1s}}.stat:nth-child(4){{animation-delay:.15s}}
  @keyframes up{{from{{opacity:0;transform:translateY(8px)}}to{{opacity:1;transform:translateY(0)}}}}
  .sn{{font-family:'DM Serif Display',serif;font-size:28px;line-height:1;margin-bottom:3px}}
  .sl2{{font-size:11px;color:var(--text-sub)}}

  .sc{{background:var(--surface);border:1px solid var(--border);border-radius:12px;
    padding:17px 20px;margin-bottom:22px;box-shadow:var(--shadow);animation:up .3s ease .1s both}}
  .sh{{display:flex;align-items:center;gap:8px;margin-bottom:10px}}
  .aib{{display:flex;align-items:center;gap:5px;font-size:10px;font-family:'DM Mono',monospace;
    text-transform:uppercase;letter-spacing:1px;color:var(--accent);
    background:var(--al);border:1px solid var(--am);padding:3px 8px;border-radius:4px}}
  .aid{{width:6px;height:6px;border-radius:50%;background:var(--accent)}}
  .sm{{font-size:12px;color:var(--text-sub)}}
  .st{{font-size:13.5px;line-height:1.75;color:var(--text);font-weight:300}}
  .st strong{{color:var(--accent);font-weight:600}}
  .sb{{display:flex;gap:2px;margin-top:13px;height:3px;border-radius:3px;overflow:hidden}}
  .bs{{height:100%;border-radius:2px}}

  .pb{{margin-bottom:20px;animation:up .3s ease both}}
  .ph{{display:flex;align-items:center;gap:9px;padding:9px 13px;border-radius:8px;border:1px solid;margin-bottom:8px}}
  .bh{{background:var(--rl);border-color:rgba(184,50,50,.18)}}
  .bm{{background:var(--ol);border-color:rgba(192,98,43,.18)}}
  .bl{{background:var(--blue-l);border-color:rgba(45,95,160,.18)}}
  .bi{{background:var(--gl);border-color:rgba(45,125,82,.15)}}
  .pd{{width:8px;height:8px;border-radius:50%;flex-shrink:0}}
  .dh{{background:var(--red)}}.dm{{background:var(--orange)}}.dl{{background:var(--blue)}}.di{{background:var(--green)}}
  .pt{{font-size:11px;font-weight:600;text-transform:uppercase;letter-spacing:1.1px;font-family:'DM Mono',monospace}}
  .th{{color:var(--red)}}.tm{{color:var(--orange)}}.tl{{color:var(--blue)}}.ti{{color:var(--green)}}
  .pct{{margin-left:auto;font-size:11px;color:var(--text-dim);font-family:'DM Mono',monospace}}

  .mi{{background:var(--surface);border:1px solid var(--border);border-radius:8px;
    padding:11px 14px;margin-bottom:5px;display:flex;gap:10px;align-items:flex-start;
    transition:all .15s;position:relative;overflow:hidden;box-shadow:var(--shadow)}}
  .mi::before{{content:'';position:absolute;left:0;top:0;bottom:0;width:3px}}
  .bh .mi::before{{background:var(--red)}}
  .bm .mi::before{{background:var(--orange)}}
  .bl .mi::before{{background:var(--blue)}}
  .bi .mi::before{{background:var(--green)}}
  .mi:hover{{background:var(--surface2);border-color:var(--border2);transform:translateX(2px)}}
  .mi.done{{opacity:.4}}
  .mi.done .ms,.mi.done .mse{{text-decoration:line-through}}
  .chk{{width:16px;height:16px;border-radius:4px;border:1.5px solid var(--border2);
    flex-shrink:0;margin-top:2px;cursor:pointer;appearance:none;
    background:transparent;transition:all .15s;position:relative}}
  .chk:checked{{background:var(--accent);border-color:var(--accent)}}
  .chk:checked::after{{content:'✓';position:absolute;top:-1px;left:2px;font-size:11px;color:#fff;font-weight:700}}
  .mb{{flex:1;min-width:0}}
  .mt{{display:flex;align-items:center;gap:6px;margin-bottom:2px}}
  .mse{{font-size:12px;font-weight:600;color:var(--text);white-space:nowrap;overflow:hidden;text-overflow:ellipsis;max-width:155px}}
  .tag{{font-size:9px;font-family:'DM Mono',monospace;text-transform:uppercase;letter-spacing:.6px;padding:2px 6px;border-radius:3px;flex-shrink:0}}
  .ta{{background:var(--rm);color:var(--red)}}
  .tf{{background:rgba(138,108,58,.12);color:var(--accent)}}
  .tp{{background:rgba(45,95,160,.10);color:var(--blue)}}
  .tm2{{background:rgba(107,79,160,.10);color:var(--purple)}}
  .tn{{background:rgba(106,101,96,.1);color:var(--text-sub)}}
  .nbadge{{font-size:9px;font-family:'DM Mono',monospace;text-transform:uppercase;letter-spacing:.8px;
    background:var(--gl);color:var(--green);border:1px solid rgba(45,125,82,.25);
    padding:1px 5px;border-radius:3px;flex-shrink:0}}
  .mtime{{margin-left:auto;font-size:11px;color:var(--text-dim);font-family:'DM Mono',monospace;flex-shrink:0}}
  .ms{{font-size:13px;color:var(--text);font-weight:400;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;margin-bottom:2px}}
  .mp{{font-size:12px;color:var(--text-sub);white-space:nowrap;overflow:hidden;text-overflow:ellipsis;font-weight:300}}

  .ws{{margin-top:28px;animation:up .3s ease .2s both}}
  .wh{{display:flex;align-items:center;justify-content:space-between;margin-bottom:12px;flex-wrap:wrap;gap:8px}}
  .wf{{display:flex;gap:5px}}
  .fb{{padding:5px 10px;border-radius:5px;font-size:11px;font-family:'DM Mono',monospace;
    border:1px solid var(--border);background:var(--surface);color:var(--text-sub);
    cursor:pointer;transition:all .15s;text-transform:uppercase;letter-spacing:.5px}}
  .fb.active,.fb:hover{{border-color:var(--accent);color:var(--accent);background:var(--al)}}
  .dgl{{font-size:11px;color:var(--text-dim);font-family:'DM Mono',monospace;
    text-transform:uppercase;letter-spacing:1.2px;margin-bottom:7px;padding-left:2px}}
  .empty{{text-align:center;padding:32px;color:var(--text-dim);font-size:13px}}

  @media(max-width:600px){{
    .stats{{grid-template-columns:repeat(2,1fr)}}
    .hdr{{padding:13px 16px}}.main{{padding:16px 12px 60px}}
    .ts{{display:none}}.sn{{font-size:24px}}
  }}
</style>
</head>
<body>
<header class="hdr">
  <div class="logo">
    <span class="logo-text">MailBrief</span>
    <span class="logo-sub">Inbox Intelligence</span>
  </div>
  <div class="hdr-r">
    <span class="ts">{DATE_LABEL}</span>
    <span class="auto-badge">⚡ Auto</span>
  </div>
</header>

<main class="main">
  <!-- Stats -->
  <div class="stats">
    <div class="stat"><div class="sn" style="color:var(--accent)">{len(today)}</div><div class="sl2">Emails today</div></div>
    <div class="stat"><div class="sn" style="color:var(--blue)">{total_u}</div><div class="sl2">Unread</div></div>
    <div class="stat"><div class="sn" style="color:var(--red)">{total_h}</div><div class="sl2">High priority</div></div>
    <div class="stat"><div class="sn" style="color:var(--text-sub)">{len(week_priority)}</div><div class="sl2">Priority this week</div></div>
  </div>

  <!-- Summary -->
  <div class="sl">24-Hour Digest</div>
  <div class="sc">
    <div class="sh">
      <div class="aib"><div class="aid"></div> AI Summary</div>
      <span class="sm">{len(today)} emails · {DATE_LABEL}</span>
    </div>
    <div class="st">{summary}</div>
    <div class="sb">
      <div class="bs" style="width:{bar_h}%;background:var(--red)"></div>
      <div class="bs" style="width:{bar_m}%;background:var(--orange)"></div>
      <div class="bs" style="width:{bar_l}%;background:var(--blue)"></div>
      <div class="bs" style="width:{bar_i}%;background:var(--text-dim)"></div>
    </div>
  </div>

  <!-- Today -->
  <div class="sl">Last 24 Hours — By Priority</div>
  <div id="today">{today_blocks}</div>

  <!-- Week -->
  <div class="ws">
    <div class="wh">
      <div class="sl" style="flex:1;margin:0">Priority Mail — Last 7 Days</div>
      <div class="wf">
        <button class="fb active" onclick="fw('all',this)">All</button>
        <button class="fb" onclick="fw('high',this)">High</button>
        <button class="fb" onclick="fw('medium',this)">Medium</button>
      </div>
    </div>
    <div id="wl"></div>
  </div>
</main>

<script>
const WEEK = {week_js};
const TODAY_IDS = new Set({json.dumps([x["id"] for x in today])});
let checked = JSON.parse(localStorage.getItem('mb_checked')||'{{}}');
let wf = 'all';

// Re-apply checked state on load
document.addEventListener('DOMContentLoaded', ()=>{{
  Object.keys(checked).forEach(id => {{
    const el = document.getElementById('c-'+id);
    const mi = document.getElementById('mi-'+id);
    if(el) el.checked = true;
    if(mi) mi.classList.add('done');
  }});
  renderWeek();
}});

function renderWeek(){{
  const items = wf==='all' ? WEEK : WEEK.filter(e=>e.priority===wf);
  const byDate={{}};
  items.forEach(e=>{{
    const k = new Date(e.time).toLocaleDateString('en-IN',{{weekday:'short',day:'numeric',month:'short'}});
    if(!byDate[k]) byDate[k]=[];
    byDate[k].push(e);
  }});
  if(!Object.keys(byDate).length){{
    document.getElementById('wl').innerHTML='<div class="empty">No priority emails this week.</div>';
    return;
  }}
  const tagCls = t => ({{action:'ta',finance:'tf',project:'tp',meeting:'tm2',alert:'ta',promo:'tn',info:'tn'}})[t]||'tn';
  const fmtT = iso => {{
    const d=new Date(iso), diff=Date.now()-d;
    if(diff<3600000) return Math.floor(diff/60000)+'m ago';
    if(diff<86400000) return Math.floor(diff/3600000)+'h ago';
    if(diff<172800000) return 'Yesterday';
    return d.toLocaleDateString('en-IN',{{day:'numeric',month:'short'}});
  }};
  const xe = s => String(s).replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;');
  let html='';
  Object.entries(byDate).forEach(([date,arr])=>{{
    const bg = arr[0].priority==='high'?'bh':'bm';
    const rows = arr.map(e=>{{
      const done = checked[e.id]?'done':'';
      const isTodayItem = TODAY_IDS.has(e.id);
      return `<div class="mi ${{done}}" id="mi-${{e.id}}">
        <input type="checkbox" class="chk" id="c-${{e.id}}" ${{done?'checked':''}} onchange="tog('${{e.id}}',this)">
        <div class="mb">
          <div class="mt">
            <span class="mse">${{xe(e.sender)}}</span>
            <span class="tag ${{tagCls(e.tag)}}">${{e.tag}}</span>
            ${{isTodayItem?'<span class="nbadge">today</span>':''}}
            <span class="mtime">${{fmtT(e.time)}}</span>
          </div>
          <div class="ms">${{xe(e.subject)}}</div>
          ${{e.snippet?`<div class="mp">${{xe(e.snippet.slice(0,90))}}</div>`:''}}
        </div>
      </div>`;
    }}).join('');
    html+=`<div style="margin-bottom:18px"><div class="dgl">${{date}}</div><div class="${{bg}}">${{rows}}</div></div>`;
  }});
  document.getElementById('wl').innerHTML=html;
  // re-apply checks
  Object.keys(checked).forEach(id=>{{
    const el=document.getElementById('c-'+id);
    if(el) el.checked=true;
  }});
}}

function fw(f,btn){{
  wf=f;
  document.querySelectorAll('.fb').forEach(b=>b.classList.remove('active'));
  btn.classList.add('active');
  renderWeek();
}}

function tog(id,el){{
  if(el.checked) checked[id]=true; else delete checked[id];
  localStorage.setItem('mb_checked',JSON.stringify(checked));
  document.getElementById('mi-'+id)?.classList.toggle('done',el.checked);
}}
</script>
</body>
</html>"""


# ── Main ──────────────────────────────────────────────────────────────────────
def main():
    print(f"MailBrief generating at {NOW.strftime('%Y-%m-%d %H:%M IST')}")

    # Gmail
    print("Connecting to Gmail...")
    service = get_gmail_service()

    print("Fetching last 24h emails...")
    today = fetch_messages(service, days=1, max_results=60)
    print(f"  → {len(today)} emails")

    print("Fetching last 7d emails...")
    week = fetch_messages(service, days=7, max_results=100)
    print(f"  → {len(week)} emails")

    # Claude
    print("Initialising Claude...")
    client = anthropic.Anthropic(api_key=os.environ["ANTHROPIC_API_KEY"])

    all_emails = list({e["id"]: e for e in today + week}.values())
    print(f"Categorising {len(all_emails)} unique emails...")
    cats = categorise_emails(client, all_emails)
    print(f"  → {len(cats)} categorised")

    print("Generating summary...")
    summary = generate_summary(client, today, cats)

    print("Building HTML...")
    html = build_html(today, week, cats, summary)

    output_path = os.path.join(os.path.dirname(__file__), "index.html")
    with open(output_path, "w", encoding="utf-8") as f:
        f.write(html)

    print(f"✓ Written to {output_path} ({len(html):,} bytes)")


if __name__ == "__main__":
    main()
