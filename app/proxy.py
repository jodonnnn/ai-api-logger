"""Reverse proxy that intercepts, logs, and forwards AI API requests."""

import json
from datetime import datetime, timezone

import httpx
from fastapi import Request, Response
from starlette.responses import JSONResponse

from app.database import get_db, store_log


# Known AI provider patterns — maps URL prefixes to provider names
PROVIDER_MAP = {
    "openai.com": "openai",
    "api.anthropic.com": "anthropic",
    "generativelanguage.googleapis.com": "google",
    "api.mistral.ai": "mistral",
    "api.groq.com": "groq",
    "inference.aws.amazon.com": "aws-bedrock",
}

# Approximate per-1M-token costs (input / output) for cost estimation
MODEL_PRICING = {
    # OpenAI
    "gpt-4o": (2.50, 10.00),
    "gpt-4o-mini": (0.15, 0.60),
    "gpt-4-turbo": (10.00, 30.00),
    "gpt-4": (30.00, 60.00),
    "gpt-3.5-turbo": (0.50, 1.50),
    "o1": (15.00, 60.00),
    "o1-mini": (3.00, 12.00),
    "o3-mini": (1.10, 4.40),
    # Anthropic
    "claude-sonnet-4-20250514": (3.00, 15.00),
    "claude-sonnet-4-20250514-1": (3.00, 15.00),
    "claude-sonnet-4-20250514-2": (3.00, 15.00),
    "claude-sonnet-4-20250514-20250709": (3.00, 15.00),
    "claude-opus-4-20250514": (15.00, 75.00),
    "claude-opus-4-0-20250514": (15.00, 75.00),
    "claude-3-5-sonnet-20241022": (3.00, 15.00),
    "claude-3-5-haiku-20241022": (0.80, 4.00),
    "claude-3-opus-20240229": (15.00, 75.00),
    "claude-3-haiku-20240307": (0.25, 1.25),
    "claude-3-sonnet-20240229": (3.00, 15.00),
    # Google
    "gemini-2.0-flash": (0.10, 0.30),
    "gemini-2.5-pro": (1.25, 7.50),
    "gemini-2.5-pro-preview-0506": (1.25, 7.50),
    "gemini-2.5-pro-preview-02-05": (1.25, 7.50),
    "gemini-2.5-pro-preview-04-17": (1.25, 7.50),
    "gemini-2.5-pro-preview-05-06": (1.25, 7.50),
    "gemini-2.0-flash-lite": (0.075, 0.30),
    "gemini-1.5-pro": (1.25, 3.75),
    "gemini-1.5-flash": (0.075, 0.30),
    # Mistral
    "mistral-large-latest": (2.00, 6.00),
    "mistral-small-latest": (0.20, 0.60),
    "open-mistral-7b": (0.25, 0.25),
    "open-mixtral-8x7b": (0.70, 0.70),
    # Groq
    "llama-3.1-8b-instant": (0.05, 0.08),
    "llama-3.1-70b-versatile": (0.59, 0.79),
    "llama-3.1-405b-reasoning": (8.00, 8.00),
    "llama-3.3-70b-versatile": (0.59, 0.79),
    "mixtral-8x7b-32768": (0.24, 0.24),
    "gemma-7b-it": (0.10, 0.10),
}


async def proxy_request(request: Request, path: str) -> Response:
    """Intercept the request, log it, forward to the real provider."""

    # Build the target URL
    original_url = str(request.url)
    target_url = _resolve_target(original_url, path)
    if target_url is None:
        return JSONResponse(
            {"error": "Unknown or unsupported AI provider endpoint"}, status_code=400
        )

    # Read the request body
    body_bytes = await request.body()
    try:
        body = json.loads(body_bytes) if body_bytes else {}
    except (json.JSONDecodeError, TypeError):
        body = None

    # Extract provider and model from the URL / body
    provider, model = _identify_provider(target_url, body)

    # Forward the request to the real provider
    start = datetime.now(timezone.utc)
    try:
        async with httpx.AsyncClient(timeout=300) as client:
            response = await client.request(
                method=request.method,
                url=target_url,
                headers=_filter_headers(dict(request.headers)),
                content=body_bytes,
            )

        resp_body = response.text
        try:
            resp_json = json.loads(resp_body)
        except (json.JSONDecodeError, TypeError):
            resp_json = resp_body

        # Extract token counts from response (OpenAI / Anthropic format)
        input_tokens, output_tokens = _extract_tokens(
            provider, resp_json, body
        )

        # Estimate cost
        total_cost = _estimate_cost(
            provider, model, input_tokens, output_tokens
        )

    except httpx.HTTPError as e:
        resp_json = {"error": str(e)}
        input_tokens, output_tokens = 0, 0
        total_cost = 0.0

    end = datetime.now(timezone.utc)

    # Store in database
    db = get_db(str(_get_db_path()))
    try:
        log_id = store_log(
            db=db,
            provider=provider,
            endpoint=path,
            method=request.method,
            model=model,
            request_headers=_filter_headers(dict(request.headers)),
            request_body=body,
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            response_status=response.status_code if 'response' in dir() else None,
            response_headers=dict(response.headers) if 'response' in dir() else {},
            response_body=resp_json,
            total_cost=total_cost,
        )
    finally:
        db.close()

    # Return the original response to the client
    return Response(
        content=resp_body,
        status_code=response.status_code if 'response' in dir() else 502,
        headers=dict(response.headers) if 'response' in dir() else {},
    )


def _get_db_path():
    """Return the path to the SQLite database."""
    from pathlib import Path
    return Path(__file__).parent.parent / "logs.db"


def _resolve_target(original_url: str, path: str) -> str | None:
    """Map a proxied URL to the real provider endpoint."""
    # If the request already goes through our proxy, extract the target URL
    forwarded_url = None
    for header_name in ["x-forwarded-url", "x-ai-target"]:
        forwarded_url = None  # handled via query param or path rewrite

    # Default: assume the proxied URL IS the target (proxy rewrites paths)
    return original_url


def _identify_provider(url: str, body: dict | None) -> tuple[str, str | None]:
    """Determine the AI provider and model from URL + body."""
    provider = "unknown"
    model = None

    for domain, name in PROVIDER_MAP.items():
        if domain in url:
            provider = name
            break

    # Try to extract model from request body
    if body:
        if provider == "openai":
            model = body.get("model")
        elif provider == "anthropic":
            model = body.get("model")
        elif provider == "google":
            # Google uses endpoint path for model selection
            model_match = url.split("/models/")[-1].split("?")[0] if "/models/" in url else None
            model = model_match or body.get("model")

    return provider, model


def _extract_tokens(
    provider: str, response_body: dict | list | str, request_body: dict | None
) -> tuple[int, int]:
    """Extract token counts from the response (if available)."""
    input_tokens = 0
    output_tokens = 0

    if not isinstance(response_body, dict):
        return 0, 0

    if provider == "openai":
        usage = response_body.get("usage", {})
        input_tokens = usage.get("prompt_tokens", 0)
        output_tokens = usage.get("completion_tokens", 0)

    elif provider == "anthropic":
        usage = response_body.get("usage", {})
        input_tokens = usage.get("input_tokens", 0)
        output_tokens = usage.get("output_tokens", 0)

    elif provider == "google":
        usage = response_body.get("usageMetadata", {})
        input_tokens = usage.get("promptTokenCount", 0)
        output_tokens = usage.get("candidatesTokenCount", 0)

    return input_tokens, output_tokens


def _estimate_cost(
    provider: str, model: str | None, input_tokens: int, output_tokens: int
) -> float:
    """Estimate the cost of a request based on model pricing."""
    if not model:
        return 0.0

    # Try exact match first, then partial match
    pricing = MODEL_PRICING.get(model)
    if not pricing:
        # Try to find a matching model pattern
        for key, price in MODEL_PRICING.items():
            if key in model or model in key:
                pricing = price
                break

    if not pricing:
        return 0.0

    input_cost_million, output_cost_million = pricing
    cost = (input_tokens / 1_000_000) * input_cost_million
    cost += (output_tokens / 1_000_000) * output_cost_million
    return round(cost, 8)


def _filter_headers(headers: dict) -> dict:
    """Remove sensitive headers before logging."""
    sensitive = {"authorization", "x-api-key", "api-key"}
    return {k: v for k, v in headers.items() if k.lower() not in sensitive}
