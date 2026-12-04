"""
API only (the UI lives in ../frontend).   Run:  uvicorn app:app --reload

GET /health                      liveness check
GET /api/research?question=...   streams progress as Server-Sent Events:
    {"type": "step",   "node": "planner", "detail": "...", "data": {...}, "t": 3.2}
                                                              one per finished node; data is
                                                              structured, t = seconds since start
    {"type": "report", "text": "# Markdown report..."}        the final answer
    {"type": "error",  "message": "..."}                      if something went wrong
"""

import json
import logging
import os
import time
from functools import lru_cache

from dotenv import load_dotenv

load_dotenv()

from fastapi import FastAPI, Query  # noqa: E402
from fastapi.middleware.cors import CORSMiddleware  # noqa: E402
from fastapi.responses import StreamingResponse  # noqa: E402

from agent import build_default_graph, describe_data, describe_update, stream_research  # noqa: E402

log = logging.getLogger(__name__)

app = FastAPI(title="Research Agent API")

# The browser only lets the Next.js app (a different origin) call this API if we
# say so. Comma-separated list in .env, e.g. FRONTEND_ORIGINS=https://myapp.vercel.app
DEFAULT_ORIGINS = "http://localhost:3000,https://agenza-research.vercel.app"
ALLOWED_ORIGINS = [
    o.strip().rstrip("/") for o in os.getenv("FRONTEND_ORIGINS", DEFAULT_ORIGINS).split(",") if o.strip()
]
app.add_middleware(CORSMiddleware, allow_origins=ALLOWED_ORIGINS, allow_methods=["GET"], allow_headers=["*"])


@lru_cache(maxsize=1)
def get_graph():
    """Build the graph once, on first request (tests replace this function)."""
    return build_default_graph()


def sse(payload: dict) -> str:
    return f"data: {json.dumps(payload)}\n\n"


@app.get("/")
def root():
    return {"name": "Research Agent API", "docs": "/docs", "health": "/health"}


@app.get("/health")
def health():
    return {"status": "ok"}


@app.get("/api/research")
def research(question: str = Query(..., min_length=5, max_length=500)):
    def events():
        report = ""
        started = time.monotonic()
        try:
            for node, update in stream_research(get_graph(), question):
                yield sse(
                    {
                        "type": "step",
                        "node": node,
                        "detail": describe_update(node, update),
                        "data": describe_data(node, update),
                        "t": round(time.monotonic() - started, 1),
                    }
                )
                if node == "writer":
                    report = update["report"]
            yield sse({"type": "report", "text": report})
        except Exception:
            # Details go to the server log, not to the browser.
            log.exception("research run failed")
            yield sse({"type": "error", "message": "Something went wrong while researching. Check the server logs."})

    return StreamingResponse(events(), media_type="text/event-stream", headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})