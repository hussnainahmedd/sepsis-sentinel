"""Camera-channel clinical rules: NEWS2 escalation, possible
sepsis-related deterioration, possible cardiac emergency, and
trend-based early warning.

These rules consume ONLY validated, temporally-confirmed CAMERA_OCR
readings. They are a separate channel by design: the simulator's
DEMO-RISK model, the XGBoost V1 model and the existing alert engine
are untouched, and nothing here computes or displays a probability
of sepsis or heart attack — thresholds describe physiological risk
and the need for clinical review, nothing more.

Wording discipline (deliberate):
  * "POSSIBLE SEPSIS-RELATED DETERIORATION — CLINICAL REVIEW
    REQUIRED" — a screening prompt, never a diagnosis.
  * "POSSIBLE CARDIAC EMERGENCY — IMMEDIATE ASSESSMENT REQUIRED" —
    vital signs alone cannot confirm or exclude myocardial
    infarction; the recommendation says so.
  * Missing inputs are never scored as normal: NEWS2 escalation
    requires at least 3 of the 5 camera parameters, and partial
    scores are labeled partial everywhere they surface.

All thresholds live in CameraRuleConfig so a qualified clinician can
adjust them for a local protocol; the defaults are the NEWS2
response bands (RCP) plus clearly-labeled DEMONSTRATION trend
thresholds (not validated prediction cutoffs).

Time base: readings are stamped in simulation time by the ingest
endpoint, so trend windows are simulation minutes.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta

from app.services.news2 import News2Result, score_news2

LEVEL_EARLY = 1
LEVEL_URGENT = 2
LEVEL_EMERGENCY = 3

SEPSIS_TITLE = ("POSSIBLE SEPSIS-RELATED DETERIORATION — "
                "CLINICAL REVIEW REQUIRED")
CARDIAC_TITLE = ("POSSIBLE CARDIAC EMERGENCY — "
                 "IMMEDIATE ASSESSMENT REQUIRED")

SEPSIS_RECOMMENDATION = (
    "Urgent clinical review now. If infection is confirmed or still "
    "suspected, follow the local sepsis protocol and Surviving "
    "Sepsis Campaign guidance (lactate, blood cultures, antibiotics, "
    "fluids — clinician decision). This is a screening alert from "
    "vital-sign thresholds, not a sepsis diagnosis.")
CARDIAC_RECOMMENDATION = (
    "Immediate clinical assessment now. If myocardial infarction is "
    "suspected, obtain a 12-lead ECG and cardiac troponin per "
    "clinician judgement. Vital-sign rules cannot confirm or exclude "
    "a heart attack.")
NEWS2_RECOMMENDATION = {
    LEVEL_URGENT: ("Urgent clinical review by a clinician with "
                   "competencies in acute illness assessment "
                   "(NEWS2 response band)."),
    LEVEL_EMERGENCY: ("Emergency response by a team with critical-"
                      "care competencies (NEWS2 response band)."),
}
TREND_RECOMMENDATION = (
    "Increased observation frequency and clinical review if the "
    "trend continues. Trend thresholds are demonstration values, "
    "not validated prediction cutoffs.")


@dataclass
class CameraRuleConfig:
    # Trend triggers (DEMONSTRATION thresholds — see module docstring)
    trend_window_min: float = 15.0
    hr_rise: float = 20.0          # BPM within the window
    rr_rise: float = 5.0           # breaths/min within the window
    spo2_fall: float = 3.0         # percentage points within window
    sbp_fall: float = 20.0         # mmHg within the window
    multi_trend_upgrade: int = 3   # simultaneous trends -> URGENT
    # Cardiac demonstration thresholds
    cardiac_hr_high_emergency: float = 150.0
    cardiac_hr_low_emergency: float = 35.0
    cardiac_sbp_emergency: float = 80.0
    cardiac_spo2_emergency: float = 88.0
    cardiac_sudden_hr_jump: float = 30.0    # within trend window
    cardiac_sudden_spo2_drop: float = 5.0   # within trend window
    # Minimum camera parameters before NEWS2 escalation is allowed
    min_params_for_news2: int = 3


DEFAULT_CONFIG = CameraRuleConfig()


@dataclass
class Trigger:
    field: str
    current: float
    previous: float | None
    threshold: str
    detail: str

    def to_dict(self) -> dict:
        return {"field": self.field, "current": self.current,
                "previous": self.previous, "threshold": self.threshold,
                "detail": self.detail}


@dataclass
class AlertCandidate:
    kind: str            # news2 | sepsis | cardiac | trend
    level: int           # 1..3
    title: str
    recommendation: str
    triggers: list[Trigger] = field(default_factory=list)
    news2: News2Result | None = None

    def to_dict(self) -> dict:
        return {
            "kind": self.kind, "level": self.level, "title": self.title,
            "recommendation": self.recommendation,
            "triggers": [t.to_dict() for t in self.triggers],
            "news2": self.news2.to_dict() if self.news2 else None,
        }


def _window_baseline(history: list[tuple[datetime, dict[str, float]]],
                     now: datetime, window_min: float,
                     ) -> dict[str, float] | None:
    """Latest sample at or before now-window (+2 min grace)."""
    cutoff = now - timedelta(minutes=window_min) + timedelta(minutes=2)
    best: dict[str, float] | None = None
    for ts, values in history:
        if ts <= cutoff:
            best = values
        else:
            break
    return best


def compute_trends(snapshot: dict[str, float],
                   history: list[tuple[datetime, dict[str, float]]],
                   now: datetime, window_min: float,
                   ) -> dict[str, float]:
    """Signed deltas (current - baseline) per field for one window."""
    baseline = _window_baseline(history, now, window_min)
    if not baseline:
        return {}
    return {f: snapshot[f] - baseline[f]
            for f in snapshot if f in baseline}


def qsofa_partial(snapshot: dict[str, float]) -> dict:
    """qSOFA criteria measurable without mentation: RR>=22, SBP<=100.

    Supplementary context ONLY (mentation is not camera-measurable,
    so this is never a complete qSOFA and never a sole trigger).
    """
    criteria = {}
    if "respiratory_rate" in snapshot:
        criteria["respiratory_rate>=22"] = snapshot["respiratory_rate"] >= 22
    if "systolic_bp" in snapshot:
        criteria["systolic_bp<=100"] = snapshot["systolic_bp"] <= 100
    return {"measured_criteria": criteria,
            "met": sum(1 for v in criteria.values() if v),
            "measurable": len(criteria),
            "note": "mentation not camera-measurable; supplementary "
                    "context only, never a sole screening method"}


def evaluate_camera_rules(
        snapshot: dict[str, float],
        history: list[tuple[datetime, dict[str, float]]],
        now: datetime,
        suspected_infection: bool = False,
        config: CameraRuleConfig = DEFAULT_CONFIG,
        ) -> list[AlertCandidate]:
    """Evaluate all rule families over one confirmed snapshot.

    history: prior snapshots (timestamp, values), oldest first,
    EXCLUDING the current snapshot. Returns candidates (possibly
    several kinds); lifecycle/dedup is the caller's job.
    """
    candidates: list[AlertCandidate] = []
    news2 = score_news2(snapshot)
    measured = len(news2.per_parameter)
    trends = compute_trends(snapshot, history, now, config.trend_window_min)
    baseline = _window_baseline(history, now, config.trend_window_min) or {}

    def trend_trigger(field_name: str, threshold: str, detail: str) -> Trigger:
        return Trigger(field=field_name, current=snapshot[field_name],
                       previous=baseline.get(field_name),
                       threshold=threshold, detail=detail)

    # --- NEWS2 escalation ------------------------------------------
    if measured >= config.min_params_for_news2:
        if news2.total >= 7:
            candidates.append(AlertCandidate(
                kind="news2", level=LEVEL_EMERGENCY,
                title=f"NEWS2 {news2.total} — EMERGENCY RESPONSE REQUIRED",
                recommendation=NEWS2_RECOMMENDATION[LEVEL_EMERGENCY],
                news2=news2))
        elif news2.total >= 5:
            candidates.append(AlertCandidate(
                kind="news2", level=LEVEL_URGENT,
                title=f"NEWS2 {news2.total} — URGENT RESPONSE REQUIRED",
                recommendation=NEWS2_RECOMMENDATION[LEVEL_URGENT],
                news2=news2))
        elif news2.red_single:
            worst = [p for p, s in news2.per_parameter.items() if s == 3]
            candidates.append(AlertCandidate(
                kind="news2", level=LEVEL_URGENT,
                title=("SINGLE PARAMETER NEWS2 SCORE 3 — "
                       "URGENT CLINICAL REVIEW"),
                recommendation=NEWS2_RECOMMENDATION[LEVEL_URGENT],
                triggers=[Trigger(
                    field=p, current=snapshot[p], previous=None,
                    threshold="NEWS2 parameter score 3",
                    detail=f"{p} scored 3 (red) on NEWS2")
                    for p in worst if p in snapshot],
                news2=news2))

    # --- Possible sepsis-related deterioration ----------------------
    if suspected_infection and measured >= config.min_params_for_news2:
        if news2.total >= 5 or (news2.red_single and news2.total >= 3):
            level = (LEVEL_EMERGENCY if news2.total >= 7
                     else LEVEL_URGENT)
            candidates.append(AlertCandidate(
                kind="sepsis", level=level, title=SEPSIS_TITLE,
                recommendation=SEPSIS_RECOMMENDATION, news2=news2))

    # --- Possible cardiac emergency ---------------------------------
    cardiac_triggers: list[Trigger] = []
    cardiac_level = 0

    def cardiac(field_name: str, level: int, threshold: str,
                detail: str) -> None:
        nonlocal cardiac_level
        cardiac_level = max(cardiac_level, level)
        cardiac_triggers.append(Trigger(
            field=field_name, current=snapshot[field_name],
            previous=baseline.get(field_name),
            threshold=threshold, detail=detail))

    hr = snapshot.get("heart_rate")
    if hr is not None:
        if hr >= config.cardiac_hr_high_emergency or hr <= config.cardiac_hr_low_emergency:
            cardiac("heart_rate", LEVEL_EMERGENCY,
                    f"HR >={config.cardiac_hr_high_emergency:g} or "
                    f"<={config.cardiac_hr_low_emergency:g} BPM",
                    "severe heart-rate abnormality")
        elif hr >= 131 or hr <= 40:
            cardiac("heart_rate", LEVEL_URGENT,
                    "HR >=131 or <=40 BPM", "heart-rate red band (NEWS2 3)")
    sbp = snapshot.get("systolic_bp")
    if sbp is not None and sbp <= config.cardiac_sbp_emergency:
        cardiac("systolic_bp", LEVEL_EMERGENCY,
                f"SBP <={config.cardiac_sbp_emergency:g} mmHg",
                "severe hypotension")
    spo2 = snapshot.get("spo2")
    if spo2 is not None and spo2 <= config.cardiac_spo2_emergency:
        cardiac("spo2", LEVEL_EMERGENCY,
                f"SpO2 <={config.cardiac_spo2_emergency:g}%",
                "severe oxygen desaturation")
    if trends.get("heart_rate", 0) >= config.cardiac_sudden_hr_jump:
        cardiac("heart_rate", LEVEL_URGENT,
                f"HR rise >={config.cardiac_sudden_hr_jump:g} BPM "
                f"within {config.trend_window_min:g} min",
                "sudden heart-rate deterioration")
    if trends.get("spo2", 0) <= -config.cardiac_sudden_spo2_drop:
        cardiac("spo2", LEVEL_URGENT,
                f"SpO2 fall >={config.cardiac_sudden_spo2_drop:g} pts "
                f"within {config.trend_window_min:g} min",
                "sudden oxygen desaturation")
    if cardiac_triggers:
        candidates.append(AlertCandidate(
            kind="cardiac", level=cardiac_level, title=CARDIAC_TITLE,
            recommendation=CARDIAC_RECOMMENDATION,
            triggers=cardiac_triggers, news2=news2))

    # --- Trend-based early warning ----------------------------------
    trend_triggers: list[Trigger] = []
    if trends.get("heart_rate", 0) >= config.hr_rise:
        trend_triggers.append(trend_trigger(
            "heart_rate",
            f"rise >={config.hr_rise:g} BPM in "
            f"{config.trend_window_min:g} min",
            f"HR rose {trends['heart_rate']:.0f} BPM"))
    if trends.get("respiratory_rate", 0) >= config.rr_rise:
        trend_triggers.append(trend_trigger(
            "respiratory_rate",
            f"rise >={config.rr_rise:g}/min in "
            f"{config.trend_window_min:g} min",
            f"RR rose {trends['respiratory_rate']:.0f}/min"))
    if trends.get("spo2", 0) <= -config.spo2_fall:
        trend_triggers.append(trend_trigger(
            "spo2",
            f"fall >={config.spo2_fall:g} pts in "
            f"{config.trend_window_min:g} min",
            f"SpO2 fell {-trends['spo2']:.0f} points"))
    if trends.get("systolic_bp", 0) <= -config.sbp_fall:
        trend_triggers.append(trend_trigger(
            "systolic_bp",
            f"fall >={config.sbp_fall:g} mmHg in "
            f"{config.trend_window_min:g} min",
            f"SBP fell {-trends['systolic_bp']:.0f} mmHg"))
    if trend_triggers:
        level = (LEVEL_URGENT if len(trend_triggers)
                 >= config.multi_trend_upgrade else LEVEL_EARLY)
        candidates.append(AlertCandidate(
            kind="trend", level=level,
            title="EARLY DETERIORATION WARNING — WORSENING TREND",
            recommendation=TREND_RECOMMENDATION,
            triggers=trend_triggers, news2=news2))

    return candidates
