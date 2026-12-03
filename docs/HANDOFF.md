# Handoff: Trade Tracker

Where things stand, for whoever picks this up next (Derek, Claude in chat, or Claude Code).
Update it at the end of every working session. Newest notes at the top of each section.

## Current state

| Item | State |
|---|---|
| Local run | Skeleton app works (Trade, Morning, Review screens; SQLite) |
| GitHub repo + CI | |
| UAT (`uat-tradetracker.bridgelanelabs.com`) | Tunnel: · Access login: · On test server: |
| Production | Tunnel: · Route: · On prod server: |
| Alerts | |

## Next steps (in order)

1. Push the skeleton as the first PR, CI green, merge, set up UAT tunnel + Access login.
2. After-close sync: pull Webull fills (`/trading/orders/historical-orders/list`), group into trades (first buy to flat, pyramid adds folded in), match to logged trades, add unlogged ones as `source='webull'` to answer for.
3. Option price history per trade (1-min bars): fill price, low/high while held, price 15 and 30 min after exit, minutes before/after entry. Webull bars need a paid data subscription that isn't released yet; Alpaca option bars are the fallback.
4. Stats page: early vs late exits and entries, P&L by setup and by feeling.

## Waiting on Derek

- Create the BridgeLaneLabs/tradetracker repo (private) and give the Claude app access.
- Put `WEBULL_APP_KEY` / `WEBULL_APP_SECRET` in the local `.env` (done locally 2026-12-03) and later on the server.
- Define "cushion" for the loss analysis.

## Decisions made (don't re-open)

- Tracking only; the app never places orders.
- In-session entry is minimal: call/put, strike from a grid of 10 above and below SPY, contracts, optional feeling and setup. Premarket read and plan are a once-a-day Morning screen. Reflection happens in the evening Review.
- A trade = one contract from first buy until flat; adds are pyramid legs. Prices are optional when logging; the sync fills them in.
- No login in the app; Cloudflare Access protects UAT and production. Don't use the public Review quick-tunnel link with real data.
- SQLite on a Docker volume (`/data`); needs a backup before real use.

## Ideas / parked

-
