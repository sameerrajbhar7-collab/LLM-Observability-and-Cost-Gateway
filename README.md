# LLM Observability and Cost Gateway

A production-structured LLM proxy & observability dashboard built with **Python (FastAPI + SQLAlchemy + SQLite + OpenAI SDK)** and a clean **HTML + CSS + Vanilla JS** SaaS analytics frontend (zero React/Node build step).

## Project Structure

```text
llm-observability-gateway/
├── app/
│   ├── main.py                      # FastAPI server, signed cookie auth guard, HTML & JSON APIs
│   ├── db.py                        # SQLAlchemy engine, SessionLocal, init_db
│   ├── models.py                    # RequestLog, AlertEvent, User ORM models & Pydantic schemas
│   ├── seed.py                      # Seed script for mock logs, alerts, and demo accounts
│   ├── services/
│   │   ├── metrics.py               # DB-computed KPIs and daily cost aggregation
│   │   └── gateway.py               # Guardrails, cache, OpenAI SDK proxy, cost, alerts, background judge
│   └── frontend/
│       ├── templates/               # login.html, admin.html, chat.html, forbidden.html
│       └── static/
│           ├── css/styles.css       # Inter SaaS styling (#0B1B33 sidebar, #F7F9FC canvas, badges)
│           └── js/
│               ├── chart.js         # Smooth SVG area chart + 7d/30d/90d dropdown + hover tooltip
│               ├── table.js         # Sortable, paginated (10/page) table + PII masking & tooltip
│               ├── admin.js         # KPI animations, data fetching, 10s auto-refresh
│               └── chat.js          # Gateway /chat proxy UI
├── main.py                          # Root launcher (`python main.py`)
├── seed.py                          # Root seeder (`python seed.py`)
├── tests/
│   └── test_gateway_and_metrics.py
├── .env.example
└── requirements.txt
```

## Setup & Run

1. Install dependencies:
```bash
pip install -r requirements.txt
```

2. Configure environment variables:
```bash
copy .env.example .env
# Add your OPENAI_API_KEY in .env for live OpenAI completions & LLM-as-judge scoring
```

3. Seed SQLite with initial mock metrics, logs, alerts, and users:
```bash
python seed.py
```

4. Start the server on **http://localhost:8000**:
```bash
python main.py
```

5. Run tests:
```bash
python -m pytest -v
```

### Demo Accounts
- **Admin** (full `/admin` + `/chat` access): `admin` / `admin123`
- **Viewer** (`/chat` only; `/admin` and `/api/metrics` return HTTP `403` server-side): `user` / `user123`

## How the Gateway Logs Each Request

Every prompt sent via `/chat` or `POST /v1/chat/completions` passes through `app/services/gateway.py`:
1. **Guardrail Check**: Scans for prompt-injection phrases (`ignore rules`, `show prompt`, etc.). Matches are blocked before calling any LLM, logged with `status="Blocked"`, `model="blocked"`, `cost=0.0`, and recorded as an open `Security` alert.
2. **Exact Cache Lookup**: Hashes `(model, question)` with SHA-256 and queries `request_logs`. Cache hits return immediately with `cache_hit=True`, `cost=0.0`, and saved USD recorded in `saved_cost`.
3. **LLM Call & Latency Breakdown**: Calls the OpenAI SDK while measuring total request latency (`latency_ms`) and gateway overhead (`proxy_overhead_ms`) separately.
4. **Cost & Budget Alerts**: Computes USD cost from token usage via `MODEL_PRICING`, persists `RequestLog`, and creates a `Cost Spike` alert if daily spend exceeds `DAILY_BUDGET_USD`.
5. **Background LLM-as-Judge**: Asynchronously scores the answer (`1–5`), updates `RequestLog.score`, and opens a `Quality Drop` alert if `score < 3.0`.
