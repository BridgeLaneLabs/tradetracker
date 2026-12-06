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

## Addresses

| Stage | Address pattern | Example |
|---|---|---|
| Local | the production address with `.localhost` in place of the ending, through the shared proxy | `dentlines.bridgelanelabs.localhost`, `spadesys.localhost` |
| Review | random Cloudflare quick-tunnel link | `https://some-words.trycloudflare.com` |
| UAT | `uat-<project>.bridgelanelabs.com`, always under bridgelanelabs.com, even for products with their own domain (one level only, for the free certificate) | `uat.bridgelanelabs.com`, `uat-dentlines.bridgelanelabs.com` |
| Production | the product's own domain or `<project>.bridgelanelabs.com` | `bridgelanelabs.com`, `spadesys.net`, `dentlines.bridgelanelabs.com` |

**Local:** every project runs behind one shared nginx-proxy (`D:\dev\dev-proxy`, on 127.0.0.1:80). A project publishes no ports; its `compose.yaml` joins the `dev-proxy` network and sets `VIRTUAL_HOST` to its address, so there's no port list to keep. Start the proxy once with `docker compose up -d` in `D:\dev\dev-proxy`.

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

**Setting up a folder on the server (once per project, per environment):**

```bash
mkdir -p /opt/bll/<project>-uat && cd /opt/bll/<project>-uat        # prod: /opt/bll/<project>
curl -fsSLO https://raw.githubusercontent.com/BridgeLaneLabs/<repo>/main/compose.prod.yaml
printf 'COMPOSE_PROJECT_NAME=<project>-uat\nIMAGE_TAG=uat\nTUNNEL_TOKEN=\n' > .env && chmod 600 .env && nano .env
docker compose -f compose.prod.yaml up -d && sleep 10 && docker compose -f compose.prod.yaml logs tunnel | grep -i registered
```

`curl` only downloads the compose file, once. After that, updates are pulls. `COMPOSE_PROJECT_NAME` must differ between UAT and prod (`<project>-uat` / `<project>`): `compose.prod.yaml` sets a fixed `name:`, so without it the two would replace each other's containers on the same server.

## Cloudflare setup (once per project, per environment)

1. **Tunnel:** Networking → Tunnels → Create, type Cloudflared, named `<project>-uat` or `<project>-prod`. Copy the token (Docker install command, everything after `--token`) into that server's `.env`. Never into git or a chat.
2. **Route** on that tunnel: Published application, the address from the table above, service `http://web:8000`. Cloudflare creates the DNS record.
3. **UAT only, add a login:** Zero Trust → Access → Applications → Self-hosted, the UAT address, policy allowing your and the customer's emails (one-time PIN).

Cloudflare provides HTTPS; servers never get certificates. Free plan: Access allows up to 50 people.

**Gotchas we've hit (check these first):**

- **"I never got my login code."** Cloudflare only emails a code to addresses in the Access policy's **Include → Emails** list. Anyone else still sees "code sent" but gets nothing (on purpose, so outsiders can't probe who's allowed). Before you send a customer the UAT link, add their email to the policy. To check an attempt: **Logs → Access**. Codes come from `noreply@notify.cloudflare.com` and can land in spam or Gmail's Promotions/Updates tab.
- **Still seeing the old page after setting up a new tunnel.** An address can only be on one tunnel. If it was a route on another tunnel (for example a coming-soon page on bridgelanelabs-web), delete it there first: **Networking → Tunnels → old tunnel → Routes**. Then add it on the new one. If adding says the DNS record already exists, delete that CNAME under **DNS → Records** and add the route again.
- **Already signed in.** One Access sign-in covers every UAT address for about a day. Use a private window to see what a customer sees.

## Standard extras (every project, from day one)

- **Protect `main`:** changes arrive only by pull request, and CI must pass.
- **Pin versions:** exact image, action and package versions, never `latest`.
- **Alerts:** an uptime check on each production address, plus a message when a deploy fails.
- **Backups:** for any project that stores data.

## New repositories

- **Start from the template:** BridgeLaneLabs project template → Use this template, then run `init.ps1`.
- **Owner:** the BridgeLaneLabs org, never a personal account.
- **One product = one folder = one repo**, named after the product: `spadesys`, `dentlines`, `rantface`. `D:\dev` mirrors the org. (`bridgelanelabs-web` is the company's own site.)
- **The landing page lives inside the product**, as one more part (e.g. `spadesys/landing/` next to `api/` and `web/`). For a small product the landing page and the app can be the same site.
- **Description:** one line on what it is and what it's built with.
- **Visibility:** public by default; private only while a work in progress. A private repo can still have a live landing page.
- **License:** none by default (readable, not reusable). Add MIT only for code meant to be reused, and exclude brand assets and photos.
- **Add it** to the Claude GitHub app's repository list (org Settings → GitHub Apps → Claude → Configure) if Claude should open pull requests there.
