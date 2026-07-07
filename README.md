# AI API Logger

A lightweight reverse proxy that logs **every** request and response to AI providers — OpenAI, Anthropic, Google, Mistral, Groq, etc.

Stores everything in SQLite so you can query:
- Which models are being used and how often
- Token counts (input + output) per request
- Estimated costs in USD
- Full request/response bodies for debugging

## Quick Start (Docker)

```bash
docker compose up -d
```

Proxy starts on `http://localhost:8091`.

## Usage

### Point your AI client at the proxy

Replace the API base URL with `http://localhost:8091/v1`:

```python
# Instead of:
openai = OpenAI(base_url="https://api.openai.com/v1")

# Use:
openai = OpenAI(base_url="http://localhost:8091/v1")
```

Same for Anthropic, Google, etc. — just point at the proxy and it forwards + logs automatically.

### Query your logs

```bash
# All requests
curl http://localhost:8091/api/logs

# Filter by model
curl "http://localhost:8091/api/logs?model=claude"

# Filter by provider
curl "http://localhost:8091/api/logs?provider=anthropic"

# Stats dashboard
curl http://localhost:8091/api/stats

# List all models seen
curl http://localhost:8091/api/models
```

### API Reference

| Endpoint | Method | Description |
|---|---|---|
| `/{path:path}` | ANY | Catch-all proxy — logs and forwards all requests |
| `/api/logs` | GET | Query logged requests (filters: model, provider, min_tokens, max_tokens, from_time, to_time, search) |
| `/api/logs/{id}` | GET | Get a single log entry by ID |
| `/api/stats` | GET | Summary: total requests, by provider/model, token totals, cost |
| `/api/models` | GET | List all unique models with counts |
| `/api/logs` | DELETE | Clear logs (optional `?before=2025-01-01` to clear before a date) |

### Configuration (`config.yaml`)

```yaml
listen_port: 8091
database_path: "logs.db"
intercept:
  - openai.com
  - api.anthropic.com
  # ... add or remove providers
max_body_size: 1048576  # 1MB, bodies larger than this get truncated
```

## Supported Providers

| Provider | Domain | Models Detected |
|---|---|---|
| OpenAI | `openai.com` | gpt-4o, gpt-4, gpt-3.5-turbo, o1, etc. |
| Anthropic | `api.anthropic.com` | claude-sonnet, claude-opus, claude-haiku |
| Google | `generativelanguage.googleapis.com` | gemini-2.0, gemini-2.5, gemini-1.5 |
| Mistral | `api.mistral.ai` | mistral-large, mixtral |
| Groq | `api.groq.com` | llama-3.1, mixtral, gemma |

## Cost Estimation

The proxy estimates costs based on publicly available per-1M-token pricing for each model. Costs are stored in USD and queryable via `/api/stats`.

## Local Development (no Docker)

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
uvicorn app.main:app --reload
```
