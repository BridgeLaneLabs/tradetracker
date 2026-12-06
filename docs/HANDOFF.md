# Handoff: Trade Tracker

Where things stand, for whoever picks this up next (Derek, Claude in chat, or Claude Code).
Update it at the end of every working session. Newest notes at the top of each section.

## Current state

| Item | State |
|---|---|
| Local run | Works: Morning, Trade, Tickets, Stats tabs; SQLite. Local DB loaded from `exports/webull_orders_2026.json` with `scripts/import_webull_json.py` (500 trades, Jun 9 – Dec 2 2026). |
| Data (branch `feat/expiry-and-raw-orders`) | Every Webull order kept in `webull_orders` (cancelled, QQQ, stock sells included, untouched). Positions with no exit are closed at $0 at 4 PM ET on expiry (39 trades / 46 contracts in 2026). |
| GitHub repo + CI | |
| UAT (`uat-tradetracker.bridgelanelabs.com`) | Live since 2026-12-03 on bll-prod-01 (`/opt/bll/tradetracker-uat`), tunnel `uat-tradetracker`, covered by Access app "uat". Image is public on GHCR. |
| Production | Tunnel: · Route: · On prod server: |
| Alerts | |

## Next steps (in order)

0. Stats tab: five breakdowns that need no typing (days to expiry, sold vs rode to expiry, trade number of the day, after a win or a loss, ticker), branch `feat/no-typing-breakdowns`. Plan for filling the rest: `docs/WHAT-WORKS.md`.

1. Spot price of the underlying (SPY, QQQ) and of SPY at every placed/filled time in `webull_orders`; also tells whether each expired contract finished in the money.
1. Option price history per trade (1-min bars): low/high while held, price 15 and 30 min after exit, minutes around entry; early vs late exits. Webull option bars need a paid data subscription; Alpaca option bars are the fallback.
2. Remove `name: tradetracker` from compose.prod.yaml before prod exists on the same server (UAT and prod would collide). Changing it renames the data volume, so copy the data over when doing it.
3. Backups of `/data/tradetracker.db`.
4. Production: tunnel + `/opt/bll/tradetracker`, then Promote to production.

## Waiting on Derek

- Questions in `docs/WHAT-WORKS.md`'s PR: which setups he really trades, whether to add "followed my plan?" and "exit reason" to the review, how far back to tag setups.

- Add `WEBULL_APP_KEY` / `WEBULL_APP_SECRET` to `/opt/bll/tradetracker-uat/.env` so the Get trades button works; approve the Webull prompt on the first sync.
- Define "cushion" for the loss analysis.

## Decisions made (don't re-open)

- Test first: every behaviour change starts with a test in `tests/`; CI runs pytest on every PR and blocks publish if red (rule in CLAUDE.md).

- Tracking only; the app never places orders.
- In-session entry is minimal: call/put, strike from a grid of 10 above and below SPY, contracts, optional feeling and setup. Premarket read and plan are a once-a-day Morning screen. Reflection happens in the evening Review.
- A trade = one contract from first buy until flat; adds are pyramid legs. Prices are optional when logging; the sync fills them in.
- No login in the app; Cloudflare Access protects UAT and production. Don't use the public Review quick-tunnel link with real data.
- SQLite on a Docker volume (`/data`); needs a backup before real use.
- Webull only answers from the whitelisted server IPs, so all Webull calls run on the server (the in-app sync, or `scripts/export_webull_orders.py` copied there).
- Sync groups fills per contract from first buy while flat until flat again. A logged trade matches a Webull position with the same contract and day whose first fill is within 90 minutes of the logged entry; Webull's legs (real times and prices) then replace the hand-logged legs, keeping setup, feelings and notes. Unmatched Webull positions become "not logged" tickets.

## Ideas / parked

-
