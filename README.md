# MailBrief — Automated Daily Inbox Intelligence

Generates a fresh inbox digest every morning at **7:00 AM IST** via GitHub Actions.

**Your URL:** `https://ankanc-art.github.io/mailbrief/`

---

## How it works

```
7:00 AM IST every day
        ↓
GitHub Actions wakes up (free)
        ↓
generate_mailbrief.py calls Anthropic API with Gmail MCP
  → Claude fetches your Gmail automatically
  → Claude categorises every email
  → Claude writes the executive summary
  → Builds index.html
        ↓
Commits & pushes to GitHub Pages
        ↓
7:05 AM — iPhone automation opens the fresh page
```

---

## Setup — only 2 secrets needed (no Google OAuth, no credentials.json)

### Step 1 — Create GitHub repo
1. github.com/new → name: mailbrief · Public · no README
2. Click Create repository

### Step 2 — Upload these 3 files
On the empty repo page click "uploading an existing file", drag in:
- generate_mailbrief.py
- README.md
- The .github folder (entire folder)

Commit message: Initial setup → Commit changes

### Step 3 — Enable GitHub Pages
Repo → Settings → Pages → Source: Deploy from a branch →
Branch: main / root → Save

### Step 4 — Get your Anthropic API key
1. console.anthropic.com → API Keys → Create Key
2. Name it MailBrief, copy the sk-ant-... key
3. Add ~$5 credit under Billing

### Step 5 — Get your Gmail MCP URL
1. Go to claude.ai → Settings → Integrations
2. Find Gmail → click the three-dot menu → Copy connection URL
3. It looks like: https://gmailmcp.googleapis.com/mcp/v1/...

### Step 6 — Add GitHub Secrets
Repo → Settings → Secrets and variables → Actions → New repository secret

| Name              | Value                        |
|-------------------|------------------------------|
| ANTHROPIC_API_KEY | Your sk-ant-... key          |
| GMAIL_MCP_URL     | The Gmail MCP URL from Step 5|

### Step 7 — Test run
Repo → Actions → MailBrief Daily Refresh → Run workflow → Run workflow
Wait ~3 minutes. Green = done. Red = check error log.

### Step 8 — iPhone automation
Safari → open your URL → Share → Add to Home Screen
Shortcuts → Automation → + → Time of Day → 7:05 AM → Daily →
Open URLs → paste URL → turn off Ask Before Running → Done

---

## Cost
GitHub Actions: Free | GitHub Pages: Free | Anthropic API: ~Rs.50-75/month

---

## Troubleshooting
- Workflow fails GMAIL_MCP_URL not set: check secret name is exactly GMAIL_MCP_URL
- Workflow fails AuthenticationError: re-copy Anthropic key and update secret
- Gmail MCP URL stops working: Claude Settings → Integrations → reconnect Gmail → copy URL again
- Page not updating: hard-refresh Safari (hold reload button)
