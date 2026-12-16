# coach2tg

Telegram bot that pulls every video and PDF out of Indian coaching-app batches and either hands you a link list or uploads the files straight to Telegram.

Built for multi-user operation with all control sitting with the admin. Nothing is scraped from a public source — the bot talks to the same private APIs the official apps use, using your own account token or an OTP login.

---

## Contents

- [Features](#features)
- [Supported sites](#supported-sites)
- [Requirements](#requirements)
- [Commands](#commands)
- [How a job runs](#how-a-job-runs)
- [Environment variables](#environment-variables)
- [Deployment on Render](#deployment-on-render)
- [First-run checklist](#first-run-checklist)
- [Adding a site](#adding-a-site)
- [File map](#file-map)
- [Free-tier reality](#free-tier-reality)
- [Troubleshooting and expected errors](#troubleshooting-and-expected-errors)
- [Legal](#legal)

---

## Features

- Batch link in, structured `.txt` of every video and PDF link out.
- Batch link in, actual files uploaded to chat, one at a time, in order.
- `.txt` in, files uploaded — the reverse direction.
- Two auth methods per site: paste an `x-access-token`, or full OTP login. Tokens are stored per user per site and reused.
- Works without login where the site allows it.
- Asks for batch name, video quality (360/480/720/1080) and an optional custom thumbnail before anything is sent.
- Videos are fetched as HLS and muxed to MP4 by `yt-dlp`; PDFs are streamed directly.
- Uploads go over MTProto, so the ceiling is 2 GB per file, not 50 MB.
- Admin approval gate, per-user daily quotas, ban list, broadcast, maintenance switch, auto-approve toggle.
- Mongo-backed sessions, so a user's half-finished job survives a restart.
- `/health` endpoint for UptimeRobot.
- No session string needed. Bot token plus `api_id`/`api_hash` is enough.

## Supported sites

Hardcoded adapters, working out of the box:

| Site | Host |
|---|---|
| Classplus | `api.classplusapp.com` |
| KGS / Khan Global Studies | `api.khanglobalstudies.com` |
| Appx | `api.appx.co.in` |
| Rojgar With Ankit | `api.rojgarwithankit.co.in` |
| Selectionway | `api.selectionway.com` |
| Vidyagram | `api.vidyagram.online` |
| Careerwill | `api.careerwill.com` |
| PhysicsWallah | `api.penpencil.co` |

Any other domain falls through to a generic HTML scraper. That works on server-rendered sites and fails on JavaScript catalogues — see [Adding a site](#adding-a-site).

Not supported without a new adapter: Unacademy, Adda247, Exampur, StudyIQ, Testbook, Oliveboard, Vedantu, Sanskriti IAS, OnlyIAS, Next Toppers.

## Requirements

- Python 3.11
- A Telegram bot token from [@BotFather](https://t.me/BotFather)
- `api_id` and `api_hash` from [my.telegram.org](https://my.telegram.org) → API development tools
- A MongoDB database (Atlas M0 free tier is fine)
- A host. Render free web service is what this README covers.
- A paid account on whichever coaching site you want to pull from. The bot borrows your access; it can't see content you haven't bought.

## Commands

### User

| Command | Action |
|---|---|
| `/start` | Register, show quota and command list |
| `/help` | Same as `/start` |
| `/id` | Print your numeric Telegram ID |
| `/link` | Then send a batch link — returns a `.txt` of all links |
| `/upload` | Then send a batch link — uploads every file |
| `/txt` | Then send a `.txt` — uploads the links inside it |
| `/token` | Save a login for a site (token or OTP) |
| `/creds` | List and delete saved logins |
| `/skip` | Skip the thumbnail step |
| `/cancel` | Abort the current flow |

Pasting a bare link with no command starts an upload job.

### Admin

| Command | Action |
|---|---|
| `/admin` | Panel: stats, auto-approve toggle, maintenance toggle, pending list |
| `/approve <id>` | Grant access |
| `/ban <id>` | Revoke access |
| `/unban <id>` | Restore access |
| `/setlimit <id> <n>` | Per-user daily job cap |
| `/stats` | User and job counters |
| `/broadcast <text>` | Message every non-banned user |

Admin IDs come from the `ADMINS` variable and bypass quotas, bans and maintenance.

## How a job runs

1. User sends a link (or a `.txt`).
2. Bot identifies the site and checks for a stored token. If none, it offers token paste, OTP, or no-login.
3. It walks the batch tree, recursing through folders, and collects every media URL.
4. It asks for a batch name, then quality, then an optional thumbnail.
5. It asks whether to return a `.txt` or upload the files.
6. On upload: download to `/tmp`, push to Telegram, delete the local file, sleep one second, next item.
7. Quota is incremented once per finished job.

## Environment variables

| Key | Required | Default | Notes |
|---|---|---|---|
| `BOT_TOKEN` | yes | — | From @BotFather |
| `API_ID` | yes | — | Integer from my.telegram.org |
| `API_HASH` | yes | — | From my.telegram.org |
| `MONGO_URI` | yes | — | Atlas SRV string |
| `DB_NAME` | no | `coach2tg` | Database name |
| `ADMINS` | yes | — | Comma-separated numeric IDs |
| `SESSION_STRING` | no | empty | Optional user session; bot session is used when empty |
| `LOG_CHANNEL` | no | `0` | Channel ID for job summaries |
| `DEFAULT_QUALITY` | no | `720` | Used when a job has no quality set |
| `FREE_DAILY_LIMIT` | no | `15` | Jobs per user per day |
| `MAX_CONCURRENT` | no | `1` | Concurrent downloads per job |
| `AUTO_APPROVE` | no | `false` | Skip manual approval |
| `PORT` | no | `8080` | Render injects this |

Never commit `.env`. `.gitignore` already covers it.

## Deployment on Render

1. **Bot.** @BotFather → `/newbot` → copy the token.
2. **API credentials.** my.telegram.org → API development tools → create an app → copy `api_id` and `api_hash`.
3. **Database.** Atlas → free M0 cluster → create a user → Network Access → allow `0.0.0.0/0` → copy the SRV string.
4. **Repo.** Create a private GitHub repo and push the project. Downloading the ZIP for later: repo → Code → Download ZIP.
5. **Render.** New → Web Service → connect the repo → plan **Free** → runtime **Python** → build `pip install -r requirements.txt` → start `python bot.py` → health check path `/health`.
6. **Variables.** Add every required key from the table above under Environment.
7. **Deploy.** Wait for the build. `https://your-app.onrender.com/health` must return `ok`.
8. **Keep-alive.** UptimeRobot → HTTP(s) monitor → that same `/health` URL → interval 5 minutes. Without it the free instance sleeps after 15 idle minutes.
9. **Log channel.** Optional but recommended: create a private channel, add the bot as admin, put the `-100...` ID in `LOG_CHANNEL`.

## First-run checklist

1. `/start` on your own bot. If `ADMINS` is correct you're already in.
2. Send `/id`, confirm the number matches `ADMINS`.
3. `/token` → pick a site → paste a token → confirm it saves.
4. `/upload` → send a small batch link → walk the flow.
5. Decide the gate: leave `AUTO_APPROVE=false` and approve users by hand with `/approve`, or flip it from `/admin`.
6. Set `FREE_DAILY_LIMIT` to something your disk and quota can absorb.

## Adding a site

If the site runs on Classplus, it is one line. Open `extractors/classplus.py` and add to `SITES`:

```python
SITES = {
    ...
    "someinstitute": ("https://api.someinstitute.com", "https://web.someinstitute.com"),
}
