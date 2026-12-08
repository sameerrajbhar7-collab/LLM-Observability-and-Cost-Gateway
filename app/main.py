import os
import sys
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any, Dict, List, Optional

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from dotenv import load_dotenv
from fastapi import Depends, FastAPI, Form, HTTPException, Request, status
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from itsdangerous import BadSignature, SignatureExpired, URLSafeTimedSerializer
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_db, init_db
from app.models import ChatCompletionPayload, ChatUiResponse, User
from app.seed import seed_database, verify_password
from app.services import metrics
from app.services.gateway import process_gateway_chat

load_dotenv()

FRONTEND_DIR = Path(__file__).resolve().parent / "frontend"
TEMPLATES_DIR = FRONTEND_DIR / "templates"
STATIC_DIR = FRONTEND_DIR / "static"

SESSION_COOKIE = "gw_session"
SESSION_MAX_AGE = 60 * 60 * 12  # 12 hours


def _get_serializer() -> URLSafeTimedSerializer:
    secret = os.getenv("STORAGE_SECRET", "dev-session-secret-change-in-prod")
    return URLSafeTimedSerializer(secret, salt="llm-gateway-auth")


def get_session_user(request: Request) -> Optional[Dict[str, str]]:
    """Decode and verify signed session cookie on the server side."""
    token = request.cookies.get(SESSION_COOKIE)
    if not token:
        return None
    try:
        data = _get_serializer().loads(token, max_age=SESSION_MAX_AGE)
        if isinstance(data, dict) and data.get("username") and data.get("role"):
            return {"username": str(data["username"]), "role": str(data["role"])}
    except (BadSignature, SignatureExpired):
        return None
    return None


def require_admin_api(request: Request) -> Dict[str, str]:
    """Server-side RBAC dependency protecting admin JSON endpoints."""
    user = get_session_user(request)
    if user is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication required.",
        )
    if user["role"] != "admin":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Admin role required.",
        )
    return user


@asynccontextmanager
async def lifespan(application: FastAPI):
    init_db()
    seed_database(reset_logs=False)
    yield


app = FastAPI(
    title="LLM Observability and Cost Gateway",
    version="1.0.0",
    lifespan=lifespan,
)

app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")
templates = Jinja2Templates(directory=str(TEMPLATES_DIR))


# ---------------------------------------------------------------------------
# HTML Page Routes (Server-Side Auth & RBAC)
# ---------------------------------------------------------------------------
@app.get("/", response_class=HTMLResponse, include_in_schema=False)
def root_redirect(request: Request) -> RedirectResponse:
    user = get_session_user(request)
    if user is None:
        return RedirectResponse(url="/login", status_code=status.HTTP_302_FOUND)
    target = "/admin" if user["role"] == "admin" else "/chat"
    return RedirectResponse(url=target, status_code=status.HTTP_302_FOUND)


@app.get("/login", response_class=HTMLResponse, include_in_schema=False)
def login_page(request: Request) -> HTMLResponse:
    user = get_session_user(request)
    if user is not None:
        target = "/admin" if user["role"] == "admin" else "/chat"
        return RedirectResponse(url=target, status_code=status.HTTP_302_FOUND)
    return templates.TemplateResponse(request, "login.html", {"error": None})


@app.post("/login", response_class=HTMLResponse, include_in_schema=False)
def login_submit(
    request: Request,
    username: str = Form(...),
    password: str = Form(...),
    db: Session = Depends(get_db),
) -> HTMLResponse:
    user = db.scalar(select(User).where(User.username == username.strip()))
    if user is None or not verify_password(password, user.password_hash):
        return templates.TemplateResponse(
            request,
            "login.html",
            {"error": "Invalid username or password."},
            status_code=status.HTTP_401_UNAUTHORIZED,
        )

    token = _get_serializer().dumps({"username": user.username, "role": user.role})
    target = "/admin" if user.role == "admin" else "/chat"
    response = RedirectResponse(url=target, status_code=status.HTTP_302_FOUND)
    response.set_cookie(
        key=SESSION_COOKIE,
        value=token,
        max_age=SESSION_MAX_AGE,
        httponly=True,
        samesite="lax",
    )
    return response


@app.get("/logout", include_in_schema=False)
def logout() -> RedirectResponse:
    response = RedirectResponse(url="/login", status_code=status.HTTP_302_FOUND)
    response.delete_cookie(SESSION_COOKIE)
    return response


@app.get("/admin", response_class=HTMLResponse, include_in_schema=False)
def admin_page(request: Request) -> HTMLResponse:
    user = get_session_user(request)
    if user is None:
        return RedirectResponse(url="/login", status_code=status.HTTP_302_FOUND)
    if user["role"] != "admin":
        return templates.TemplateResponse(
            request,
            "forbidden.html",
            {"username": user["username"], "role": user["role"]},
            status_code=status.HTTP_403_FORBIDDEN,
        )
    return templates.TemplateResponse(
        request,
        "admin.html",
        {"username": user["username"], "role": user["role"]},
    )


@app.get("/chat", response_class=HTMLResponse, include_in_schema=False)
def chat_page(request: Request) -> HTMLResponse:
    user = get_session_user(request)
    if user is None:
        return RedirectResponse(url="/login", status_code=status.HTTP_302_FOUND)
    return templates.TemplateResponse(
        request,
        "chat.html",
        {"username": user["username"], "role": user["role"]},
    )


# ---------------------------------------------------------------------------
# FastAPI JSON API Endpoints
# ---------------------------------------------------------------------------
@app.get("/api/health")
def health() -> Dict[str, str]:
    return {"status": "ok"}


@app.get("/api/metrics", dependencies=[Depends(require_admin_api)])
def api_metrics(db: Session = Depends(get_db)) -> Dict[str, Any]:
    """Return DB-computed gateway KPIs (admin-only)."""
    p95_sec, overhead_ms = metrics.p95_latency(db, days=7)
    hit_pct, saved_usd = metrics.cache_hit_rate(db, days=7)
    return {
        "total_cost": metrics.total_cost(db, days=7),
        "cost_change_pct": metrics.cost_change_vs_last_week(db),
        "p95_latency_sec": p95_sec,
        "proxy_overhead_ms": overhead_ms,
        "cache_hit_rate_pct": hit_pct,
        "saved_usd": saved_usd,
        "avg_quality": metrics.avg_quality(db, days=7),
        "open_alerts": metrics.open_alerts(db),
    }


@app.get("/api/cost-per-day", dependencies=[Depends(require_admin_api)])
def api_cost_per_day(
    days: int = 7, db: Session = Depends(get_db)
) -> List[Dict[str, Any]]:
    """Return daily USD spend for 7, 30, or 90 days (admin-only)."""
    safe_days = days if days in (7, 30, 90) else 7
    return metrics.cost_per_day(db, days=safe_days)


@app.get("/api/requests", dependencies=[Depends(require_admin_api)])
def api_requests(
    limit: int = 100, db: Session = Depends(get_db)
) -> List[Dict[str, Any]]:
    """Return recent request logs from SQLite (admin-only)."""
    rows = metrics.recent_requests(db, limit=min(max(1, limit), 500))
    return [
        {
            "id": r.id,
            "question": r.question,
            "model": r.model,
            "cost": float(r.cost or 0.0),
            "latency_ms": float(r.latency_ms or 0.0),
            "score": r.score,
            "status": r.status,
            "cache_hit": r.cache_hit,
            "created_at": r.created_at.isoformat(),
        }
        for r in rows
    ]


@app.post("/v1/chat/completions", response_model=ChatUiResponse)
async def api_chat_completions(
    payload: ChatCompletionPayload,
    db: Session = Depends(get_db),
) -> ChatUiResponse:
    """Auto-routing proxy endpoint; logs full telemetry to SQLite while returning only answer + status."""
    user_messages = [m.content for m in payload.messages if m.role == "user"]
    question = user_messages[-1] if user_messages else payload.messages[-1].content
    result = await process_gateway_chat(
        db,
        question=question,
        temperature=payload.temperature if payload.temperature is not None else 0.3,
    )
    return ChatUiResponse(answer=result.answer, status=result.status)


def start_server() -> None:
    import uvicorn

    init_db()
    seed_database(reset_logs=False)
    port = int(os.getenv("PORT", "8000"))
    uvicorn.run(app, host="0.0.0.0", port=port)


if __name__ == "__main__":
    start_server()
