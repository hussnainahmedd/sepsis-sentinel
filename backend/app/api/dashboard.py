"""Dashboard summary + analytics — always computed from live state."""
from __future__ import annotations

from collections import defaultdict
from datetime import timedelta

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.core.config import DATA_LABEL
from app.database.db import get_session
from app.models.tables import Alert, AuditLog, RiskPrediction
from app.services import snapshots as snap
from app.simulator.engine import hospital

router = APIRouter(prefix="/api/v1", tags=["dashboard"])


@router.get("/dashboard/summary")
def summary(session: Session = Depends(get_session)):
    snaps = snap.all_snapshots_batched(session)
    by_level = {"LOW": 0, "MODERATE": 0, "HIGH": 0, "CRITICAL": 0}
    for s in snaps:
        by_level[s["risk_level"]] = by_level.get(s["risk_level"], 0) + 1
    active = (
        session.query(Alert)
        .filter(Alert.status.in_(("NEW", "ACKNOWLEDGED", "ESCALATED")))
        .count()
    )
    new = session.query(Alert).filter(Alert.status == "NEW").count()
    return {
        "total_patients": len(snaps),
        "by_level": by_level,
        "active_alerts": active,
        "new_alerts": new,
        "stream_status": "LIVE" if hospital.status == "RUNNING" else "PAUSED",
        "sim_time": hospital.sim_now,
        "demo_mode": hospital.mode == "EVENT_DEMO",
        "data_label": DATA_LABEL,
    }


@router.get("/analytics")
def analytics(session: Session = Depends(get_session)):
    snaps = snap.all_snapshots_batched(session)
    by_level = {"LOW": 0, "MODERATE": 0, "HIGH": 0, "CRITICAL": 0}
    for s in snaps:
        by_level[s["risk_level"]] += 1

    # Alerts per clinical hour over the last 12 hours.
    now = hospital.sim_now
    buckets: dict[str, int] = {}
    if now:
        alerts = (
            session.query(Alert)
            .filter(Alert.created_at >= now - timedelta(hours=12))
            .all()
        )
        counts: dict = defaultdict(int)
        for a in alerts:
            counts[a.created_at.replace(minute=0, second=0)] += 1
        for i in range(11, -1, -1):
            t = (now - timedelta(hours=i)).replace(minute=0, second=0)
            buckets[t.isoformat()] = counts.get(t, 0)
    alerts_over_time = [{"timestamp": t, "count": c} for t, c in buckets.items()]

    top_risers = sorted(
        ({"patient_id": s["display_id"], "bed": s["bed"], "unit": s["unit"],
          "delta": s["risk_trend"], "risk": s["risk"],
          "level": s["risk_level"],
          "direction": s["trend_direction"]}
         for s in snaps),
        key=lambda x: x["delta"], reverse=True,
    )[:6]

    units: dict[str, dict] = {}
    for s in snaps:
        u = units.setdefault(s["unit"], {"unit": s["unit"], "patients": 0,
                                         "risk_sum": 0.0,
                                         "by_level": {"LOW": 0, "MODERATE": 0,
                                                      "HIGH": 0, "CRITICAL": 0}})
        u["patients"] += 1
        u["risk_sum"] += s["risk"]
        u["by_level"][s["risk_level"]] += 1
    unit_comparison = [
        {"unit": u["unit"], "patients": u["patients"],
         "avg_risk": round(u["risk_sum"] / max(u["patients"], 1), 1),
         "by_level": u["by_level"]}
        for u in units.values()
    ]

    audit = (
        session.query(AuditLog)
        .order_by(AuditLog.timestamp.desc())
        .limit(12)
        .all()
    )
    recent_events = [
        {"timestamp": a.timestamp, "kind": "audit",
         "title": a.event_type.replace("_", " ").title(),
         "detail": str((a.event_metadata or {}).get("reason", "")),
         "severity": "info"}
        for a in audit
    ]

    return {
        "by_level": by_level,
        "alerts_over_time": alerts_over_time,
        "top_risers": top_risers,
        "unit_comparison": unit_comparison,
        "recent_events": recent_events,
    }


__all__ = ["router"]
# RiskPrediction imported for future cohort queries.
_ = RiskPrediction
