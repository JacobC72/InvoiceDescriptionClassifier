"""HTTP service for the resolver.

    uv run uvicorn resolver.serve.app:app            # http://127.0.0.1:8000/ (/docs: API)

    GET  /             the reviewer page (static/: paste lines, pick codes)
    GET  /healthz     liveness, versions and this process's LLM spend
    POST /v1/resolve   a batch of invoice lines -> ASSIGN / REVIEW / NO_MATCH per line
    POST /v1/feedback  a reviewer's chosen code for a line, for the phase 7 learning loop

The catalogue and matcher load once, at startup. LLM failures and a spent budget give
rules-only answers marked `fallback: true`, never a 500. Invoice text is never logged:
feedback goes to data/feedback/ (gitignored), and uvicorn's access log holds paths only.
"""

import json
import threading
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from resolver.llm.config import ROOT
from resolver.serve.schemas import (
    Feedback,
    FeedbackAck,
    Health,
    ResolveRequest,
    ResolveResponse,
)
from resolver.serve.service import Resolver

FEEDBACK_PATH = ROOT / "data" / "feedback" / "feedback.jsonl"
STATIC_DIR = Path(__file__).parent / "static"  # the reviewer page


def create_app(resolver: Resolver | None = None, feedback_path: Path = FEEDBACK_PATH) -> FastAPI:
    """resolver: inject one (tests use a fake LLM); by default it is built at startup."""

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        app.state.resolver = resolver if resolver is not None else Resolver()
        yield

    app = FastAPI(title="Invoice product code resolver", lifespan=lifespan)
    app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")
    feedback_lock = threading.Lock()

    @app.get("/", include_in_schema=False)
    def page() -> FileResponse:
        return FileResponse(STATIC_DIR / "index.html")

    def get(request: Request) -> Resolver:
        r = request.app.state.resolver
        assert isinstance(r, Resolver)
        return r

    @app.get("/healthz")
    def healthz(request: Request) -> Health:
        r = get(request)
        return Health(
            status="ok",
            versions=r.versions,
            llm_run_spend_usd=r.run_spend_usd,
            llm_run_cap_usd=r.run_cap_usd,
        )

    @app.post("/v1/resolve")
    def resolve(body: ResolveRequest, request: Request) -> ResolveResponse:
        r = get(request)
        return ResolveResponse(
            versions=r.versions,
            results=[r.resolve(line.text, line.id) for line in body.lines],
        )

    @app.post("/v1/feedback")
    def feedback(body: Feedback, request: Request) -> FeedbackAck:
        r = get(request)
        if body.chosen_code is not None and not r.is_code(body.chosen_code):
            raise HTTPException(status_code=422, detail="chosen_code is not in the catalogue")
        record = {
            "at": datetime.now(UTC).isoformat(),
            **body.model_dump(mode="json"),
            "versions": r.versions.model_dump(),
        }
        with feedback_lock:
            feedback_path.parent.mkdir(parents=True, exist_ok=True)
            with feedback_path.open("a", encoding="utf-8") as f:
                f.write(json.dumps(record) + "\n")
        return FeedbackAck(stored=True)

    return app


app = create_app()
