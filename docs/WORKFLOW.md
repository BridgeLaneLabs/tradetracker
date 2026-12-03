# Bridge Lane Labs — how a project ships

Every project follows the same path. No step is skipped, and each one has a clear "done when".
(This file is the same in every repo; the master copy lives in the BridgeLaneLabs project template.)

| # | Stage | Where | Who looks | Done when |
|---|---|---|---|---|
| 1 | **Build & review locally** | Your PC, Docker | You | `docker compose up --build -d` runs from a fresh clone; the site works at its local address; `/health` returns ok |
| 2 | **Commit & push** | GitHub (BridgeLaneLabs org) | You | Work is on a branch, pushed, with a pull request; CI is green |
| 3 | **Review link** (informal) | Your PC or the test server, Cloudflare quick tunnel | You and the customer | Customer has poked at it; fixes are looped back through steps 1–2 |
| 4 | **UAT** (formal) | Test server, stable URL behind Cloudflare Access login | Customer | Customer signs off that it meets their requirements. Note the commit they approved. |
| 5 | **Production** | Prod server via named Cloudflare Tunnel | Everyone | **Promote to production** run for the approved commit; the same image (not rebuilt) is live; `/health` ok |

## Rules

- **Nothing reaches a server without passing step 1.** If it doesn't run locally from a fresh clone, it doesn't ship.
- **The customer approves a build, not a description.** What passes UAT is exactly what goes to production.
- **Servers have no open web ports.** All traffic arrives through Cloudflare Tunnel.
- **Secrets never go in git.** They live in `.env` files on the machine that needs them.
- **Rollback = promote the previous approved commit.**

## VS Code tasks (Ctrl+Shift+P → Tasks: Run Task)

| Task | Stage |
|---|---|
| Local: start / stop | 1 |
| Review: start session / show link / end session | 3 |
| Ship: open pull request / watch CI | 2 |
| UAT: open | 4 |
| Prod: promote to production (asks for the commit and a yes) / Prod: status | 5 |

## Servers

| Name | Role | Notes |
|---|---|---|
| `bll-prod-01` | Production | Oracle A1, 1 OCPU / 6 GB, Ubuntu 24.04 |
| existing Oracle server | Test / review / UAT | Oracle A1, 1 OCPU / 6 GB |

Servers are built with `server/bootstrap.sh` (in the `bridgelanelabs-web` repo).

## Addresses and local ports

| Stage | Address pattern | Example |
|---|---|---|
| Local | `http://localhost:<port>` (registry below) | http://localhost:8100 |
| Review | random Cloudflare quick-tunnel link | `https://some-words.trycloudflare.com` |
| UAT | `uat-<project>.bridgelanelabs.com`, always under bridgelanelabs.com, even for products with their own domain (one level only, for the free certificate) | `uat.bridgelanelabs.com`, `uat-dentlines.bridgelanelabs.com` |
| Production | the product's own domain or `<project>.bridgelanelabs.com` | `bridgelanelabs.com`, `spadesys.net`, `dentlines.bridgelanelabs.com` |

**Local port registry** (one per project, so they can all run at once):

| Port | Repo |
|---|---|
| 8100 | bridgelanelabs-web |
| 8101 | spadesys-web |
| 8102 | dentlines-web |
| 8103 | rantface-web |
| 8104 | diyreal-web |
| 8105 | tradetracker |

Products with their own domain also get a redirect from `<project>.bridgelanelabs.com` (Cloudflare redirect rule).

## Deploy pipeline

Build once, promote the same image. Servers pull updates; nothing pushes into a server.

| When | What happens | Where |
|---|---|---|
| Push a branch / open a PR | CI builds the image and checks `/health`. Red = it can't merge. | GitHub |
| Merge to `main` | The image is pushed to GHCR as `ghcr.io/bridgelanelabs/<repo>:sha-<commit>` and tagged `uat` | GitHub → GHCR |
| Every minute | The test server pulls a new `uat` image and restarts. UAT address shows it. | Test server |
| Customer signs off | **Promote to production** for that commit: retags the same image `prod`, no rebuild. | GitHub → GHCR |
| Every minute | The prod server pulls a new `prod` image and restarts. | Prod server |

Each project on a server has a folder `/opt/bll/<project>/` holding only `compose.prod.yaml` and `.env` (`TUNNEL_TOKEN`, `IMAGE_TAG=uat` or `prod`), and its own tunnel container, so projects never share a router or network.

## Cloudflare setup (once per project, per environment)

1. **Tunnel:** Networking → Tunnels → Create, type Cloudflared, named `<project>-uat` or `<project>-prod`. Copy the token (Docker install command, everything after `--token`) into that server's `.env`. Never into git or a chat.
2. **Route** on that tunnel: Published application, the address from the table above, service `http://web:8000`. Cloudflare creates the DNS record.
3. **UAT only, add a login:** Zero Trust → Access → Applications → Self-hosted, the UAT address, policy allowing your and the customer's emails (one-time PIN).

Cloudflare provides HTTPS; servers never get certificates. Free plan: Access allows up to 50 people.

## Standard extras (every project, from day one)

- **Protect `main`:** changes arrive only by pull request, and CI must pass.
- **Pin versions:** exact image, action and package versions, never `latest`.
- **Alerts:** an uptime check on each production address, plus a message when a deploy fails.
- **Backups:** for any project that stores data.

## New repositories

- **Start from the template:** BridgeLaneLabs project template → Use this template, then run `init.ps1`.
- **Owner:** the BridgeLaneLabs org, never a personal account.
- **Name:** short, lowercase, dashes, product first: `bridgelanelabs-web`, `dentlines-web`, `spadesys-api`.
- **Description:** one line on what it is and what it's built with.
- **Visibility:** public by default; private only while a work in progress.
- **License:** none by default (readable, not reusable). Add MIT only for code meant to be reused, and exclude brand assets and photos.
- **Add it** to the Claude GitHub app's repository list (org Settings → GitHub Apps → Claude → Configure) if Claude should open pull requests there.
