"""SQLite database layer for persistent log storage."""

import sqlite3
from datetime import datetime, timezone


def init_db(db_path: str) -> None:
    """Create the logs table if it doesn't exist."""
    db = sqlite3.connect(db_path)
    try:
        db.execute("""
            CREATE TABLE IF NOT EXISTS logs (
                id          INTEGER PRIMARY KEY AUTOINCREMENT,
                timestamp   TEXT    NOT NULL DEFAULT (datetime('now')),
                provider    TEXT    NOT NULL,
                endpoint    TEXT    NOT NULL,
                method      TEXT    NOT NULL,
                model       TEXT,
                request_headers TEXT,
                request_body  TEXT,
                input_tokens  INTEGER DEFAULT 0,
                output_tokens INTEGER DEFAULT 0,
                total_tokens  INTEGER DEFAULT 0,
                response_status INTEGER,
                response_headers TEXT,
                response_body   TEXT,
                total_cost    REAL DEFAULT 0.0,
                error         TEXT
            )
        """)
        db.execute("CREATE INDEX IF NOT EXISTS idx_logs_provider ON logs(provider)")
        db.execute("CREATE INDEX IF NOT EXISTS idx_logs_model ON logs(model)")
        db.execute("CREATE INDEX IF NOT EXISTS idx_logs_timestamp ON logs(timestamp)")
        db.commit()
    finally:
        db.close()


def get_db(db_path: str) -> sqlite3.Connection:
    """Get a database connection with row_factory set."""
    db = sqlite3.connect(db_path)
    db.row_factory = sqlite3.Row
    return db


def store_log(
    db: sqlite3.Connection,
    provider: str,
    endpoint: str,
    method: str,
    model: str | None,
    request_headers: dict,
    request_body: dict,
    input_tokens: int,
    output_tokens: int,
    response_status: int | None,
    response_headers: dict,
    response_body: dict | list | str | None,
    total_cost: float,
    error: str | None = None,
) -> int:
    """Insert a log entry and return its ID."""
    cursor = db.execute(
        """INSERT INTO logs (
            provider, endpoint, method, model,
            request_headers, request_body,
            input_tokens, output_tokens, total_cost,
            response_status, response_headers, response_body, error
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        (
            provider, endpoint, method, model or "",
            _json(request_headers), _json(request_body),
            input_tokens, output_tokens, total_cost,
            response_status, _json(response_headers), _json(response_body), error,
        ),
    )
    db.commit()
    return cursor.lastrowid


def query_logs(
    db: sqlite3.Connection,
    model: str | None = None,
    provider: str | None = None,
    min_tokens: int | None = None,
    max_tokens: int | None = None,
    from_time: str | None = None,
    to_time: str | None = None,
    search: str | None = None,
    limit: int = 100,
    offset: int = 0,
) -> list[dict]:
    """Query logs with optional filters."""
    conditions = []
    params: list = []

    if model:
        conditions.append("model LIKE ?")
        params.append(f"%{model}%")
    if provider:
        conditions.append("provider = ?")
        params.append(provider)
    if min_tokens is not None:
        conditions.append("total_tokens >= ?")
        params.append(min_tokens)
    if max_tokens is not None:
        conditions.append("total_tokens <= ?")
        params.append(max_tokens)
    if from_time:
        conditions.append("timestamp >= ?")
        params.append(from_time)
    if to_time:
        conditions.append("timestamp <= ?")
        params.append(to_time)
    if search:
        conditions.append(
            "(request_body LIKE ? OR response_body LIKE ?)"
        )
        search_term = f"%{search}%"
        params.extend([search_term, search_term])

    where = "WHERE " + " AND ".join(conditions) if conditions else ""
    query = f"SELECT * FROM logs {where} ORDER BY timestamp DESC LIMIT ? OFFSET ?"
    params.extend([limit, offset])

    rows = db.execute(query, params).fetchall()
    return [dict(row) for row in rows]


def _json(value) -> str | None:
    """Serialize a value to JSON, or return None."""
    import json
    if value is None:
        return None
    try:
        return json.dumps(value)
    except (TypeError, ValueError):
        return str(value)
