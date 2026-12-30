# What works for me: which data matters, and how to fill it

Short "what and why" for judging Deke's trades. Written 2026-12-06.

## Where the data stands
- **Fills:** done. 500 trades (Jun 9 – Dec 2, 2026) loaded from the Webull export on the PC (`scripts/import_webull_json.py`). Expired positions close at $0.
- **Price bars:** done on PR #7 (Alpaca 1-minute bars for every trade, local Analysis tab).
- **The human part:** missing. The 500 backfilled trades have no setup, feeling or review, so "By setup" and "By feeling" only show "No setup / Not logged".

## Three kinds of fields

| Kind | Fields | Who fills it |
|---|---|---|
| **Free, from fills** | time of day, weekday, hold time, contracts, pyramiding, calls vs puts, ticker, days to expiry, sold vs rode to expiry, trade number of the day, after a win or a loss | The app, for all 500 trades. No typing. |
| **Free, from price bars** | high/low while held, price 15 and 30 min after exit (early vs late exits) | The app (PR #7). |
| **Only Deke knows** | setup, feeling at entry and exit, went right / went wrong | Deke, on the phone |

## Why these
- The free fields answer the questions that usually matter most first: *Do 0DTEs pay me? Does my 4th trade of the day lose? Do I trade worse right after a loss (revenge)? Do positions I ride to expiry wipe out my wins?*
- **Setup** is the most valuable typed field: it's the "what I'm repeating". It's one tap.
- **Feelings** are only honest when logged live. Don't backfill them from memory for old trades; they'd tell you a story, not the truth.

## How to fill the gap (fastest first)
1. **Read the free breakdowns** on the Stats tab (this PR adds five). Nothing to type.
2. **Tag setups for recent trades only**, from memory: the last 3–4 weeks, one tap each in Tickets. Older trades stay "No setup".
3. **From now on, log live** (five taps) and do the evening review. In a month there's enough honest data for setup and feeling.
