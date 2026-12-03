"""Project Template: serves the site/ folder plus a /health check."""
from pathlib import Path

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

SITE_DIR = Path(__file__).resolve().parent.parent / "site"

app = FastAPI(title="Project Template", docs_url=None, redoc_url=None, openapi_url=None)


@app.get("/health")
def health() -> dict:
    """Used by Docker, CI and the servers to confirm the app is up."""
    return {"status": "ok"}


# Everything else is the static site. Add API routes above this line.
app.mount("/", StaticFiles(directory=SITE_DIR, html=True), name="site")
