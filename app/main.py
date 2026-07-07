"""AI API Logger — reverse proxy that logs every request and response."""

from contextlib import asynccontextmanager
from pathlib import Path

import sqlite3
from fastapi import FastAPI, Request, Response
from fastapi.middleware.cors import CORSMiddleware

from app.database import init_db, get_db
from app.proxy import proxy_request
from app.queries import query_logs

DB_PATH = Path(__file__).parent.parent / "logs.db"


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Initialize the database on startup."""
    init_db(str(DB_PATH))
    yield


app = FastAPI(
    title="AI API Logger",
    description="A reverse proxy that logs all AI API requests and responses.",
    version="1.0.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)


# ── Proxy endpoint (catch-all for AI providers) ───────────────────────

@app.api_route("/{path:path}", methods=["GET", "POST", "PUT", "DELETE", "PATCH"])
async def catch_all(request: Request, path: str):
    """Intercept and log all requests to AI providers."""
    return await proxy_request(request, path)


# ── Query endpoints (read your logs) ───────────────────────────────────

@app.get("/api/logs", response_model=None)
async def get_logs(
    request: Request,
    model: str | None = None,
    provider: str | None = None,
    min_tokens: int | None = None,
    max_tokens: int | None = None,
    from_time: str | None = None,
    to_time: str | None = None,
    search: str | None = None,
    limit: int = 100,
    offset: int = 0,
):
    """Query logged requests."""
    return await query_logs(
        model=model,
        provider=provider,
        min_tokens=min_tokens,
        max_tokens=max_tokens,
        from_time=from_time,
        to_time=to_time,
        search=search,
        limit=limit,
        offset=offset,
    )


@app.get("/api/stats")
async def get_stats():
    """Get summary statistics across all logged requests."""
    db = get_db(str(DB_PATH))
    try:
        stats = {}

        # Total requests
        stats["total_requests"] = db.execute(
            "SELECT COUNT(*) FROM logs"
        ).fetchone()[0]

        # Requests by provider
        stats["by_provider"] = [
            dict(row) for row in db.execute(
                "SELECT provider, COUNT(*) as count FROM logs GROUP BY provider"
            ).fetchall()
        ]

        # Requests by model
        stats["by_model"] = [
            dict(row) for row in db.execute(
                "SELECT model, COUNT(*) as count FROM logs GROUP BY model ORDER BY count DESC"
            ).fetchall()
        ]

        # Total tokens (input + output)
        row = db.execute(
            "SELECT COALESCE(SUM(input_tokens), 0) as total_input, "
            "COALESCE(SUM(output_tokens), 0) as total_output, "
            "COALESCE(SUM(total_cost), 0.0) as total_cost "
            "FROM logs"
        ).fetchone()
        stats["total_input_tokens"] = row["total_input"]
        stats["total_output_tokens"] = row["total_output"]
        stats["total_cost_usd"] = row["total_cost"]

        # Time range
        row = db.execute(
            "SELECT MIN(timestamp) as first, MAX(timestamp) as last FROM logs"
        ).fetchone()
        stats["first_request"] = row["first"]
        stats["last_request"] = row["last"]

        return stats
    finally:
        db.close()


@app.get("/api/models")
async def get_models():
    """List all unique models seen in logs."""
    db = get_db(str(DB_PATH))
    try:
        models = [
            dict(row) for row in db.execute(
                "SELECT model, provider, COUNT(*) as count FROM logs GROUP BY model, provider ORDER BY count DESC"
            ).fetchall()
        ]
        return {"models": models}
    finally:
        db.close()


@app.get("/api/logs/{log_id}")
async def get_single_log(log_id: int):
    """Get a single logged request by ID."""
    db = get_db(str(DB_PATH))
    try:
        row = db.execute(
            "SELECT * FROM logs WHERE id = ?", (log_id,)
        ).fetchone()
        if row is None:
            return {"error": "Log entry not found"}, 404
        return dict(row)
    finally:
        db.close()


@app.delete("/api/logs")
async def clear_logs(before: str | None = None):
    """Clear logs, optionally only those before a given timestamp."""
    db = get_db(str(DB_PATH))
    try:
        if before:
            result = db.execute(
                "DELETE FROM logs WHERE timestamp < ?", (before,)
            )
        else:
            result = db.execute("DELETE FROM logs")
        db.commit()
        return {"deleted": result.rowcount}
    finally:
        db.close()
