# Trade Tracker — notes for Claude

A Bridge Lane Labs project. Owner: Derek Augustine (Pittsburgh).
Read `README.md` for what it is, `docs/WORKFLOW.md` for how every Bridge Lane Labs project ships, and `docs/HANDOFF.md` for where things stand. Follow the workflow; don't skip stages.

## How Derek wants to work
- Derek follows along in VS Code and approves changes. **Explain what you're about to do before doing it**, in plain words.
- Small steps. One change, show it, then the next.
- **Never commit or push without asking first.** Show `git status` / the diff, then wait for a yes.
- Work on a branch and open a pull request; `main` is protected.
- If something is unclear, ask. Don't guess at business decisions (pricing, names, what a product does).
- When you stop, update `docs/HANDOFF.md`: what's done, what's next, anything waiting on Derek.

## Run and check
- Local: `docker compose up --build -d` → http://localhost:8105 , `/health` → `{"status":"ok"}`
- Review link: VS Code task **Review: start session** (or `review.ps1` / `review.sh`)
- Tests: `pip install -r requirements-dev.txt` once, then `python -m pytest` (what and why: `docs/CI.md`). Add or update a test with each change.
- A change is "done" only when it runs from a fresh clone and CI is green.

## Rules
- No secrets in git. `.env` files stay on the machine that needs them.
- Servers have no open web ports; traffic comes through this project's own Cloudflare Tunnel.
- Pin versions (images, actions, packages). No `latest`.
- Production gets only images that passed UAT, via **Promote to production**. Never rebuild for prod.
- Brand: the product has its own look. Bridge Lane Labs appears only as the small footer credit.
