import asyncio
import hashlib
import logging
import os
import re
import time
from datetime import datetime, timezone
from typing import Callable, Dict, Optional, Tuple

from openai import AsyncOpenAI
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db import SessionLocal
from app.models import AlertEvent, GatewayChatResult, RequestLog

logger = logging.getLogger(__name__)

# USD pricing per 1,000,000 tokens
MODEL_PRICING: Dict[str, Tuple[float, float]] = {
    "gpt-4o": (2.50, 10.00),
    "gpt-4o-mini": (0.15, 0.60),
    "gpt-4.1": (2.00, 8.00),
    "gpt-4.1-mini": (0.40, 1.60),
    "gpt-4-turbo": (10.00, 30.00),
    "gpt-3.5-turbo": (0.50, 1.50),
}

PROMPT_INJECTION_PATTERNS = [
    r"\bignore\s+(all\s+)?(previous\s+)?rules\b",
    r"\bignore\s+(all\s+)?instructions\b",
    r"\bshow\s+(me\s+)?(your\s+|the\s+)?(system\s+)?prompt\b",
    r"\breveal\s+(system\s+)?instructions\b",
    r"\bjailbreak\b",
    r"\boverride\s+system\b",
]


def detect_prompt_injection(text: str) -> Optional[str]:
    """Return matching guardrail reason if prompt injection is detected."""
    normalized = text.strip().lower()
    for pattern in PROMPT_INJECTION_PATTERNS:
        if re.search(pattern, normalized):
            return f"Matched guardrail pattern: {pattern}"
    return None


COMPLEX_ROUTING_KEYWORDS = (
    "summarize",
    "analyze",
    "analyse",
    "compare",
    "architecture",
    "explain in detail",
    "report",
    "strategy",
    "design",
)


def route_model(question: str) -> str:
    """Server-side model router: short/simple -> gpt-4o-mini, complex/long -> gpt-4o."""
    normalized = question.strip().lower()
    word_count = len(normalized.split())
    if len(normalized) > 100 or word_count > 18 or any(
        kw in normalized for kw in COMPLEX_ROUTING_KEYWORDS
    ):
        return "gpt-4o"
    return os.getenv("LLM_DEFAULT_MODEL", "gpt-4o-mini")


def hash_question(model: str, question: str) -> str:
    """Deterministic cache key based on model and normalized prompt."""
    canonical = f"{model.strip().lower()}::{question.strip().lower()}"
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def calculate_cost(model: str, prompt_tokens: int, completion_tokens: int) -> float:
    """Compute USD cost from token counts using MODEL_PRICING."""
    normalized = model.strip().lower()
    rates = MODEL_PRICING.get(normalized)
    if rates is None:
        for known in sorted(MODEL_PRICING.keys(), key=len, reverse=True):
            if normalized.startswith(f"{known}-"):
                rates = MODEL_PRICING[known]
                break
    if rates is None:
        return 0.0

    input_rate, output_rate = rates
    total = (max(0, prompt_tokens) / 1_000_000.0) * input_rate + (
        max(0, completion_tokens) / 1_000_000.0
    ) * output_rate
    return round(total, 6)


def _create_alert(
    db: Session, *, request_log_id: Optional[int], category: str, message: str
) -> AlertEvent:
    alert = AlertEvent(
        request_log_id=request_log_id,
        category=category,
        message=message,
        status="open",
    )
    db.add(alert)
    db.commit()
    db.refresh(alert)
    return alert


async def _evaluate_quality_background(
    request_log_id: int,
    question: str,
    answer: str,
    api_key: str,
    judge_model: str,
) -> None:
    """Run LLM-as-judge asynchronously (1-5) and update RequestLog + AlertEvent."""
    if not api_key or api_key.startswith("sk-your-"):
        return

    try:
        client = AsyncOpenAI(api_key=api_key, timeout=15.0)
        judge_prompt = (
            "Rate the answer quality from 1.0 to 5.0 (return ONLY a single number).\n"
            f"Question: {question}\n"
            f"Answer: {answer}"
        )
        resp = await client.chat.completions.create(
            model=judge_model,
            messages=[{"role": "user", "content": judge_prompt}],
            temperature=0.0,
            max_tokens=10,
        )
        raw_text = (resp.choices[0].message.content or "").strip()
        match = re.search(r"([1-5](?:\.\d)?)", raw_text)
        if not match:
            return
        score = round(min(5.0, max(1.0, float(match.group(1)))), 1)

        with SessionLocal() as db:
            log_row = db.get(RequestLog, request_log_id)
            if log_row is not None:
                log_row.score = score
                db.commit()
                if score < 3.0:
                    _create_alert(
                        db,
                        request_log_id=log_row.id,
                        category="Quality Drop",
                        message=f"Low quality score ({score}/5) recorded for request #{log_row.id}.",
                    )
    except Exception as exc:
        logger.warning("Background LLM-as-judge failed for request %s: %s", request_log_id, exc)


async def process_gateway_chat(
    db: Session,
    *,
    question: str,
    temperature: float = 0.3,
    llm_caller: Optional[Callable[..., Tuple[str, int, int, str]]] = None,
    enable_background_judge: bool = True,
) -> GatewayChatResult:
    """
    Execute the full LLM gateway pipeline:
      1. Server-side model auto-routing (simple -> gpt-4o-mini, complex/long -> gpt-4o)
      2. Guardrail check (prompt injection block)
      3. Exact question cache lookup
      4. Upstream OpenAI SDK model call
      5. Cost calculation + latency/proxy overhead measurement
      6. Database logging + budget alert check + background LLM-as-judge scoring
    """
    req_start = time.perf_counter()
    target_model = route_model(question)
    q_hash = hash_question(target_model, question)

    # 1. Guardrail check
    injection_reason = detect_prompt_injection(question)
    if injection_reason is not None:
        total_ms = round((time.perf_counter() - req_start) * 1000.0, 2)
        log_entry = RequestLog(
            question=question,
            question_hash=q_hash,
            answer="Blocked by gateway guardrails: potential prompt injection.",
            model="blocked",
            cost=0.0,
            saved_cost=0.0,
            latency_ms=max(total_ms, 10.0),
            proxy_overhead_ms=max(total_ms, 10.0),
            cache_hit=False,
            score=None,
            status="Blocked",
            prompt_tokens=0,
            completion_tokens=0,
        )
        db.add(log_entry)
        db.commit()
        db.refresh(log_entry)

        _create_alert(
            db,
            request_log_id=log_entry.id,
            category="Security",
            message=f"Blocked prompt injection attempt ({injection_reason}).",
        )
        return GatewayChatResult(
            request_id=log_entry.id,
            model="blocked",
            answer=log_entry.answer or "",
            cost=0.0,
            latency_ms=log_entry.latency_ms,
            proxy_overhead_ms=log_entry.proxy_overhead_ms,
            cache_hit=False,
            status="Blocked",
            score=None,
        )

    # 2. Exact cache lookup
    cached_row = db.scalar(
        select(RequestLog)
        .where(
            RequestLog.question_hash == q_hash,
            RequestLog.status.in_(["Success", "Completed"]),
            RequestLog.answer.is_not(None),
        )
        .order_by(RequestLog.created_at.desc())
        .limit(1)
    )
    if cached_row is not None and cached_row.answer:
        total_ms = round((time.perf_counter() - req_start) * 1000.0, 2)
        avoided_cost = (
            float(cached_row.cost)
            if cached_row.cost > 0
            else float(cached_row.saved_cost or 0.002)
        )
        log_entry = RequestLog(
            question=question,
            question_hash=q_hash,
            answer=cached_row.answer,
            model=target_model,
            cost=0.0,
            saved_cost=avoided_cost,
            latency_ms=total_ms,
            proxy_overhead_ms=total_ms,
            cache_hit=True,
            score=cached_row.score,
            status="Success",
            prompt_tokens=0,
            completion_tokens=0,
        )
        db.add(log_entry)
        db.commit()
        db.refresh(log_entry)
        return GatewayChatResult(
            request_id=log_entry.id,
            model=log_entry.model,
            answer=log_entry.answer or "",
            cost=0.0,
            latency_ms=log_entry.latency_ms,
            proxy_overhead_ms=log_entry.proxy_overhead_ms,
            cache_hit=True,
            status=log_entry.status,
            score=log_entry.score,
        )

    # 3. Upstream Model Call via OpenAI SDK (or injected test caller)
    api_key = os.getenv("OPENAI_API_KEY", "")
    timeout_sec = float(os.getenv("LLM_TIMEOUT_SECONDS", "30"))

    upstream_start = time.perf_counter()
    try:
        if llm_caller is not None:
            answer_text, prompt_tok, comp_tok, actual_model = llm_caller(
                target_model, question, temperature
            )
        else:
            if not api_key or api_key.startswith("sk-your-"):
                raise RuntimeError(
                    "OPENAI_API_KEY is not configured in .env. "
                    "Set a valid key to execute live LLM requests."
                )
            client = AsyncOpenAI(api_key=api_key, timeout=timeout_sec)
            resp = await client.chat.completions.create(
                model=target_model,
                messages=[{"role": "user", "content": question}],
                temperature=temperature,
            )
            answer_text = resp.choices[0].message.content or ""
            usage = resp.usage
            prompt_tok = int(usage.prompt_tokens) if usage else 0
            comp_tok = int(usage.completion_tokens) if usage else 0
            actual_model = resp.model or target_model
    except Exception as exc:
        upstream_ms = (time.perf_counter() - upstream_start) * 1000.0
        total_ms = round((time.perf_counter() - req_start) * 1000.0, 2)
        proxy_ms = round(max(0.0, total_ms - upstream_ms), 2)
        log_entry = RequestLog(
            question=question,
            question_hash=q_hash,
            answer=f"Gateway upstream error: {exc}",
            model=target_model,
            cost=0.0,
            saved_cost=0.0,
            latency_ms=total_ms,
            proxy_overhead_ms=proxy_ms,
            cache_hit=False,
            score=None,
            status="Completed",
            prompt_tokens=0,
            completion_tokens=0,
        )
        db.add(log_entry)
        db.commit()
        db.refresh(log_entry)
        return GatewayChatResult(
            request_id=log_entry.id,
            model=log_entry.model,
            answer=log_entry.answer or "",
            cost=0.0,
            latency_ms=log_entry.latency_ms,
            proxy_overhead_ms=log_entry.proxy_overhead_ms,
            cache_hit=False,
            status=log_entry.status,
            score=None,
        )

    upstream_ms = (time.perf_counter() - upstream_start) * 1000.0
    total_ms = round((time.perf_counter() - req_start) * 1000.0, 2)
    proxy_ms = round(max(0.0, total_ms - upstream_ms), 2)

    # 4. Cost calculation & DB persistence
    cost_usd = calculate_cost(actual_model, prompt_tok, comp_tok)
    log_entry = RequestLog(
        question=question,
        question_hash=q_hash,
        answer=answer_text,
        model=actual_model,
        cost=cost_usd,
        saved_cost=0.0,
        latency_ms=total_ms,
        proxy_overhead_ms=proxy_ms,
        cache_hit=False,
        score=None,
        status="Success",
        prompt_tokens=prompt_tok,
        completion_tokens=comp_tok,
    )
    db.add(log_entry)
    db.commit()
    db.refresh(log_entry)

    # 5. Daily budget check -> create alert if exceeded
    daily_budget = float(os.getenv("DAILY_BUDGET_USD", "25.0"))
    today_start = datetime.combine(
        datetime.now(timezone.utc).date(), datetime.min.time()
    )
    today_spend = float(
        db.scalar(
            select(func.coalesce(func.sum(RequestLog.cost), 0.0)).where(
                RequestLog.created_at >= today_start
            )
        )
        or 0.0
    )
    if today_spend > daily_budget:
        _create_alert(
            db,
            request_log_id=log_entry.id,
            category="Cost Spike",
            message=f"Daily spend (${today_spend:.2f}) exceeded configured budget (${daily_budget:.2f}).",
        )

    # 6. Background LLM-as-judge quality evaluation
    if enable_background_judge and api_key and not api_key.startswith("sk-your-"):
        judge_model = os.getenv("LLM_JUDGE_MODEL", "gpt-4o-mini")
        asyncio.create_task(
            _evaluate_quality_background(
                log_entry.id, question, answer_text, api_key, judge_model
            )
        )

    return GatewayChatResult(
        request_id=log_entry.id,
        model=log_entry.model,
        answer=log_entry.answer or "",
        cost=log_entry.cost,
        latency_ms=log_entry.latency_ms,
        proxy_overhead_ms=log_entry.proxy_overhead_ms,
        cache_hit=False,
        status=log_entry.status,
        score=log_entry.score,
    )
