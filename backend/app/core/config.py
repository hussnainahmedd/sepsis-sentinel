"""Central configuration for SEPSIS SENTINEL.

Everything tunable lives here or in environment variables — thresholds,
simulation speeds, alert rules. Nothing clinical is hard-coded in route
handlers or (especially) in the frontend.
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field

# ---------------------------------------------------------------------------
# Risk classification thresholds (prototype values, NOT clinical standards).
# The backend is the only place risk levels are decided.
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class RiskThresholds:
    moderate: float = 25.0   # risk >= 25  -> MODERATE
    high: float = 50.0       # risk >= 50  -> HIGH
    critical: float = 80.0   # risk >= 80  -> CRITICAL

    def classify(self, risk: float) -> str:
        if risk >= self.critical:
            return "CRITICAL"
        if risk >= self.high:
            return "HIGH"
        if risk >= self.moderate:
            return "MODERATE"
        return "LOW"


# ---------------------------------------------------------------------------
# Alert engine rules
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class AlertRules:
    cooldown_minutes: float = 15.0        # min gap between same-band alerts
    rapid_rise_delta: float = 15.0        # risk points…
    rapid_rise_window_minutes: float = 30.0  # …within this window
    auto_resolve_below: float = 25.0      # risk must stay under this…
    auto_resolve_minutes: float = 20.0    # …for this long to auto-resolve
    escalate_after_minutes: float = 10.0  # unacknowledged CRITICAL hint


# ---------------------------------------------------------------------------
# Simulation
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class SimulationConfig:
    tick_seconds: float = field(
        default_factory=lambda: float(os.getenv("SIMULATION_TICK_SECONDS", "1.0"))
    )  # real seconds per engine tick (increase to reduce DB egress)
    minutes_per_tick: float = 2.0         # clinical minutes per tick (120x)
    demo_minutes_per_tick: float = 4.0    # Event Demo Mode (240x)
    backfill_hours: float = 6.0           # history generated on (re)start
    backfill_step_minutes: float = 5.0
    lab_interval_minutes: float = 120.0   # labs are infrequent, like real wards
    patient_count: int = 24
    # SIMULATION_ENABLED: Set to "false" to disable the background simulation
    # worker. Useful for preparing a standby backend without creating a
    # duplicate simulation writer against the production database.
    # Default: "true" (existing behavior preserved).
    enabled: bool = field(
        default_factory=lambda: os.getenv("SIMULATION_ENABLED", "true").lower() != "false"
    )


MODEL_VERSION = "DEMO-RISK-v1"
PROTOTYPE_LABEL = "Research Prototype — Not for Clinical Use"
DATA_LABEL = "SIMULATED CLINICAL DATA"

_DEFAULT_CORS_ORIGINS = [
    "http://localhost:5173",
    "http://localhost:4173",
    "https://sepsis-sentinel-brown.vercel.app",
]


def _cors_origins() -> list[str]:
    """Allowed browser origins. The deployed Vercel origin and local dev
    origins are always allowed; CORS_ORIGINS can add more. This keeps a
    dashboard typo or unsaved env edit from taking the live site down."""
    origins: list[str] = []
    for raw in _DEFAULT_CORS_ORIGINS + os.getenv("CORS_ORIGINS", "").split(","):
        origin = raw.strip().rstrip("/")
        if origin and origin not in origins:
            origins.append(origin)
    return origins


@dataclass
class Settings:
    database_url: str = field(
        default_factory=lambda: os.getenv(
            "DATABASE_URL", "sqlite:///./sepsis_sentinel.db"
        )
    )
    # Optional PostgreSQL schema isolation (staging-in-production-
    # project mode). When DB_SCHEMA is set (e.g. "staging"), ALL
    # tables, ORM queries and raw-SQL reads resolve inside that
    # schema instead of "public" — see app/database/db.py. Unset
    # (production, local dev, tests) = historical behavior, the
    # "public" schema, byte-identical SQL.
    db_schema: str | None = field(
        default_factory=lambda: os.getenv("DB_SCHEMA", "").strip() or None
    )
    cors_origins: list[str] = field(default_factory=lambda: _cors_origins())
    # Demo write-guard. When set, destructive demo endpoints require the
    # token (X-Demo-Token header or Bearer). Unset = open (local dev only).
    demo_token: str = field(default_factory=lambda: os.getenv("DEMO_TOKEN", ""))
    # Destructive reset safeguard. When false (default), /demo/start and
    # /reset refuse to wipe the database, protecting recovered/historical
    # data from accidental deletion. Set ALLOW_DEMO_RESET=true explicitly
    # when a fresh demo wipe is intentionally desired.
    allow_demo_reset: bool = field(
        default_factory=lambda: os.getenv("ALLOW_DEMO_RESET", "false").lower() == "true"
    )
    risk_thresholds: RiskThresholds = field(default_factory=RiskThresholds)
    alert_rules: AlertRules = field(default_factory=AlertRules)
    simulation: SimulationConfig = field(default_factory=SimulationConfig)
    # V1 activation strategy (Stage 2):
    #   demo     — existing behavior only; V1 never scores (DEFAULT).
    #   parallel — DEMO keeps powering frontend/alerts; V1 scores hourly and
    #              persists its own predictions/policy state alongside.
    #   v1       — reserved for eventual cutover after verification; for now
    #              behaves like parallel (true V1-driven UI is Stage 3 work).
    risk_model_mode: str = field(
        default_factory=lambda: os.getenv("RISK_MODEL_MODE", "demo").strip().lower()
    )
    # Manual monitoring control: the state used when the database
    # holds no monitoring session yet (first installation). Default
    # "standby" — a fresh deployment generates NO observations,
    # predictions or backfill until an operator starts monitoring
    # from the dashboard. Deployments that must auto-start (the test
    # suite, an unattended demo box) may set MONITORING_BOOT_STATE=
    # running. Once any session exists, the persisted state wins and
    # this value is ignored.
    #
    # It doubles as the RESTART RECOVERY POLICY: with the default
    # ("standby"), a backend restart closes any session a previous
    # process left open and boots in STANDBY (see
    # monitoring.reconcile_on_boot). MONITORING_BOOT_STATE=running
    # is the explicit opt-in policy under which a persisted open
    # session resumes automatically after a restart.
    monitoring_boot_state: str = field(
        default_factory=lambda: os.getenv(
            "MONITORING_BOOT_STATE", "standby").strip().lower()
    )
    # Retention safeguard: hard cap on total stored observations.
    # When the cap is reached the worker auto-stops monitoring
    # (audited, reason "retention_cap") instead of growing the
    # database without bound. 0 = no cap (default). Set via
    # MONITORING_MAX_OBSERVATIONS.
    monitoring_max_observations: int = field(
        default_factory=lambda: int(
            os.getenv("MONITORING_MAX_OBSERVATIONS", "0") or 0)
    )
    # Bounded storage retention (Task 2) — DISTINCT from the cap
    # above: the cap bounds GENERATION per database; retention
    # bounds what stays STORED. Observations are trimmed in
    # COMPLETE PASSES (all vitals of a pass share one timestamp):
    # only the newest MONITORING_RETENTION_PASSES passes are kept,
    # because a partial pass would leave some patients with stale
    # or missing vitals and misrepresent their state. 0 = off.
    monitoring_retention_passes: int = field(
        default_factory=lambda: int(
            os.getenv("MONITORING_RETENTION_PASSES", "0") or 0)
    )
    # Companion bounds so no table grows without a limit. The
    # newest prediction per (patient, model version) is ALWAYS
    # kept regardless of these numbers.
    monitoring_retention_predictions: int = field(
        default_factory=lambda: int(
            os.getenv("MONITORING_RETENTION_PREDICTIONS", "2000") or 0)
    )
    monitoring_retention_alerts: int = field(
        default_factory=lambda: int(
            os.getenv("MONITORING_RETENTION_ALERTS", "1000") or 0)
    )
    monitoring_retention_audit_logs: int = field(
        default_factory=lambda: int(
            os.getenv("MONITORING_RETENTION_AUDIT_LOGS", "5000") or 0)
    )
    # Option B Phase 0: measurement-only browser camera-frame OCR
    # endpoint (POST /api/v1/camera/frames). Default OFF — while
    # disabled the route answers 404 and no OCR ever runs. Phase 0
    # stores nothing and fires no alerts; the flag exists so the
    # feasibility endpoint can be enabled per-environment for
    # measurement windows only.
    camera_frames_enabled: bool = field(
        default_factory=lambda: os.getenv(
            "CAMERA_FRAMES_ENABLED", "false").lower() == "true"
    )

    def __post_init__(self):
        if self.risk_model_mode not in ("demo", "parallel", "v1"):
            raise ValueError(
                "RISK_MODEL_MODE must be one of demo|parallel|v1, "
                f"got {self.risk_model_mode!r}"
            )
        if self.monitoring_boot_state not in ("standby", "running"):
            raise ValueError(
                "MONITORING_BOOT_STATE must be standby|running, "
                f"got {self.monitoring_boot_state!r}"
            )


settings = Settings()
