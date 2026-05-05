#!/usr/bin/env python3
"""
MailBrief Generator
-------------------
Uses the Anthropic API with Gmail MCP to fetch, categorise and summarise
your inbox — then writes a self-contained index.html for GitHub Pages.

Required environment variables (GitHub Secrets):
  ANTHROPIC_API_KEY   – your Anthropic API key (sk-ant-...)
  GMAIL_MCP_URL       – your Gmail MCP URL (from Claude.ai connections)

No Google Cloud project, no OAuth credentials, no token files needed.
"""

import os
import json
import re
import time
from datetime import datetime, timezone, timedelta

import anthropic

# ── Constants ─────────────────────────────────────────────────────────────────
IST        = timezone(timedelta(hours=5, minutes=30))
NOW        = datetime.now(IST)
DATE_LABEL = NOW.strftime("%a %d %b · %I:%M %p IST")

ANTHROPIC_API_KEY = os.environ["ANTHROPIC_API_KEY"]
GMAIL_MCP_URL     = os.environ.get("GMAIL_MCP_URL", "https://gmailmcp.googleapis.com/mcp/v1")

client = anthropic.Anthropic(api_key=ANTHROPIC_API_KEY)

MCP_SERVERS = [{"type": "url", "url": GMAIL_MCP_URL, "name": "gmail"}]


# ── Agentic MCP call ──────────────────────────────────────────────────────────
def run_agent(system: str, user: str, max_turns: int = 10) -> str:
    """
    Runs a multi-turn agentic loop with MCP tools until stop_reason == end_turn.
    Returns the final text response from the model.
    """
    messages = [{"role": "user", "content": user}]

    for turn in range(max_turns):
        response = client.messages.create(
            model      = "claude-sonnet-4-5",
            max_tokens = 4000,
            system     = system,
            messages   = messages,
            mcp_servers= MCP_SERVERS,
        )

        stop   = response.stop_reason
        blocks = response.content
        print(f"  turn {turn+1}: stop={stop} blocks={[b.type for b in blocks]}")

        # Append assistant turn
        messages.append({"role": "assistant", "content": blocks})

        if stop == "end_turn":
            # Extract and return all text
            return "\n".join(b.text for b in blocks if hasattr(b, "text"))

        if stop == "tool_use":
            # Build tool_result blocks for every tool_use block
            tool_results = []
            for b in blocks:
                if b.type == "tool_use":
                    tool_results.append({
                        "type":        "tool_result",
                        "tool_use_id": b.id,
                        "content":     "Tool executed successfully. Please continue.",
                    })
            messages.append({"role": "user", "content": tool_results})
            continue

        if stop == "max_tokens":
            # Ask model to continue
            messages.append({"role": "user", "content": "Please continue and complete your response."})
            continue

        # Unknown stop — return whatever text we have
        return "\n".join(b.text for b in blocks if hasattr(b, "text"))

    return ""


# ── Fetch emails via Gmail MCP ────────────────────────────────────────────────
def fetch_emails(days: int, max_results: int = 60) -> list[dict]:
    cutoff   = NOW - timedelta(days=days)
    date_str = cutoff.strftime("%Y/%m/%d")

    print(f"Fetching emails after {date_str} (last {days} day(s))…")

    system = (
        f"You are a Gmail data extractor. Use the Gmail MCP tools to search for "
        f"emails received after {date_str} in the inbox. "
        f"Fetch up to {max_results} emails. "
        "After retrieving the results, output ONLY a raw JSON array — "
        "no markdown, no backticks, no explanation text before or after. "
        "Each item must have exactly these fields: "
        '{"id": string, "sender": string, "email": string, '
        '"subject": string, "snippet": string, "time": "ISO8601 datetime", '
        '"labels": [string]}. '
        f"If no emails are found, output: []"
    )
    user = f"Search Gmail for emails after {date_str} and return as a JSON array only."

    raw = run_agent(system, user)
    return _parse_json_array(raw)


# ── Categorise emails ─────────────────────────────────────────────────────────
def categorise_emails(emails: list[dict]) -> dict:
    """Returns {id: {priority, tag}}"""
    if not emails:
        return {}

    result = {}
    for batch in _chunks(emails, 30):
        payload = [
            {
                "id":      e["id"],
                "from":    e.get("sender", ""),
                "subject": e.get("subject", ""),
                "snippet": e.get("snippet", "")[:80],
            }
            for e in batch
        ]

        response = client.messages.create(
            model      = "claude-sonnet-4-5",
            max_tokens = 2000,
            system     = (
                "Categorise emails for Ankan, senior MEP construction operations manager "
                "at Blue Star, managing 25 projects across Chennai, Hyderabad, Bangalore, Kochi "
                "(clients: DLF, Apollo, My Home Grava, Deloitte, KOC, BSR, KDPL).\n\n"
                "Return ONLY a JSON array — no markdown, no backticks.\n"
                'Schema: [{"id":"...","priority":"high|medium|low|info",'
                '"tag":"action|finance|project|meeting|alert|info|promo"}]\n\n'
                "Priority rules:\n"
                "- high: immediate action — site emergencies, client escalations, "
                "  payment dues with deadline <5 days, bank fraud, legal notices\n"
                "- medium: needs response within 24h — project updates, approvals, "
                "  SIP confirmations, card statements, meeting invites, family action items\n"
                "- low: FYIs — shipping, UPI alerts, FASTag, order confirmations\n"
                "- info: no action — newsletters, news digests, promotions, marketing"
            ),
            messages = [{"role": "user", "content": json.dumps(payload)}],
        )
        text = _extract_text(response)
        for c in _parse_json_array(text):
            if c.get("id"):
                result[c["id"]] = {
                    "priority": c.get("priority", "info"),
                    "tag":      c.get("tag", "info"),
                }

    return result


# ── Summarise ─────────────────────────────────────────────────────────────────
def summarise_emails(emails: list[dict], cats: dict) -> str:
    if not emails:
        return "No emails in the last 24 hours."

    lines = []
    for e in emails[:35]:
        p = cats.get(e["id"], {}).get("priority", "?")
        lines.append(f"[{p}] {e.get('sender','')} | {e.get('subject','')} | {e.get('snippet','')[:70]}")

    response = client.messages.create(
        model      = "claude-sonnet-4-5",
        max_tokens = 400,
        system     = (
            "You are writing a daily inbox briefing for Ankan, "
            "senior MEP operations manager (Blue Star, South India — "
            "Chennai, Hyderabad, Bangalore, Kochi).\n"
            "Write 2-3 sentences only. Lead with the most critical action, "
            "then finance items, then anything else notable. "
            "Use <strong> for max 2 highlights. "
            "Plain HTML only — no markdown, no lists, no preamble."
        ),
        messages = [{"role": "user",
                     "content": f"{len(emails)} emails today:\n" + "\n".join(lines)}],
    )
    return _extract_text(response) or "Summary unavailable."


# ── HTML builder ──────────────────────────────────────────────────────────────
def _esc(s: str) -> str:
    return (str(s)
            .replace("&", "&amp;").replace("<", "&lt;")
            .replace(">", "&gt;").replace('"', "&quot;"))


def _fmt_time(iso: str) -> str:
    try:
        d    = datetime.fromisoformat(iso)
        diff = NOW - d
        mins = int(diff.total_seconds() / 60)
        if mins < 60:    return f"{mins}m ago"
        if mins < 1440:  return f"{mins//60}h ago"
        if mins < 2880:  return "Yesterday"
        return d.strftime("%-d %b")
    except Exception:
        return ""


def _mail_item(e: dict, cat: dict, show_check: bool) -> str:
    tag     = cat.get("tag", "info")
    tag_cls = {"action":"ta","finance":"tf","project":"tp","meeting":"tm",
               "alert":"ta","promo":"tn","info":"tn"}.get(tag, "tn")
    chk     = (f'<input type="checkbox" class="chk" id="c-{e["id"]}" '
               f'onchange="tog(\'{e["id"]}\',this)">') if show_check else ""
    snip    = f'<div class="mp">{_esc(e.get("snippet","")[:90])}</div>' \
              if e.get("snippet") else ""
    return f"""<div class="mi" id="mi-{e['id']}">
      {chk}
      <div class="mb">
        <div class="mt">
          <span class="mse">{_esc(e.get('sender',''))}</span>
          <span class="tag {tag_cls}">{_esc(tag)}</span>
          <span class="mtime">{_fmt_time(e.get('time',''))}</span>
        </div>
        <div class="ms">{_esc(e.get('subject',''))}</div>
        {snip}
      </div>
    </div>"""


def _priority_block(items, label, bg, dot, tc, delay, cats, show_check=False):
    if not items:
        return ""
    rows = "\n".join(_mail_item(e, cats.get(e["id"], {}), show_check) for e in items)
    return f"""<div class="pb" style="animation-delay:{delay}s">
      <div class="ph {bg}">
        <div class="pd {dot}"></div>
        <span class="pt {tc}">{label}</span>
        <span class="pct">{len(items)} mail{'s' if len(items)!=1 else ''}</span>
      </div>
      <div class="{bg}">{rows}</div>
    </div>"""


def build_html(today: list, week: list, cats: dict, summary_txt: str) -> str:
    def grp(lst, p):
        return [e for e in lst if cats.get(e["id"], {}).get("priority") == p]

    high   = grp(today, "high")
    medium = grp(today, "medium")
    low    = grp(today, "low")
    info   = [e for e in today
              if cats.get(e["id"], {}).get("priority") not in ("high","medium","low")]

    week_p    = [e for e in week
                 if cats.get(e["id"], {}).get("priority") in ("high","medium")]
    today_ids = {e["id"] for e in today}

    total_h = len(high)
    unread  = sum(1 for e in today if "UNREAD" in e.get("labels", []))
    t       = max(len(today), 1)
    bar_h   = round(len(high)   / t * 100)
    bar_m   = round(len(medium) / t * 100)
    bar_l   = round(len(low)    / t * 100)
    bar_i   = 100 - bar_h - bar_m - bar_l

    today_html = (
        _priority_block(high,   "High Priority",  "bh","dh","th", 0.00, cats) +
        _priority_block(medium, "Needs Attention", "bm","dm","tm", 0.06, cats) +
        _priority_block(low,    "Low Priority",    "bl","dl","tl", 0.12, cats) +
        _priority_block(info,   "Informational",   "bi","di","ti", 0.18, cats)
    ) or '<div class="empty">📭 No emails in the last 24 hours.</div>'

    week_js = json.dumps([{
        "id":       e["id"],
        "sender":   e.get("sender", ""),
        "subject":  e.get("subject", ""),
        "snippet":  e.get("snippet", ""),
        "time":     e.get("time", ""),
        "priority": cats.get(e["id"], {}).get("priority", "medium"),
        "tag":      cats.get(e["id"], {}).get("tag", "info"),
        "isToday":  e["id"] in today_ids,
    } for e in week_p])

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>MailBrief — Inbox Intelligence</title>
<link rel="preconnect" href="https://fonts.googleapis.com">
<link href="https://fonts.googleapis.com/css2?family=DM+Serif+Display:ital@0;1&family=DM+Mono:wght@400;500&family=DM+Sans:wght@300;400;500;600&display=swap" rel="stylesheet">
<style>
  :root{{--bg:#f5f3ef;--bg2:#edeae4;--surface:#fff;--surface2:#f8f6f2;--border:#e2ddd6;--border2:#ccc8c0;--text:#1a1814;--text-sub:#6b6560;--text-dim:#a09890;--accent:#8a6c3a;--al:rgba(138,108,58,.10);--am:rgba(138,108,58,.2);--red:#b83232;--rl:rgba(184,50,50,.08);--rm:rgba(184,50,50,.15);--orange:#c0622b;--ol:rgba(192,98,43,.08);--green:#2d7d52;--gl:rgba(45,125,82,.08);--blue:#2d5fa0;--blu:rgba(45,95,160,.08);--purple:#6b4fa0;--shadow:0 1px 3px rgba(0,0,0,.06),0 1px 2px rgba(0,0,0,.04)}}
  *{{margin:0;padding:0;box-sizing:border-box}}
  body{{background:var(--bg);color:var(--text);font-family:'DM Sans',sans-serif;min-height:100vh}}
  .hdr{{display:flex;align-items:center;justify-content:space-between;padding:16px 24px 14px;border-bottom:1px solid var(--border);background:rgba(245,243,239,.96);backdrop-filter:blur(16px);position:sticky;top:0;z-index:100}}
  .logo{{display:flex;align-items:baseline;gap:9px}}
  .logo-text{{font-family:'DM Serif Display',serif;font-size:20px;color:var(--accent)}}
  .logo-sub{{font-size:9.5px;color:var(--text-dim);font-family:'DM Mono',monospace;text-transform:uppercase;letter-spacing:1.8px}}
  .hdr-r{{display:flex;align-items:center;gap:10px}}
  .ts{{font-size:11px;color:var(--text-dim);font-family:'DM Mono',monospace}}
  .auto-badge{{font-size:9px;font-family:'DM Mono',monospace;text-transform:uppercase;letter-spacing:.8px;background:var(--gl);color:var(--green);border:1px solid rgba(45,125,82,.25);padding:3px 7px;border-radius:4px}}
  .main{{max-width:860px;margin:0 auto;padding:22px 18px 60px}}
  .sl{{font-family:'DM Mono',monospace;font-size:9.5px;text-transform:uppercase;letter-spacing:2px;color:var(--text-dim);margin-bottom:12px;display:flex;align-items:center;gap:8px}}
  .sl::after{{content:'';flex:1;height:1px;background:var(--border)}}
  .stats{{display:grid;grid-template-columns:repeat(4,1fr);gap:10px;margin-bottom:22px}}
  .stat{{background:var(--surface);border:1px solid var(--border);border-radius:11px;padding:14px 16px;box-shadow:var(--shadow);animation:up .3s ease both}}
  .stat:nth-child(2){{animation-delay:.05s}}.stat:nth-child(3){{animation-delay:.1s}}.stat:nth-child(4){{animation-delay:.15s}}
  @keyframes up{{from{{opacity:0;transform:translateY(8px)}}to{{opacity:1;transform:translateY(0)}}}}
  .sn{{font-family:'DM Serif Display',serif;font-size:28px;line-height:1;margin-bottom:3px}}
  .sl2{{font-size:11px;color:var(--text-sub)}}
  .sc{{background:var(--surface);border:1px solid var(--border);border-radius:12px;padding:17px 20px;margin-bottom:22px;box-shadow:var(--shadow);animation:up .3s ease .1s both}}
  .sh{{display:flex;align-items:center;gap:8px;margin-bottom:10px}}
  .aib{{display:flex;align-items:center;gap:5px;font-size:10px;font-family:'DM Mono',monospace;text-transform:uppercase;letter-spacing:1px;color:var(--accent);background:var(--al);border:1px solid var(--am);padding:3px 8px;border-radius:4px}}
  .aid{{width:6px;height:6px;border-radius:50%;background:var(--accent)}}
  .sm{{font-size:12px;color:var(--text-sub)}}
  .st{{font-size:13.5px;line-height:1.75;color:var(--text);font-weight:300}}
  .st strong{{color:var(--accent);font-weight:600}}
  .sb{{display:flex;gap:2px;margin-top:13px;height:3px;border-radius:3px;overflow:hidden}}
  .bs{{height:100%;border-radius:2px}}
  .pb{{margin-bottom:20px;animation:up .3s ease both}}
  .ph{{display:flex;align-items:center;gap:9px;padding:9px 13px;border-radius:8px;border:1px solid;margin-bottom:8px}}
  .bh{{background:var(--rl);border-color:rgba(184,50,50,.18)}}.bm{{background:var(--ol);border-color:rgba(192,98,43,.18)}}.bl{{background:var(--blu);border-color:rgba(45,95,160,.18)}}.bi{{background:var(--gl);border-color:rgba(45,125,82,.15)}}
  .pd{{width:8px;height:8px;border-radius:50%;flex-shrink:0}}
  .dh{{background:var(--red)}}.dm{{background:var(--orange)}}.dl{{background:var(--blue)}}.di{{background:var(--green)}}
  .pt{{font-size:11px;font-weight:600;text-transform:uppercase;letter-spacing:1.1px;font-family:'DM Mono',monospace}}
  .th{{color:var(--red)}}.tm{{color:var(--orange)}}.tl{{color:var(--blue)}}.ti{{color:var(--green)}}
  .pct{{margin-left:auto;font-size:11px;color:var(--text-dim);font-family:'DM Mono',monospace}}
  .mi{{background:var(--surface);border:1px solid var(--border);border-radius:8px;padding:11px 14px;margin-bottom:5px;display:flex;gap:10px;align-items:flex-start;transition:all .15s;position:relative;overflow:hidden;box-shadow:var(--shadow)}}
  .mi::before{{content:'';position:absolute;left:0;top:0;bottom:0;width:3px}}
  .bh .mi::before{{background:var(--red)}}.bm .mi::before{{background:var(--orange)}}.bl .mi::before{{background:var(--blue)}}.bi .mi::before{{background:var(--green)}}
  .mi:hover{{background:var(--surface2);border-color:var(--border2);transform:translateX(2px)}}
  .mi.done{{opacity:.4}}.mi.done .ms,.mi.done .mse{{text-decoration:line-through}}
  .chk{{width:16px;height:16px;border-radius:4px;border:1.5px solid var(--border2);flex-shrink:0;margin-top:2px;cursor:pointer;appearance:none;background:transparent;transition:all .15s;position:relative}}
  .chk:checked{{background:var(--accent);border-color:var(--accent)}}
  .chk:checked::after{{content:'✓';position:absolute;top:-1px;left:2px;font-size:11px;color:#fff;font-weight:700}}
  .mb{{flex:1;min-width:0}}
  .mt{{display:flex;align-items:center;gap:6px;margin-bottom:2px}}
  .mse{{font-size:12px;font-weight:600;color:var(--text);white-space:nowrap;overflow:hidden;text-overflow:ellipsis;max-width:155px}}
  .tag{{font-size:9px;font-family:'DM Mono',monospace;text-transform:uppercase;letter-spacing:.6px;padding:2px 6px;border-radius:3px;flex-shrink:0}}
  .ta{{background:var(--rm);color:var(--red)}}.tf{{background:rgba(138,108,58,.12);color:var(--accent)}}.tp{{background:rgba(45,95,160,.10);color:var(--blue)}}.tm{{background:rgba(107,79,160,.10);color:var(--purple)}}.tg{{background:rgba(45,125,82,.10);color:var(--green)}}.tn{{background:rgba(106,101,96,.1);color:var(--text-sub)}}
  .today-badge{{font-size:9px;font-family:'DM Mono',monospace;text-transform:uppercase;background:var(--al);color:var(--accent);border:1px solid var(--am);padding:1px 5px;border-radius:3px;flex-shrink:0}}
  .mtime{{margin-left:auto;font-size:11px;color:var(--text-dim);font-family:'DM Mono',monospace;flex-shrink:0}}
  .ms{{font-size:13px;color:var(--text);font-weight:400;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;margin-bottom:2px}}
  .mp{{font-size:12px;color:var(--text-sub);white-space:nowrap;overflow:hidden;text-overflow:ellipsis;font-weight:300}}
  .ws{{margin-top:28px;animation:up .3s ease .2s both}}
  .wh{{display:flex;align-items:center;justify-content:space-between;margin-bottom:12px;flex-wrap:wrap;gap:8px}}
  .wf{{display:flex;gap:5px}}
  .fb{{padding:5px 10px;border-radius:5px;font-size:11px;font-family:'DM Mono',monospace;border:1px solid var(--border);background:var(--surface);color:var(--text-sub);cursor:pointer;transition:all .15s;text-transform:uppercase;letter-spacing:.5px}}
  .fb.active,.fb:hover{{border-color:var(--accent);color:var(--accent);background:var(--al)}}
  .dgl{{font-size:11px;color:var(--text-dim);font-family:'DM Mono',monospace;text-transform:uppercase;letter-spacing:1.2px;margin-bottom:7px;padding-left:2px}}
  .empty{{text-align:center;padding:32px;color:var(--text-dim);font-size:13px}}
  @media(max-width:600px){{.stats{{grid-template-columns:repeat(2,1fr)}}.hdr{{padding:13px 16px}}.main{{padding:16px 12px 60px}}.ts{{display:none}}.sn{{font-size:24px}}}}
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
    <span class="auto-badge">⚡ Auto · 7 AM IST</span>
  </div>
</header>
<main class="main">
  <div class="stats">
    <div class="stat"><div class="sn" style="color:var(--accent)">{len(today)}</div><div class="sl2">Emails today</div></div>
    <div class="stat"><div class="sn" style="color:var(--blue)">{unread}</div><div class="sl2">Unread</div></div>
    <div class="stat"><div class="sn" style="color:var(--red)">{total_h}</div><div class="sl2">High priority</div></div>
    <div class="stat"><div class="sn" style="color:var(--text-sub)">{len(week_p)}</div><div class="sl2">Priority this week</div></div>
  </div>
  <div class="sl">24-Hour Digest</div>
  <div class="sc">
    <div class="sh">
      <div class="aib"><div class="aid"></div> AI Summary</div>
      <span class="sm">{len(today)} emails · {DATE_LABEL}</span>
    </div>
    <div class="st">{summary_txt}</div>
    <div class="sb">
      <div class="bs" style="width:{bar_h}%;background:var(--red)"></div>
      <div class="bs" style="width:{bar_m}%;background:var(--orange)"></div>
      <div class="bs" style="width:{bar_l}%;background:var(--blue)"></div>
      <div class="bs" style="width:{bar_i}%;background:var(--text-dim)"></div>
    </div>
  </div>
  <div class="sl">Last 24 Hours — By Priority</div>
  <div id="today">{today_html}</div>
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
const WEEK={week_js};
let checked=JSON.parse(localStorage.getItem('mb_checked')||'{{}}');
let wf='all';
document.addEventListener('DOMContentLoaded',()=>{{applyChecks();renderWeek();}});
function renderWeek(){{
  const items=wf==='all'?WEEK:WEEK.filter(e=>e.priority===wf);
  if(!items.length){{document.getElementById('wl').innerHTML='<div class="empty">No priority emails this week.</div>';return;}}
  const byDate={{}};
  items.forEach(e=>{{const k=new Date(e.time).toLocaleDateString('en-IN',{{weekday:'short',day:'numeric',month:'short'}});if(!byDate[k])byDate[k]=[];byDate[k].push(e);}});
  const tagCls=t=>({{action:'ta',finance:'tf',project:'tp',meeting:'tm',alert:'ta',promo:'tn',info:'tn'}})[t]||'tn';
  const xe=s=>String(s).replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;');
  const ft=iso=>{{const d=new Date(iso),diff=Date.now()-d;if(diff<3600000)return Math.floor(diff/60000)+'m ago';if(diff<86400000)return Math.floor(diff/3600000)+'h ago';if(diff<172800000)return 'Yesterday';return d.toLocaleDateString('en-IN',{{day:'numeric',month:'short'}});}};
  let html='';
  Object.entries(byDate).forEach(([date,arr])=>{{
    const bg=arr[0].priority==='high'?'bh':'bm';
    const rows=arr.map(e=>{{
      const done=checked[e.id]?'done':'';
      const badge=e.isToday?'<span class="today-badge">today</span>':'';
      return `<div class="mi ${{done}}" id="mi-${{e.id}}"><input type="checkbox" class="chk" id="c-${{e.id}}" ${{done?'checked':''}} onchange="tog('${{e.id}}',this)"><div class="mb"><div class="mt"><span class="mse">${{xe(e.sender)}}</span><span class="tag ${{tagCls(e.tag)}}">${{e.tag}}</span>${{badge}}<span class="mtime">${{ft(e.time)}}</span></div><div class="ms">${{xe(e.subject)}}</div>${{e.snippet?`<div class="mp">${{xe(e.snippet.slice(0,90))}}</div>`:''}}</div></div>`;
    }}).join('');
    html+=`<div style="margin-bottom:18px"><div class="dgl">${{date}}</div><div class="${{bg}}">${{rows}}</div></div>`;
  }});
  document.getElementById('wl').innerHTML=html;
  applyChecks();
}}
function fw(f,btn){{wf=f;document.querySelectorAll('.fb').forEach(b=>b.classList.remove('active'));btn.classList.add('active');renderWeek();}}
function applyChecks(){{Object.keys(checked).forEach(id=>{{const el=document.getElementById('c-'+id);const mi=document.getElementById('mi-'+id);if(el)el.checked=true;if(mi)mi.classList.add('done');}});}}
function tog(id,el){{if(el.checked)checked[id]=true;else delete checked[id];localStorage.setItem('mb_checked',JSON.stringify(checked));document.getElementById('mi-'+id)?.classList.toggle('done',el.checked);}}
</script>
</body>
</html>"""


# ── Helpers ───────────────────────────────────────────────────────────────────
def _extract_text(response) -> str:
    return "\n".join(
        b.text for b in response.content if hasattr(b, "text")
    )


def _parse_json_array(text: str) -> list:
    if not text or not text.strip():
        return []
    clean = re.sub(r"```json|```", "", text).strip()
    s, e  = clean.find("["), clean.rfind("]")
    if s == -1 or e == -1:
        return []
    try:
        result = json.loads(clean[s:e+1])
        return result if isinstance(result, list) else []
    except json.JSONDecodeError:
        return []


def _chunks(lst, n):
    for i in range(0, len(lst), n):
        yield lst[i:i+n]


# ── Main ──────────────────────────────────────────────────────────────────────
def main():
    print(f"MailBrief starting — {NOW.strftime('%Y-%m-%d %H:%M IST')}")

    print("\n[1/4] Fetching last 24h emails…")
    today = fetch_emails(days=1, max_results=60)
    print(f"      → {len(today)} emails")

    print("\n[2/4] Fetching last 7d emails…")
    week = fetch_emails(days=7, max_results=100)
    print(f"      → {len(week)} emails")

    print("\n[3/4] Categorising & summarising…")
    all_emails = list({e["id"]: e for e in today + week}.values())
    cats       = categorise_emails(all_emails)
    summary    = summarise_emails(today, cats)
    print(f"      → {len(cats)} categorised")

    print("\n[4/4] Building HTML…")
    html = build_html(today, week, cats, summary)

    out = os.path.join(os.path.dirname(os.path.abspath(__file__)), "index.html")
    with open(out, "w", encoding="utf-8") as f:
        f.write(html)
    print(f"      → Written to {out} ({len(html):,} bytes)")
    print("\n✓ Done!")


if __name__ == "__main__":
    main()
