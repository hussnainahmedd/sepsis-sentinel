"""Lifecycle registry for camera-channel alerts.

Camera alerts are deliberately NOT rows in the simulator's `alerts`
table: that table's risk_probability column is NOT NULL, and this
system never fabricates a probability for a threshold-based alert.
Instead, active camera alerts live in this registry (server-side, so
every connected dashboard sees the same state and a page reload
cannot lose an unacknowledged alarm), every lifecycle transition is
written to the persistent audit log, and alerts are pushed over the
existing WebSocket.

Lifecycle: raised -> (escalated if a later evaluation of the same
kind fires at a higher level) -> resolved automatically after two
consecutive evaluations in which the kind no longer fires, or
resolved manually by a clinician action. Acknowledge and silence
change presentation state only — a silenced alarm stays visibly
active until resolved.
"""
from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import datetime

from app.services.camera_rules import AlertCandidate

LEVEL_LABELS = {1: "EARLY WARNING", 2: "URGENT", 3: "EMERGENCY"}
CLEAR_EVALS_TO_RESOLVE = 2


@dataclass
class ActiveCameraAlert:
    id: str
    patient_id: str           # display id, e.g. "P-1047"
    camera_source: str
    kind: str
    level: int
    title: str
    recommendation: str
    triggers: list[dict]
    news2: dict | None
    snapshot: dict[str, float]
    raised_at: datetime
    updated_at: datetime
    status: str = "ACTIVE"   # ACTIVE | ACKNOWLEDGED | SILENCED
    acknowledged_by: str | None = None
    acknowledged_at: datetime | None = None
    silenced_by: str | None = None
    silenced_at: datetime | None = None
    clear_evals: int = 0

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "patient_id": self.patient_id,
            "camera_source": self.camera_source,
            "kind": self.kind,
            "level": self.level,
            "level_label": LEVEL_LABELS[self.level],
            "title": self.title,
            "recommendation": self.recommendation,
            "triggers": self.triggers,
            "news2": self.news2,
            "snapshot": self.snapshot,
            "status": self.status,
            "raised_at": self.raised_at.isoformat(),
            "updated_at": self.updated_at.isoformat(),
            "acknowledged_by": self.acknowledged_by,
            "silenced_by": self.silenced_by,
            "channel": "CAMERA_OCR",
        }


@dataclass
class LifecycleEvent:
    event: str               # raised | escalated | resolved
    alert: ActiveCameraAlert
    auto: bool = False       # True when auto-resolved by clear evals


class CameraAlertRegistry:
    def __init__(self) -> None:
        # patient display_id -> kind -> alert
        self._active: dict[str, dict[str, ActiveCameraAlert]] = {}
        self._by_id: dict[str, ActiveCameraAlert] = {}

    # -- evaluation -------------------------------------------------

    def apply_evaluation(self, patient_id: str, camera_source: str,
                         candidates: list[AlertCandidate],
                         snapshot: dict[str, float],
                         now: datetime) -> list[LifecycleEvent]:
        events: list[LifecycleEvent] = []
        by_kind = self._active.setdefault(patient_id, {})
        fired = {c.kind: c for c in candidates}

        for kind, cand in fired.items():
            existing = by_kind.get(kind)
            if existing is None:
                alert = ActiveCameraAlert(
                    id=uuid.uuid4().hex[:12],
                    patient_id=patient_id, camera_source=camera_source,
                    kind=cand.kind, level=cand.level, title=cand.title,
                    recommendation=cand.recommendation,
                    triggers=[t.to_dict() for t in cand.triggers],
                    news2=cand.news2.to_dict() if cand.news2 else None,
                    snapshot=dict(snapshot), raised_at=now, updated_at=now)
                by_kind[kind] = alert
                self._by_id[alert.id] = alert
                events.append(LifecycleEvent("raised", alert))
            else:
                existing.clear_evals = 0
                existing.updated_at = now
                existing.snapshot = dict(snapshot)
                existing.triggers = [t.to_dict() for t in cand.triggers]
                existing.news2 = (cand.news2.to_dict()
                                  if cand.news2 else existing.news2)
                if cand.level > existing.level:
                    existing.level = cand.level
                    existing.title = cand.title
                    existing.recommendation = cand.recommendation
                    if existing.status == "SILENCED":
                        # Escalation re-arms the audible alarm.
                        existing.status = "ACTIVE"
                    events.append(LifecycleEvent("escalated", existing))

        for kind in list(by_kind):
            if kind not in fired:
                alert = by_kind[kind]
                alert.clear_evals += 1
                if alert.clear_evals >= CLEAR_EVALS_TO_RESOLVE:
                    del by_kind[kind]
                    self._by_id.pop(alert.id, None)
                    events.append(LifecycleEvent("resolved", alert,
                                                 auto=True))
        return events

    # -- clinician actions ------------------------------------------

    def get(self, alert_id: str) -> ActiveCameraAlert | None:
        return self._by_id.get(alert_id)

    def acknowledge(self, alert_id: str, actor: str,
                    now: datetime) -> ActiveCameraAlert | None:
        alert = self._by_id.get(alert_id)
        if alert is None:
            return None
        alert.status = "ACKNOWLEDGED"
        alert.acknowledged_by = actor
        alert.acknowledged_at = now
        alert.updated_at = now
        return alert

    def silence(self, alert_id: str, actor: str,
                now: datetime) -> ActiveCameraAlert | None:
        alert = self._by_id.get(alert_id)
        if alert is None:
            return None
        alert.status = "SILENCED"
        alert.silenced_by = actor
        alert.silenced_at = now
        alert.updated_at = now
        return alert

    def resolve(self, alert_id: str,
                now: datetime) -> ActiveCameraAlert | None:
        alert = self._by_id.pop(alert_id, None)
        if alert is None:
            return None
        by_kind = self._active.get(alert.patient_id, {})
        by_kind.pop(alert.kind, None)
        alert.updated_at = now
        return alert

    # -- queries ------------------------------------------------------

    def active_for(self, patient_id: str) -> list[ActiveCameraAlert]:
        return list(self._active.get(patient_id, {}).values())

    def all_active(self) -> list[ActiveCameraAlert]:
        return list(self._by_id.values())


#: Single process-wide registry (the backend runs one worker).
registry = CameraAlertRegistry()

#: Last accepted camera snapshot per patient (real-clock receive time
#: + payload), for the status endpoint. In-memory by design.
last_seen: dict[str, dict] = {}
