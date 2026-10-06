"""Pydantic contracts shared by the API and mirrored in frontend types.

The frontend never classifies risk — risk_level always comes from here.
"""
from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, Field


class ContributorOut(BaseModel):
    key: str                      # heart_rate, respiratory_rate, …
    label: str                    # "Respiratory Rate"
    direction: str                # up / down / stable
    value: float | None = None
    unit: str = ""
    delta: float | None = None    # change over last 30 clinical minutes
    contribution: float = 0.0     # 0–1 share of the score
    severity: str = "contributing"  # high / moderate / contributing


class VitalsOut(BaseModel):
    heart_rate: float | None = None
    respiratory_rate: float | None = None
    systolic_bp: float | None = None
    diastolic_bp: float | None = None
    mean_arterial_pressure: float | None = None
    spo2: float | None = None
    temperature: float | None = None
    measured_at: datetime | None = None
    data_quality: str = "VALID"   # VALID / DEGRADED / MISSING


class LabOut(BaseModel):
    name: str
    value: float
    unit: str
    measured_at: datetime
    flag: str = "normal"          # normal / high / low


class V1RiskStateOut(BaseModel):
    """Latest frozen SEPSIS-SENTINEL-V1 hourly assessment for a patient.

    raw_score is the XGBoost binary:logistic decision score (0..1) — NOT a
    probability. calibrated_probability is the frozen Platt output (0..1).
    The locked threshold (0.60) applies to raw_score only.
    """

    model_version: str = "SEPSIS-SENTINEL-V1"
    clinical_hour: int
    clinical_timestamp: datetime
    raw_score: float
    calibrated_probability: float
    threshold_positive: bool = False
    consecutive_positive_hours: int = 0
    elevated_state: bool = False
    persistent_alert_state: bool = False
    threshold: float = 0.60


class PatientOut(BaseModel):
    display_id: str
    bed: str
    unit: str
    age_group: str
    sex: str
    scenario: str
    status: str = "MONITORING"
    vitals: VitalsOut | None = None
    labs: list[LabOut] = Field(default_factory=list)
    risk: float = 0.0
    risk_level: str = "LOW"
    risk_trend: float = 0.0       # risk change over last 30 clinical minutes
    trend_direction: str = "stable"  # rising / falling / stable / rapidly_rising
    contributors: list[ContributorOut] = Field(default_factory=list)
    last_update: datetime | None = None
    model_version: str = "DEMO-RISK-v1"
    # Stage 3: latest frozen V1 hourly state (None until the patient has a
    # scored clinical hour). Additive — existing DEMO fields unchanged.
    v1: V1RiskStateOut | None = None


class ObservationOut(BaseModel):
    timestamp: datetime
    measurement_type: str
    value: float | None = None
    unit: str
    source: str
    quality: str


class RiskPointOut(BaseModel):
    timestamp: datetime
    risk_probability: float
    risk_level: str


class AlertOut(BaseModel):
    id: int
    patient_id: str               # display id, e.g. P-1047
    bed: str
    unit: str
    severity: str                 # MODERATE / HIGH / CRITICAL
    risk_probability: float
    previous_risk: float
    trigger_reason: str
    contributors: list[ContributorOut] = Field(default_factory=list)
    status: str                   # NEW / ACKNOWLEDGED / ESCALATED / RESOLVED
    created_at: datetime
    acknowledged_at: datetime | None = None
    acknowledged_by: str | None = None
    escalated_at: datetime | None = None
    resolved_at: datetime | None = None
    notification_routes: list[str] = Field(default_factory=list)


class DashboardSummaryOut(BaseModel):
    total_patients: int
    by_level: dict[str, int]
    active_alerts: int
    new_alerts: int
    stream_status: str            # LIVE / PAUSED / OFFLINE
    sim_time: datetime | None = None
    demo_mode: bool = False
    data_label: str = "SIMULATED CLINICAL DATA"


class SimStatusOut(BaseModel):
    status: str                   # RUNNING / PAUSED
    mode: str                     # STANDARD / EVENT_DEMO
    speed_multiplier: float       # clinical minutes per real second
    sim_time: datetime | None = None
    session_started_at: datetime | None = None
    patient_count: int = 0


class TimelineEventOut(BaseModel):
    timestamp: datetime
    kind: str                     # observation / risk / alert / lab / system
    title: str
    detail: str = ""
    severity: str = "info"        # info / moderate / high / critical


class AnalyticsOut(BaseModel):
    by_level: dict[str, int]
    alerts_over_time: list[dict]  # [{timestamp, count}]
    top_risers: list[dict]       # [{patient_id, bed, unit, delta, risk}]
    unit_comparison: list[dict]  # [{unit, patients, avg_risk, by_level}]
    recent_events: list[TimelineEventOut]


class ServiceStatusOut(BaseModel):
    name: str
    status: str                   # ONLINE / ACTIVE / CONNECTED / READY
    detail: str = ""


class SystemStatusOut(BaseModel):
    services: list[ServiceStatusOut]
    simulation: SimStatusOut
    recent_audit: list[dict]
    prototype_label: str
    data_label: str


class AcknowledgeRequest(BaseModel):
    actor: str = "Demo Clinician"


class ErrorOut(BaseModel):
    error: str
    detail: str = ""
