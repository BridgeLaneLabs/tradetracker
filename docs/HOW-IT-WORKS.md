# How Trade Tracker works, and what to do when it breaks

One page, so you can troubleshoot without Claude.

## The pieces

```
Phone (Chrome, home-screen app)
   │  https://uat-tradetracker.bridgelanelabs.com   ← Cloudflare Access login (email PIN)
   ▼
Cloudflare Tunnel "uat-tradetracker"
   │  (no open ports on the server; the tunnel container dials out)
   ▼
bll-prod-01  /opt/bll/tradetracker-uat/
   ├─ tunnel  container  (cloudflared, uses TUNNEL_TOKEN from .env)
   └─ web     container  (this repo's image: FastAPI + the site/ pages)
         └─ /data  Docker volume → tradetracker.db (SQLite) + .webull/ (Webull login token)
                │
                └─ Get trades button → Webull API (only works from whitelisted server IPs)
```

| Where | What |
|---|---|
| `site/` | The phone app: `index.html`, `app.js` (Morning, Trade), `tickets.js` (Tickets, Stats), `style.css` |
| `app/main.py` | The JSON API the pages call (`/api/...`) |
| `app/db.py` | Database tables, and small migrations that add columns without losing data |
| `app/sync.py` | Webull pull, grouping fills into trades, matching them to what you logged |
| `app/stats.py` | P&L, win rate and every number on the Stats tab |
| `tests/` | The checks CI runs on every pull request |
| `scripts/export_webull_orders.py` | One-off export of a month or year to CSV (run on the server) |

## Key ideas

- **A trade** is one contract (SPY, call/put, strike, expiry) from the first buy while flat until it's flat again. Adds and partial sells are its *legs*.
- **Matching:** a Webull position matches a trade you logged when it's the same contract, on the same day, with the first fill within 90 minutes of your tap. Webull's legs, with real times and prices, then replace your tapped legs. Your setup, feelings and notes stay.
- **Not logged** = Webull has it and you didn't tap it. **Not in Webull** = you tapped it and the sync found nothing.
- **P&L** only exists once every leg has a price. Tapped trades get prices from the sync.

## Where your data is

Everything is in **one file** on the server: the `/data/tradetracker.db` file inside the Docker volume.
- See volumes: `docker volume ls | grep tradetracker`
- Back up (from `/opt/bll/tradetracker-uat`):
  `docker compose -f compose.prod.yaml exec web python -c "import sqlite3; sqlite3.connect('/data/tradetracker.db').backup(sqlite3.connect('/data/backup.db'))"`
  then `docker compose -f compose.prod.yaml cp web:/data/backup.db ~/tradetracker-$(date +%F).db`

## When something breaks

All commands run on the server: `ssh bll-prod-01`, then `cd /opt/bll/tradetracker-uat`.

| You see | Look | Usually |
|---|---|---|
| Cloudflare page "unable to resolve" (error 1033) | `docker compose -f compose.prod.yaml ps` | Tunnel container restarting: bad `TUNNEL_TOKEN` in `.env`. Fix it, then `docker compose -f compose.prod.yaml up -d --force-recreate tunnel` |
| Page loads but buttons show "Error: …" | `docker compose -f compose.prod.yaml logs web --tail 50` | The error line says what failed |
| Get trades says keys aren't set | `grep -c WEBULL_APP .env` should print 2 | Add both lines to `.env`, then `docker compose -f compose.prod.yaml up -d` |
| Get trades waits on "Connecting…" | Your phone | Approve in Webull: Menu → Messages → OpenAPI Notifications → Authorize (5 min limit) |
| "Webull asked us to slow down" | Nothing | It waits and retries by itself |
| Old version still showing | `docker compose -f compose.prod.yaml pull && docker compose -f compose.prod.yaml up -d` | The every-minute updater hadn't run yet |

## Undo a bad change

- **Code:** revert the pull request on GitHub (PR page → Revert) and merge the revert. UAT picks it up within minutes.
- **Production (later):** run **Promote to production** with the previous good commit.
- **Data:** stop web, copy your backup over `/data/tradetracker.db`, start web.

## How a change ships

Branch → pull request → CI (tests + Docker build) → **you merge** → image tagged `uat` on GHCR. **UAT does not update itself:** the phone keeps running the image it has until someone updates it on the server (`ssh bll-prod-01`, `cd /opt/bll/tradetracker-uat`, `docker compose -f compose.prod.yaml pull && docker compose -f compose.prod.yaml up -d`). Production only gets an image you've used in UAT, through **Promote to production**.

In GitHub's **Actions** tab the CI run is called **Test, build & ship to UAT**. If a merge didn't start one by itself (UAT didn't update), open it, click **Run workflow** and choose `main`.
