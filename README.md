# Trade Tracker

A fast phone journal for Derek's SPY option trades: log an entry in about five taps during the session, write the premarket plan once a day, and review each trade in the evening. An after-close sync with Webull (coming) matches real fills to logged trades and flags anything unlogged.

**Production:** https://tradetracker.bridgelanelabs.com · **UAT:** https://uat-tradetracker.bridgelanelabs.com (login required)

## Status

**What works today**
- Morning, Trade, Tickets and Stats tabs on SQLite.
- Importing Webull order history from a JSON export (`scripts/import_webull_json.py`).
- UAT at `uat-tradetracker.bridgelanelabs.com`, behind a login.

**Planned**
- The after-close Webull sync that matches real fills to logged trades and flags unlogged ones.
- Production.

## Run it locally

Needs only [Docker Desktop](https://www.docker.com/products/docker-desktop/).

```bash
docker compose up --build -d
```

Open **http://localhost:8105**. Health check: `/health` → `{"status":"ok"}`. Stop: `docker compose down`.

In VS Code, everything is under **Ctrl+Shift+P → Tasks: Run Task** (Local, Review, Ship, UAT, Prod).

## Share a work-in-progress link

**Review: start session** (VS Code task) or `.\review.ps1`: a temporary public link to your local copy. Edits in `site/` show on refresh. **Review: end session** closes it.

## How it ships

Local → pull request → UAT (customer signs off) → **Promote to production**. Full process: [`docs/WORKFLOW.md`](docs/WORKFLOW.md).

| Path | What |
|---|---|
| `site/` | The phone app (plain HTML/CSS/JS, installable to the home screen) |
| `app/main.py` | FastAPI: serves `site/`, `/health`, and the JSON API under `/api` |
| `app/db.py` | SQLite schema (trades, legs, day plans, setups) on the `/data` volume |
| `app/quotes.py` | SPY price for centering the strike picker |
| `Dockerfile` | Python 3.12 slim, non-root, built-in health check |
| `compose.yaml` | Local run (bound to 127.0.0.1) |
| `compose.review.yaml`, `review.ps1`, `review.sh` | Review sessions with a quick-tunnel link |
| `compose.prod.yaml`, `.env.example` | What the servers run: the GitHub-built image + its Cloudflare Tunnel |
| `.github/workflows/` | CI (build check, publish image) and Promote to production |
| `.vscode/tasks.json` | The workflow as VS Code tasks |
| `CLAUDE.md`, `docs/HANDOFF.md` | Notes for Claude: how we work, and where things stand |
