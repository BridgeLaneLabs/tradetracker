# Project Template

One or two plain sentences: what it is and who it's for.

**Production:** https://project-template.bridgelanelabs.com · **UAT:** https://uat-project-template.bridgelanelabs.com (login required)

## Run it locally

Needs only [Docker Desktop](https://www.docker.com/products/docker-desktop/).

```bash
docker compose up --build -d
```

Open **http://localhost:8199**. Health check: `/health` → `{"status":"ok"}`. Stop: `docker compose down`.

In VS Code, everything is under **Ctrl+Shift+P → Tasks: Run Task** (Local, Review, Ship, UAT, Prod).

## Share a work-in-progress link

**Review: start session** (VS Code task) or `.\review.ps1`: a temporary public link to your local copy. Edits in `site/` show on refresh. **Review: end session** closes it.

## How it ships

Local → pull request → UAT (customer signs off) → **Promote to production**. Full process: [`docs/WORKFLOW.md`](docs/WORKFLOW.md).

| Path | What |
|---|---|
| `site/` | The page(s) |
| `app/main.py` | FastAPI: serves `site/` and `/health`; add API routes here |
| `Dockerfile` | Python 3.12 slim, non-root, built-in health check |
| `compose.yaml` | Local run (bound to 127.0.0.1) |
| `compose.review.yaml`, `review.ps1`, `review.sh` | Review sessions with a quick-tunnel link |
| `compose.prod.yaml`, `.env.example` | What the servers run: the GitHub-built image + its Cloudflare Tunnel |
| `.github/workflows/` | CI (build check, publish image) and Promote to production |
| `.vscode/tasks.json` | The workflow as VS Code tasks |
| `CLAUDE.md`, `docs/HANDOFF.md` | Notes for Claude: how we work, and where things stand |

---

## Using this template (delete this section after)

1. In GitHub: open the template repo → **Use this template → Create a new repository** (owner BridgeLaneLabs, name per `docs/WORKFLOW.md`).
2. Clone it to `D:\dev\<name>` and open it in VS Code.
3. Run `powershell -ExecutionPolicy Bypass -File .\init.ps1`. It asks for the repo name, product name, local port and production address, and fills them in everywhere.
4. Review the changes in Source Control, delete `init.ps1` and `init.sh`, write the real description above, commit.
5. `docker compose up --build -d` and check the local address. Then follow `docs/WORKFLOW.md` from step 2.
