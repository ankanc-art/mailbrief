# MailBrief — Automated Daily Inbox Intelligence

Auto-refreshes every morning at **7:00 AM IST** via GitHub Actions.  
Lives at: `https://ankanc-art.github.io/mailbrief/`

---

## Setup (one-time, ~20 minutes)

### Step 1 — Create the GitHub repo

1. Go to [github.com/new](https://github.com/new)
2. Name it **`mailbrief`** (or anything you like)
3. Set it to **Public** (required for free GitHub Pages)
4. Do NOT initialise with README
5. Click **Create repository**

---

### Step 2 — Upload these files

Upload all 4 files to the root of the repo:
- `.github/workflows/mailbrief.yml`
- `generate_mailbrief.py`
- `get_gmail_token.py`
- `README.md`

You can drag-and-drop them via the GitHub web UI, or use git:

```bash
git clone https://github.com/ankanc-art/mailbrief.git
cd mailbrief
# copy the 4 files here
git add .
git commit -m "Initial setup"
git push
```

---

### Step 3 — Enable GitHub Pages

1. Go to your repo → **Settings** → **Pages**
2. Source: **Deploy from a branch**
3. Branch: **main**, folder: **/ (root)**
4. Click **Save**

Your site will be live at `https://ankanc-art.github.io/mailbrief/` in ~2 minutes.

---

### Step 4 — Get your Anthropic API key

1. Go to [console.anthropic.com](https://console.anthropic.com)
2. **API Keys** → **Create Key**
3. Copy the key (starts with `sk-ant-...`)

---

### Step 5 — Set up Gmail OAuth (run once on your Mac/PC)

#### 5a. Create Google Cloud credentials

1. Go to [console.cloud.google.com](https://console.cloud.google.com)
2. Create a new project (e.g. "MailBrief")
3. Go to **APIs & Services** → **Enable APIs** → search **Gmail API** → Enable
4. Go to **APIs & Services** → **OAuth consent screen**
   - User type: **External**
   - App name: MailBrief
   - Add your email as test user
   - Scopes: add `gmail.readonly`
5. Go to **APIs & Services** → **Credentials** → **Create Credentials** → **OAuth 2.0 Client ID**
   - Application type: **Desktop app**
   - Download the JSON → save as `credentials.json` in the mailbrief folder

#### 5b. Run the token generator

```bash
pip install google-auth-oauthlib google-auth-httplib2 google-api-python-client
python get_gmail_token.py
```

A browser window opens. Log in with **ankan.c@gmail.com**.  
The script prints a JSON block — copy the entire thing.

---

### Step 6 — Add GitHub Secrets

Go to your repo → **Settings** → **Secrets and variables** → **Actions** → **New repository secret**

Add these two secrets:

| Name | Value |
|------|-------|
| `ANTHROPIC_API_KEY` | Your Anthropic API key (`sk-ant-...`) |
| `GMAIL_TOKEN_JSON` | The entire JSON block from Step 5b |

---

### Step 7 — Run it manually to test

1. Go to your repo → **Actions** tab
2. Click **MailBrief Daily Refresh**
3. Click **Run workflow** → **Run workflow**
4. Watch it run (~2-3 minutes)
5. Open `https://ankanc-art.github.io/mailbrief/`

If it works ✓ — you're done. It will auto-run every morning at 7 AM IST.

---

## How it works

```
7:00 AM IST every day
       ↓
GitHub Actions triggers
       ↓
generate_mailbrief.py runs
       ↓
Fetches 24h + 7d emails from Gmail API
       ↓
Claude categorises each email (high/medium/low/info)
       ↓
Claude writes AI executive summary
       ↓
Generates index.html with all data baked in
       ↓
Commits and pushes to repo
       ↓
GitHub Pages serves updated page instantly
```

---

## Costs

| Service | Cost |
|---------|------|
| GitHub Actions | Free (2,000 min/month free tier — this uses ~3 min/day) |
| GitHub Pages | Free |
| Anthropic API | ~$0.01–0.03 per run (Claude Sonnet, ~50 emails) |
| Google Gmail API | Free |

**Estimated monthly cost: ₹25–75**

---

## Customising the schedule

Edit `.github/workflows/mailbrief.yml`:

```yaml
- cron: '30 1 * * *'   # 7:00 AM IST (UTC+5:30, so 01:30 UTC)
```

Common alternatives:
- `'30 1 * * 1-5'` — weekdays only
- `'30 1,7 * * *'` — 7 AM and 1 PM IST
- `'0 2 * * *'` — 7:30 AM IST

---

## Troubleshooting

**Workflow fails with auth error:**  
→ Re-run `get_gmail_token.py` and update `GMAIL_TOKEN_JSON` secret (tokens expire ~6 months)

**Page not updating:**  
→ Check Actions tab for errors. Also check the commit history — a new commit should appear after each run.

**Gmail token expired:**  
→ The script auto-refreshes tokens using the `refresh_token`. If it fails, just re-run `get_gmail_token.py`.
