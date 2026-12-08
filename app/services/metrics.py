import math
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Tuple

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import AlertEvent, RequestLog


def _utc_now_naive() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def total_cost(db: Session, days: int = 7) -> float:
    """Compute total USD spend in the trailing `days` window from RequestLog."""
    cutoff = _utc_now_naive() - timedelta(days=days)
    result = db.scalar(
        select(func.coalesce(func.sum(RequestLog.cost), 0.0)).where(
            RequestLog.created_at >= cutoff
        )
    )
    return round(float(result or 0.0), 2)


def cost_change_vs_last_week(db: Session) -> float:
    """Percentage change in total cost comparing current 7 days vs prior 7 days."""
    now = _utc_now_naive()
    current_start = now - timedelta(days=7)
    previous_start = now - timedelta(days=14)

    current_sum = float(
        db.scalar(
            select(func.coalesce(func.sum(RequestLog.cost), 0.0)).where(
                RequestLog.created_at >= current_start
            )
        )
        or 0.0
    )
    previous_sum = float(
        db.scalar(
            select(func.coalesce(func.sum(RequestLog.cost), 0.0)).where(
                RequestLog.created_at >= previous_start,
                RequestLog.created_at < current_start,
            )
        )
        or 0.0
    )

    if previous_sum <= 0.0:
        return 0.0
    return round(((current_sum - previous_sum) / previous_sum) * 100.0, 1)


def p95_latency(db: Session, days: int = 7) -> Tuple[float, float]:
    """Return (p95_latency_seconds, avg_proxy_overhead_ms) from DB logs."""
    cutoff = _utc_now_naive() - timedelta(days=days)
    rows = db.execute(
        select(RequestLog.latency_ms, RequestLog.proxy_overhead_ms)
        .where(RequestLog.created_at >= cutoff)
        .order_by(RequestLog.latency_ms.asc())
    ).all()

    if not rows:
        return 0.0, 0.0

    latencies = [float(r[0]) for r in rows]
    overheads = [float(r[1]) for r in rows]
    idx = min(len(latencies) - 1, max(0, math.ceil(0.95 * len(latencies)) - 1))
    p95_sec = round(latencies[idx] / 1000.0, 1)
    avg_overhead_ms = round(sum(overheads) / len(overheads), 0)
    return p95_sec, avg_overhead_ms


def cache_hit_rate(db: Session, days: int = 7) -> Tuple[int, float]:
    """Return (cache_hit_percentage, total_saved_usd) from DB logs."""
    cutoff = _utc_now_naive() - timedelta(days=days)
    total_count = int(
        db.scalar(
            select(func.count(RequestLog.id)).where(RequestLog.created_at >= cutoff)
        )
        or 0
    )
    if total_count == 0:
        return 0, 0.0

    hit_count = int(
        db.scalar(
            select(func.count(RequestLog.id)).where(
                RequestLog.created_at >= cutoff, RequestLog.cache_hit.is_(True)
            )
        )
        or 0
    )
    saved_usd = float(
        db.scalar(
            select(func.coalesce(func.sum(RequestLog.saved_cost), 0.0)).where(
                RequestLog.created_at >= cutoff, RequestLog.cache_hit.is_(True)
            )
        )
        or 0.0
    )
    pct = int(round((hit_count / total_count) * 100.0))
    return pct, round(saved_usd, 6)


def avg_quality(db: Session, days: int = 7) -> float:
    """Compute average LLM-as-judge quality score (1-5) for scored requests."""
    cutoff = _utc_now_naive() - timedelta(days=days)
    avg_val = db.scalar(
        select(func.avg(RequestLog.score)).where(
            RequestLog.created_at >= cutoff, RequestLog.score.is_not(None)
        )
    )
    if avg_val is None:
        return 0.0
    return round(float(avg_val), 1)


def open_alerts(db: Session) -> int:
    """Return count of currently open observability alerts."""
    count = db.scalar(
        select(func.count(AlertEvent.id)).where(AlertEvent.status == "open")
    )
    return int(count or 0)


def cost_per_day(db: Session, days: int = 7) -> List[Dict[str, Any]]:
    """Aggregate daily cost in USD across the last `days` calendar days."""
    today = _utc_now_naive().date()
    start_date = today - timedelta(days=days - 1)
    cutoff_dt = datetime.combine(start_date, datetime.min.time())

    rows = db.execute(
        select(RequestLog.created_at, RequestLog.cost).where(
            RequestLog.created_at >= cutoff_dt
        )
    ).all()

    totals_by_date: Dict[str, float] = {}
    for offset in range(days):
        day_obj = start_date + timedelta(days=offset)
        totals_by_date[day_obj.isoformat()] = 0.0

    for created_at, cost in rows:
        day_key = created_at.date().isoformat()
        if day_key in totals_by_date:
            totals_by_date[day_key] += float(cost or 0.0)

    points: List[Dict[str, Any]] = []
    for offset in range(days):
        day_obj = start_date + timedelta(days=offset)
        iso_key = day_obj.isoformat()
        label = day_obj.strftime("%a") if days <= 7 else day_obj.strftime("%b %d")
        points.append(
            {
                "label": label,
                "date": iso_key,
                "cost": round(totals_by_date[iso_key], 2),
            }
        )
    return points


def recent_requests(db: Session, limit: int = 100) -> List[RequestLog]:
    """Return newest RequestLog entries ordered descending by timestamp."""
    return list(
        db.scalars(
            select(RequestLog).order_by(RequestLog.created_at.desc(), RequestLog.id.desc()).limit(limit)
        ).all()
    )
