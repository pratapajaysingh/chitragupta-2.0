"""Main FastAPI application for Chitragupta."""

from contextlib import asynccontextmanager
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from .vault.notes import ReviewUnavailable
from .agents.report_integrity import InvalidReport
from fastapi.staticfiles import StaticFiles
from pathlib import Path

from .storage import ensure_dirs
from .db import init_db
from .routers import (
    auth_router,
    cases_router,
    evidence_router,
    ledger_router,
    admin_router,
    agent_router,
)
from .routers import vault_router
from .routers import frontend_router
from .vault.consumer import start_poller, stop_poller
from .config import get_settings


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Application lifespan: startup and shutdown."""
    # Startup
    ensure_dirs()
    init_db()
    if get_settings().vault_autosync:
        start_poller()
    yield
    # Shutdown
    stop_poller()


app = FastAPI(title="Chitragupta", lifespan=lifespan)

@app.exception_handler(InvalidReport)
async def invalid_report(request, exc):
    return JSONResponse(status_code=409, content={"detail": str(exc)})


@app.exception_handler(ReviewUnavailable)
async def incomplete_review(request, exc):
    return JSONResponse(
        status_code=503, headers={"Retry-After": "1"},
        content={"detail": "Review incomplete. A case note could not be read. Retry after checking vault access."},
    )


# CORS — allow all origins for dev; tighten in production
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Include routers
app.include_router(auth_router.router)
app.include_router(cases_router.router)
app.include_router(evidence_router.router)        # /cases/{case_id}/evidence
app.include_router(evidence_router.evidence_router)  # /evidence/{file_id}/...
app.include_router(ledger_router.router)
app.include_router(admin_router.router)
app.include_router(vault_router.router)
app.include_router(agent_router.router)
from .routers import identity_router
app.include_router(identity_router.router)
from .routers import media_router
app.include_router(media_router.router)

# Frontend routes must come LAST (catch-all for / and named pages)
app.include_router(frontend_router.router)

# Serve static files (bridge.js, etc.)
_static_dir = Path(__file__).resolve().parent / "static"
app.mount("/static", StaticFiles(directory=str(_static_dir)), name="static")


@app.get("/health")
def health() -> dict[str, str]:
    """Health check endpoint."""
    return {"status": "ok"}
