"""Virtual Hospital Simulator.

Stands in for the bedside monitors / HIS / LIS feeds a real deployment
would receive over HL7/FHIR. Generates correlated, gradually evolving
physiology for 24 fictional patients — never random independent numbers.

Scenarios (docs/SIMULATOR.md):
  stable | moderate | gradual_deterioration | rapid_deterioration
  recovery | transient | noisy

Time is clinical time: the engine clock advances minutes_per_tick per
real second (120x standard, 240x in Event Demo Mode), so hours of
deterioration play out in about a minute for event judges.
"""
from __future__ import annotations

import math
import random
from dataclasses import dataclass, field
from datetime import datetime, timedelta

from sqlalchemy import func
from sqlalchemy.orm import Session

from app.alerts.engine import ACTIVE_STATUSES
from app.models.tables import Alert, Observation, Patient
from app.services.audit import write_audit

VITALS = ["heart_rate", "respiratory_rate", "systolic_bp", "diastolic_bp",
          "mean_arterial_pressure", "spo2", "temperature"]
UNITS = {"heart_rate": "/min", "respiratory_rate": "/min", "systolic_bp": "mmHg",
         "diastolic_bp": "mmHg", "mean_arterial_pressure": "mmHg",
         "spo2": "%", "temperature": "°C", "wbc": "10^9/L", "lactate": "mmol/L",
         "creatinine": "mg/dL", "platelets": "10^9/L"}

# Full deterioration offsets from baseline (the P-1047 showcase trajectory:
# HR 88→112, RR 17→28, BP 118/76→98/61, SpO2 97→93, Temp 37.2→39.1).
DETERIORATION = {"heart_rate": 24.0, "respiratory_rate": 11.0, "systolic_bp": -20.0,
                 "diastolic_bp": -15.0, "spo2": -4.0, "temperature": 1.9}

ROSTER = [
    # display_id, bed, unit, age_group, sex, scenario, duration_min
    ("P-1047", "ICU-07", "ICU", "60–69", "M", "gradual_deterioration", 360),
    ("P-1051", "ICU-03", "ICU", "70–79", "F", "stable", 0),
    ("P-1063", "ICU-09", "ICU", "50–59", "M", "moderate", 300),
    ("P-1078", "ICU-12", "ICU", "80+", "F", "stable", 0),
    ("P-1085", "ICU-05", "ICU", "40–49", "M", "recovery", 300),
    ("P-1092", "ICU-01", "ICU", "60–69", "F", "rapid_deterioration", 120),
    ("P-1104", "ICU-10", "ICU", "70–79", "M", "stable", 0),
    ("P-1119", "ICU-08", "ICU", "50–59", "F", "noisy", 0),
    ("P-1138", "ER-04", "Emergency", "30–39", "M", "stable", 0),
    ("P-1145", "ER-02", "Emergency", "20–29", "F", "transient", 0),
    ("P-1157", "ER-09", "Emergency", "60–69", "M", "moderate", 300),
    ("P-1164", "ER-06", "Emergency", "40–49", "F", "stable", 0),
    ("P-1171", "ER-11", "Emergency", "70–79", "M", "stable", 0),
    ("P-1183", "ER-01", "Emergency", "50–59", "F", "stable", 0),
    ("P-1196", "Ward-21", "Medical Ward", "60–69", "M", "gradual_deterioration", 480),
    ("P-1208", "Ward-08", "Medical Ward", "70–79", "F", "stable", 0),
    ("P-1215", "Ward-14", "Medical Ward", "50–59", "M", "recovery", 360),
    ("P-1229", "Ward-03", "Medical Ward", "80+", "F", "stable", 0),
    ("P-1237", "Ward-19", "Medical Ward", "40–49", "M", "stable", 0),
    ("P-1244", "Ward-11", "Medical Ward", "60–69", "F", "moderate", 300),
    ("P-1256", "Ward-26", "Medical Ward", "30–39", "M", "stable", 0),
    ("P-1263", "Ward-05", "Medical Ward", "70–79", "F", "stable", 0),
    ("P-1278", "Ward-17", "Medical Ward", "50–59", "M", "stable", 0),
    ("P-1291", "Ward-23", "Medical Ward", "60–69", "F", "stable", 0),
]

# How far into its scenario each patient already is when the system boots,
# so the hospital looks alive (and P-1047 is mid-deterioration) at t=0.
SCENARIO_START_OFFSET = {
    "gradual_deterioration": 200.0,   # minutes into the curve at live start
    "rapid_deterioration": 35.0,
    "moderate": 240.0,
    "recovery": 140.0,
}
BACKFILL_MINUTES = 360.0  # must match config backfill_hours (6h)

# --- patient turnover -----------------------------------------------------
# Realistic ICU length-of-stay targets. Motivated by ICU LOS literature
# (median stay ~2-4 days, approximately lognormal) — NOT by any model
# decision boundary. Turnover keeps simulated stays inside the training
# distribution instead of accumulating indefinite stays.
LOS_DRAWS = {
    # scenario: (lognormal median hours, sigma)
    "stable": (36.0, 0.45),
    "noisy": (36.0, 0.45),
    "transient": (36.0, 0.45),
    "moderate": (72.0, 0.4),
}
RECOVERY_OBSERVATION_HOURS = 12.0
POST_DETERIORATION_HOLD_HOURS = 48.0
MAX_DISCHARGES_PER_PASS = 2  # stagger mass turnover; never empty the unit at once
BED_TURNOVER_HOURS = (1.0, 4.0)  # bed cleaning delay before readmission
# Discharge alert recency: an ACTIVE_STATUSES alert blocks discharge only
# while its latest workflow activity (created/acknowledged/escalated) falls
# within this many simulated clinical hours of the discharge check. Older
# alerts are stale workflow state — resolved (audit-kept, never deleted) at
# discharge instead of trapping the patient forever.
DISCHARGE_ALERT_RECENCY_HOURS = 24

# Admission mix for replacement patients: (scenario, weight). Deterioration
# is never admitted by default — it is showcased via the demo control.
ADMISSION_MIX = [
    ("stable", 0.55),
    ("moderate", 0.15),
    ("transient", 0.10),
    ("noisy", 0.10),
    ("recovery", 0.10),
]
ADMISSION_AGE_GROUPS = ["20–29", "30–39", "40–49", "50–59", "60–69", "70–79", "80+"]

ROSTER_BEDS = [bed for _, bed, *_ in ROSTER]


def _los_hours_for(rng: random.Random, scenario: str, duration_min: float) -> float:
    """Deterministic length-of-stay target in hours for one admission."""
    if scenario in LOS_DRAWS:
        median, sigma = LOS_DRAWS[scenario]
        return rng.lognormvariate(math.log(median), sigma)
    if scenario == "recovery":
        return duration_min / 60.0 + RECOVERY_OBSERVATION_HOURS
    # Deterioration: full scenario course + extended hold as a chronic
    # critical case. Never discharged mid-scenario (guarded separately).
    return duration_min / 60.0 + POST_DETERIORATION_HOLD_HOURS


def _admission_profile(rng: random.Random) -> dict:
    """Deterministic admission draws in FIXED order.

    Shared by _admit_patient and the rehydrate replay — do not reorder
    draws. Returns scenario, demographics, baseline vitals, duration and
    LOS target.
    """
    x = rng.random()
    scenario, cum = "stable", 0.0
    for name, weight in ADMISSION_MIX:
        cum += weight
        if x < cum:
            scenario = name
            break
    age_group = rng.choice(ADMISSION_AGE_GROUPS)
    sex = rng.choice(["M", "F"])
    base = {
        "heart_rate": rng.uniform(66, 88),
        "respiratory_rate": rng.uniform(13, 18),
        "systolic_bp": rng.uniform(108, 128),
        "diastolic_bp": rng.uniform(64, 82),
        "spo2": rng.uniform(96.5, 99),
        "temperature": rng.uniform(36.5, 37.1),
    }
    duration_min = float(
        {"recovery": rng.choice([300, 360]), "moderate": 300}.get(scenario, 0)
    )
    return {
        "scenario": scenario,
        "age_group": age_group,
        "sex": sex,
        "base": base,
        "duration_min": duration_min,
        "los_hours": _los_hours_for(rng, scenario, duration_min),
    }


def _unit_for_bed(bed: str) -> str:
    if bed.startswith("ICU"):
        return "ICU"
    if bed.startswith("ER"):
        return "Emergency"
    return "Medical Ward"


def _as_naive(dt: datetime) -> datetime:
    """Coerce to naive datetime for safe comparison.

    DB timestamps are timestamp-without-time-zone and the simulator clock
    is naive; strip tzinfo defensively so a stray aware datetime can never
    raise TypeError inside the discharge guard.
    """
    return dt.replace(tzinfo=None) if dt.tzinfo is not None else dt


def _alert_latest_activity(created_at: datetime,
                           acknowledged_at: datetime | None,
                           escalated_at: datetime | None) -> datetime:
    """Latest workflow activity across the alert's nullable timestamps."""
    return max(
        _as_naive(d)
        for d in (created_at, acknowledged_at, escalated_at)
        if d is not None
    )


def _smoothstep(p: float) -> float:
    p = max(0.0, min(1.0, p))
    return p * p * (3 - 2 * p)


def _invert_smoothstep(y: float) -> float:
    """Numeric inverse of _smoothstep on [0, 1] (monotonic there)."""
    y = max(0.0, min(1.0, y))
    lo, hi = 0.0, 1.0
    for _ in range(60):
        mid = 0.5 * (lo + hi)
        if _smoothstep(mid) < y:
            lo = mid
        else:
            hi = mid
    return 0.5 * (lo + hi)


@dataclass
class PatientSim:
    db_id: int
    display_id: str
    scenario: str
    duration_min: float
    base: dict
    cur: dict
    rng: random.Random
    scenario_elapsed: float = 0.0       # minutes into the scenario curve
    next_lab_at: datetime | None = None
    spike_until: float = -1.0           # transient spike end (scenario minutes)
    next_spike_at: float = 0.0
    wander_phase: float = 0.0
    last_progress: float = 0.0          # deterioration multiplier 0..1 (drives labs)
    discharge_at: datetime | None = None  # sim time when LOS target reached


@dataclass
class VirtualHospital:
    status: str = "RUNNING"             # RUNNING / PAUSED
    mode: str = "STANDARD"              # STANDARD / EVENT_DEMO
    minutes_per_tick: float = 10.0      # 120x with 5s ticks (10 sim-min per 5 real-sec)
    sim_now: datetime | None = None
    session_started_at: datetime | None = None
    patients: dict[str, PatientSim] = field(default_factory=dict)
    # Turnover bookkeeping (not persisted; rebuilt by seed/rehydrate).
    _free_beds: dict[str, datetime] = field(default_factory=dict)  # bed -> ready_at
    _next_display_seq: int = 1292

    # Simulation speed presets: speed_multiplier -> minutes_per_tick
    # With 5-second ticks: minutes_per_tick = (speed * 5) / 60
    # 1x:   0.0833 min/tick (5 sim-sec per 5 real-sec)
    # 120x: 10.0 min/tick (600 sim-sec per 5 real-sec)
    # 240x: 20.0 min/tick (1200 sim-sec per 5 real-sec)
    SPEED_PRESETS = {
        1: 0.0833,
        120: 10.0,
        240: 20.0,
    }

    def set_speed(self, speed: int) -> bool:
        """Set simulation speed. Returns True if valid speed."""
        if speed not in self.SPEED_PRESETS:
            return False
        self.minutes_per_tick = self.SPEED_PRESETS[speed]
        return True

    def get_speed(self) -> int:
        """Get current speed multiplier (1, 120, or 240)."""
        for speed, mpt in self.SPEED_PRESETS.items():
            if abs(self.minutes_per_tick - mpt) < 0.01:
                return speed
        # Fallback: calculate from minutes_per_tick
        # speed = (minutes_per_tick * 60) / tick_seconds
        # With tick_seconds=5: speed = minutes_per_tick * 12
        return int(round(self.minutes_per_tick * 12))
    # Reset coordination with the background clinical loop (see
    # app/api/simulation.py reset/demo_start and app/main.py _engine_loop).
    # `resetting` makes the loop skip new passes during a wipe+reseed;
    # `pass_in_flight` lets reset wait for an already-running pass so a
    # reset transaction never interleaves with background writes.
    resetting: bool = False
    pass_in_flight: bool = False
    # Observable reset lifecycle (managed by _schedule_reset/_reset_worker
    # in app/api/simulation.py). States: idle|running|completed|failed.
    # Timestamps are UTC ISO strings (JSON-safe); error is sanitized —
    # never a traceback or SQL.
    reset_state: str = "idle"
    reset_started_at: str | None = None
    reset_finished_at: str | None = None
    reset_error: str | None = None
    # Observable reset progress (same managers, plus the backfill progress
    # callback in _do_reset_sync). Additive only: older frontends ignore
    # the extra keys. Stage is one of wait-for-clinical-pass | wipe |
    # backfill | audit, or None when no reset is running. "backfill" is the
    # 72-pass reseed that includes the V1 hourly inference; the pass
    # counters track it (BACKFILL_MINUTES/step = 72 passes).
    reset_stage: str | None = None
    reset_pass_completed: int = 0
    reset_pass_total: int = 0

    # -- seeding ------------------------------------------------------------
    def seed(self, session: Session, sim_start: datetime) -> None:
        """sim_start is the LIVE start time. The engine clock begins
        BACKFILL_MINUTES earlier so history can be generated."""
        backfill_start = sim_start - timedelta(minutes=BACKFILL_MINUTES)
        self.sim_now = backfill_start
        self.session_started_at = sim_start
        self.patients = {}
        self._free_beds = {}
        self._next_display_seq = max(int(d.split("-")[1]) for d, *_ in ROSTER) + 1
        existing = {p.display_id: p for p in session.query(Patient).all()}
        for i, (disp, bed, unit, age, sex, scenario, dur) in enumerate(ROSTER):
            row = existing.get(disp)
            if row is None:
                row = Patient(display_id=disp, bed=bed, unit=unit, age_group=age,
                              sex=sex, scenario=scenario, status="MONITORING",
                              created_at=sim_start)
                session.add(row)
                session.flush()
            rng = random.Random(10_000 + i * 37)  # deterministic: reset replays identically
            if disp == "P-1047":
                base = {"heart_rate": 88.0, "respiratory_rate": 17.0,
                        "systolic_bp": 118.0, "diastolic_bp": 76.0,
                        "spo2": 97.0, "temperature": 37.2}
            else:
                base = {
                    "heart_rate": rng.uniform(66, 88),
                    "respiratory_rate": rng.uniform(13, 18),
                    "systolic_bp": rng.uniform(108, 128),
                    "diastolic_bp": rng.uniform(64, 82),
                    "spo2": rng.uniform(96.5, 99),
                    "temperature": rng.uniform(36.5, 37.1),
                }
            # Scenario clock positioned so that at live start the patient
            # is SCENARIO_START_OFFSET minutes into their curve.
            elapsed = SCENARIO_START_OFFSET.get(scenario, 0.0) - BACKFILL_MINUTES
            sim = PatientSim(db_id=row.id, display_id=disp, scenario=scenario,
                             duration_min=float(dur), base=base, cur=dict(base),
                             rng=rng, scenario_elapsed=elapsed,
                             next_spike_at=rng.uniform(60, 240),
                             wander_phase=rng.uniform(0, 6.28))
            sim.next_lab_at = backfill_start + timedelta(
                minutes=rng.uniform(10, 100))
            # LOS draw goes last so the pre-existing RNG stream is unchanged.
            sim.discharge_at = backfill_start + timedelta(
                hours=_los_hours_for(rng, scenario, float(dur)))
            self.patients[disp] = sim
        session.commit()

    # -- restart recovery -----------------------------------------------------
    def rehydrate(self, session: Session) -> None:
        """Rebuild live simulator state from an existing database.

        Used when the process restarts against a populated DB (e.g. a
        host spin-down/wake): seed() is skipped because patients already
        exist, but without this the engine would sit empty forever.
        Construction mirrors seed() exactly — same base vitals, same
        per-patient RNG seeding — then each patient's current physiology
        is overlaid from their latest VALID observations and their
        scenario clock is positioned to match, so trajectories keep
        evolving sensibly instead of restarting from baseline.
        """
        self.status = "RUNNING"
        self.mode = "STANDARD"
        self.minutes_per_tick = 10.0  # 120x default (10 sim-min per 5 real-sec tick)
        self.patients = {}
        self._free_beds = {}

        latest = session.query(func.max(Observation.timestamp)).scalar()
        self.sim_now = latest or datetime.now().replace(microsecond=0)
        self.session_started_at = self.sim_now
        sim_now = self.sim_now

        # Turnover: only live (MONITORING) patients are resurrected.
        # Discharged rows stay in history; replacement admissions (not in
        # the original roster) resume via _rehydrate_admission below.
        monitoring = {
            p.display_id: p
            for p in session.query(Patient)
            .filter(Patient.status == "MONITORING").all()
        }
        seqs = []
        for did in monitoring:
            try:
                seqs.append(int(did.split("-")[1]))
            except (ValueError, IndexError):
                pass
        self._next_display_seq = (max(seqs) + 1) if seqs else 1292
        roster_displays = {r[0] for r in ROSTER}

        rows_by_id = monitoring
        cur_vitals = ["heart_rate", "respiratory_rate", "systolic_bp",
                      "diastolic_bp", "spo2", "temperature"]
        for i, (disp, _bed, _unit, _age, _sex, _scenario, dur) \
                in enumerate(ROSTER):
            row = rows_by_id.get(disp)
            if row is None:
                continue
            # Mirror seed(): identical base and identical RNG stream.
            rng = random.Random(10_000 + i * 37)
            if disp == "P-1047":
                base = {"heart_rate": 88.0, "respiratory_rate": 17.0,
                        "systolic_bp": 118.0, "diastolic_bp": 76.0,
                        "spo2": 97.0, "temperature": 37.2}
            else:
                base = {
                    "heart_rate": rng.uniform(66, 88),
                    "respiratory_rate": rng.uniform(13, 18),
                    "systolic_bp": rng.uniform(108, 128),
                    "diastolic_bp": rng.uniform(64, 82),
                    "spo2": rng.uniform(96.5, 99),
                    "temperature": rng.uniform(36.5, 37.1),
                }

            scenario = row.scenario
            duration = float(dur)
            if scenario in ("gradual_deterioration", "rapid_deterioration") \
                    and duration <= 0:
                duration = 120.0

            sim = PatientSim(db_id=row.id, display_id=disp,
                             scenario=scenario, duration_min=duration,
                             base=base, cur=dict(base), rng=rng,
                             next_spike_at=rng.uniform(60, 240),
                             wander_phase=rng.uniform(0, 6.28))
            sim.next_lab_at = sim_now + timedelta(
                minutes=rng.uniform(10, 100))
            # LOS draw goes last so the pre-existing RNG stream is unchanged.
            # Legacy rows have admitted_at=None: admission = created_at - 6h.
            admission = row.created_at - timedelta(minutes=BACKFILL_MINUTES)
            sim.discharge_at = admission + timedelta(
                hours=_los_hours_for(rng, scenario, duration))

            # Current physiology: latest VALID reading per vital,
            # falling back to baseline where none exists.
            recent = (
                session.query(Observation)
                .filter(Observation.patient_id == row.id,
                        Observation.quality == "VALID",
                        Observation.value.isnot(None),
                        Observation.measurement_type.in_(cur_vitals))
                .order_by(Observation.timestamp.desc(), Observation.id.desc())
                .limit(300)
                .all()
            )
            seen: set[str] = set()
            for obs in recent:
                if obs.measurement_type not in seen:
                    sim.cur[obs.measurement_type] = float(obs.value)
                    seen.add(obs.measurement_type)
                if len(seen) == len(cur_vitals):
                    break

            # Position the scenario clock so the deterioration
            # multiplier implied by the current heart rate is preserved.
            m_est = max(0.0, min(1.0, (
                sim.cur["heart_rate"] - base["heart_rate"]
            ) / DETERIORATION["heart_rate"]))
            if scenario in ("gradual_deterioration", "rapid_deterioration"):
                sim.scenario_elapsed = \
                    _invert_smoothstep(m_est) * duration
            elif scenario == "moderate" and duration > 0:
                sim.scenario_elapsed = \
                    _invert_smoothstep(m_est / 0.45) * duration
            elif scenario == "recovery" and duration > 0:
                sim.scenario_elapsed = \
                    _invert_smoothstep(1.0 - m_est / 0.8) * duration
            sim.last_progress = self._multiplier(sim)
            self.patients[disp] = sim

        # Replacement admissions from turnover (not in the original roster):
        # rebuild deterministic state by replaying their admission draws.
        for disp, row in monitoring.items():
            if disp in roster_displays:
                continue
            self.patients[disp] = self._rehydrate_admission(row, sim_now, session)

        # Beds freed by discharge with no replacement yet become available
        # immediately after a restart (turnover delay is not persisted).
        occupied = {p.bed for p in monitoring.values()}
        self._free_beds = {
            bed: sim_now for bed in ROSTER_BEDS if bed not in occupied
        }

    def _rehydrate_admission(self, row: Patient, sim_now: datetime,
                             session: Session) -> PatientSim:
        """Rebuild a turnover-admitted patient's sim state after restart."""
        seq = int(row.display_id.split("-")[1])
        rng = random.Random(10_000 + 37 * seq)
        profile = _admission_profile(rng)
        # True admission time is known: position the scenario clock exactly.
        elapsed_min = max(
            0.0, (sim_now - row.admitted_at).total_seconds() / 60.0
        ) if row.admitted_at else 0.0
        sim = PatientSim(
            db_id=row.id, display_id=row.display_id, scenario=row.scenario,
            duration_min=profile["duration_min"],
            base=profile["base"], cur=dict(profile["base"]), rng=rng,
            scenario_elapsed=elapsed_min,
            discharge_at=(row.admitted_at + timedelta(hours=profile["los_hours"])
                          if row.admitted_at else None),
            next_spike_at=rng.uniform(60, 240),
            wander_phase=rng.uniform(0, 6.28),
        )
        sim.next_lab_at = sim_now + timedelta(minutes=rng.uniform(10, 100))
        # Overlay current physiology from latest VALID observations.
        cur_vitals = ["heart_rate", "respiratory_rate", "systolic_bp",
                      "diastolic_bp", "spo2", "temperature"]
        recent = (
            session.query(Observation)
            .filter(Observation.patient_id == row.id,
                    Observation.quality == "VALID",
                    Observation.value.isnot(None),
                    Observation.measurement_type.in_(cur_vitals))
            .order_by(Observation.timestamp.desc(), Observation.id.desc())
            .limit(300)
            .all()
        )
        seen: set[str] = set()
        for obs in recent:
            if obs.measurement_type not in seen:
                sim.cur[obs.measurement_type] = float(obs.value)
                seen.add(obs.measurement_type)
            if len(seen) == len(cur_vitals):
                break
        sim.last_progress = self._multiplier(sim)
        return sim

    # -- physiology ---------------------------------------------------------
    def _multiplier(self, sim: PatientSim) -> float:
        """Scenario progress 0..1 (1 = fully deteriorated / abnormal)."""
        if sim.scenario in ("gradual_deterioration", "rapid_deterioration"):
            return _smoothstep(sim.scenario_elapsed / sim.duration_min) \
                if sim.duration_min else 0.0
        if sim.scenario == "moderate":
            p = min(1.0, sim.scenario_elapsed / sim.duration_min) if sim.duration_min else 1.0
            return 0.45 * _smoothstep(p)
        if sim.scenario == "recovery":
            p = min(1.0, sim.scenario_elapsed / sim.duration_min) if sim.duration_min else 1.0
            return 0.8 * (1.0 - _smoothstep(p))
        return 0.0

    def _advance_physiology(self, sim: PatientSim, minutes: float) -> None:
        sim.scenario_elapsed += minutes
        m = self._multiplier(sim)
        sim.last_progress = m
        target = {k: sim.base[k] + DETERIORATION[k] * m for k in DETERIORATION}

        if sim.scenario == "transient":
            # Single-system spike (heart rate) on a repeating cycle.
            if sim.scenario_elapsed >= sim.next_spike_at and sim.spike_until < 0:
                sim.spike_until = sim.scenario_elapsed + sim.rng.uniform(18, 30)
                sim.next_spike_at = sim.scenario_elapsed + sim.rng.uniform(200, 320)
            if 0 <= sim.spike_until and sim.scenario_elapsed <= sim.spike_until:
                target["heart_rate"] = sim.base["heart_rate"] + 32.0

        tau = 16.0  # minutes: first-order approach to target (no jumps)
        k = 1 - math.exp(-minutes / tau)
        noise_sd = {"heart_rate": 1.1, "respiratory_rate": 0.45, "systolic_bp": 1.4,
                    "diastolic_bp": 1.1, "spo2": 0.22, "temperature": 0.035}
        sim.wander_phase += minutes / 47.0
        for idx, vital in enumerate(target):
            wander = math.sin(sim.wander_phase + idx * 1.7) * noise_sd[vital] * 0.7
            sim.cur[vital] += (target[vital] - sim.cur[vital]) * k
            sim.cur[vital] += sim.rng.gauss(0, noise_sd[vital]) * (minutes ** 0.5) * 0.5 + wander * 0.1
        # Diastolic tracks systolic coherently.
        sim.cur["diastolic_bp"] = max(35.0, min(sim.cur["diastolic_bp"],
                                        sim.cur["systolic_bp"] - 25))

    # -- patient turnover --------------------------------------------------
    def _discharge_due(self, session: Session, sim: PatientSim, now: datetime) -> bool:
        """Whether a patient should be discharged this tick.

        Guards (all must pass):
        * LOS target reached;
        * deterioration showcase not still in progress;
        * no *recent* active alerts — an ACTIVE_STATUSES alert blocks
          discharge only while its latest workflow activity
          (created/acknowledged/escalated) is within
          DISCHARGE_ALERT_RECENCY_HOURS of the simulator's clinical `now`.
          Older alerts are stale workflow state: they no longer block and
          are resolved (audit-kept) by _discharge_patient.
        """
        if sim.discharge_at is None or now < sim.discharge_at:
            return False
        if sim.scenario in ("gradual_deterioration", "rapid_deterioration"):
            if sim.scenario_elapsed < sim.duration_min:
                return False
        cutoff = _as_naive(now) - timedelta(hours=DISCHARGE_ALERT_RECENCY_HOURS)
        active = (
            session.query(Alert.created_at, Alert.acknowledged_at,
                          Alert.escalated_at)
            .filter(Alert.patient_id == sim.db_id,
                    Alert.status.in_(ACTIVE_STATUSES))
            .all()
        )
        for created_at, acknowledged_at, escalated_at in active:
            if _alert_latest_activity(created_at, acknowledged_at,
                                      escalated_at) >= cutoff:
                return False  # fresh active alert: safety guard holds
        return True

    def _discharge_patient(self, session: Session, sim: PatientSim,
                           now: datetime, transitions: list[dict]) -> None:
        """Discharge: resolve alerts, flip status, free the bed.

        The Patient row is RETAINED (history preserved); only the status
        changes and the sim is dropped. A replacement is admitted once the
        bed turnover delay elapses.
        """
        row = session.get(Patient, sim.db_id)
        for alert in (
            session.query(Alert)
            .filter(Alert.patient_id == row.id,
                    Alert.status.in_(ACTIVE_STATUSES))
            .all()
        ):
            # Only stale alerts can reach here: _discharge_due blocks
            # discharge while any alert has recent workflow activity.
            # Records are kept; resolution is workflow cleanup, NOT a claim
            # that model/clinical risk normalized.
            alert.status = "RESOLVED"
            alert.resolved_at = now
            write_audit(
                session, "ALERT_RESOLVED", now,
                patient_id=row.id, alert_id=alert.id,
                metadata={
                    "reason": "Resolved during simulated discharge after "
                              "alert became stale",
                },
            )
            transitions.append({"kind": "alert_resolved", "alert_id": alert.id,
                                "display_id": sim.display_id, "db_id": row.id})
        row.status = "DISCHARGED"
        row.discharged_at = now
        write_audit(session, "PATIENT_DISCHARGED", now, patient_id=row.id,
                    metadata={"display_id": row.display_id, "bed": row.bed,
                              "scenario": sim.scenario})
        self._free_beds[row.bed] = now + timedelta(
            hours=sim.rng.uniform(*BED_TURNOVER_HOURS))
        del self.patients[sim.display_id]
        # Egress optimization: evict discharged patient from incremental caches.
        # DB rows are retained (history preserved); only the in-memory
        # window is freed. A new admission gets a new patient_id.
        from app.services.clinical_loop import _obs_window_cache, _v1_scored_cache
        _obs_window_cache.evict_patient(row.id)
        _v1_scored_cache.evict_patient(row.id)
        transitions.append({"kind": "discharged", "display_id": sim.display_id,
                            "db_id": row.id, "bed": row.bed})

    def _admit_patient(self, session: Session, now: datetime,
                       bed: str, unit: str, transitions: list[dict]) -> None:
        """Admit a replacement patient: brand-new row, fresh simulation state.

        New database ID, truthful created_at/admitted_at (= now, so ICULOS
        restarts at 1 via admission_time_for), fresh baseline/scenario from
        a patient-id-seeded RNG. No V1/DEMO/observation/alert history is
        inherited — there is nothing to inherit from.
        """
        seq = self._next_display_seq
        self._next_display_seq += 1
        display_id = f"P-{seq}"
        rng = random.Random(10_000 + 37 * seq)
        profile = _admission_profile(rng)
        row = Patient(
            display_id=display_id, bed=bed, unit=unit,
            age_group=profile["age_group"], sex=profile["sex"],
            scenario=profile["scenario"], status="MONITORING",
            created_at=now, admitted_at=now, discharged_at=None,
        )
        session.add(row)
        session.flush()  # assign row.id before sim construction
        sim = PatientSim(
            db_id=row.id, display_id=display_id,
            scenario=profile["scenario"],
            duration_min=profile["duration_min"],
            base=profile["base"], cur=dict(profile["base"]), rng=rng,
            scenario_elapsed=0.0,
            discharge_at=now + timedelta(hours=profile["los_hours"]),
            next_spike_at=rng.uniform(60, 240),
            wander_phase=rng.uniform(0, 6.28),
        )
        sim.next_lab_at = now + timedelta(minutes=rng.uniform(10, 100))
        sim.last_progress = 0.0
        self.patients[display_id] = sim
        write_audit(session, "PATIENT_ADMITTED", now, patient_id=row.id,
                    metadata={"display_id": display_id, "bed": bed,
                              "scenario": profile["scenario"]})
        transitions.append({"kind": "admitted", "display_id": display_id,
                            "db_id": row.id, "bed": bed})

    # -- observation generation --------------------------------------------
    def produce(self, session: Session, minutes: float,
                buffer=None) -> tuple[list[dict], list[dict]]:
        """Advance the clock, run turnover, generate observations.

        Returns (updates, transitions): per-patient live updates for the
        WebSocket stream, plus turnover transitions
        (discharged/admitted/alert_resolved) for run_pass to broadcast.

        `buffer`: optional BackfillBuffer. When provided, generated
        observations are also appended to the buffer's pending state.
        None = live simulation (no buffering).
        """
        assert self.sim_now is not None
        self.sim_now += timedelta(minutes=minutes)
        now = self.sim_now
        transitions: list[dict] = []

        # Turnover first: discharges (capped per pass), then admissions for
        # beds whose turnover delay has elapsed. New admissions join the
        # physiology loop below in the same tick.
        discharged = 0
        for sim in list(self.patients.values()):
            if discharged >= MAX_DISCHARGES_PER_PASS:
                break
            if self._discharge_due(session, sim, now):
                self._discharge_patient(session, sim, now, transitions)
                # Step 3: Clean up buffer for discharged patient.
                # The DB row is retained (history preserved), but the patient
                # will no longer be scored, so free the memory.
                if buffer is not None:
                    buffer.remove_patient(sim.db_id)
                discharged += 1
        for bed in [b for b, ready in self._free_beds.items() if now >= ready]:
            self._admit_patient(session, now, bed, _unit_for_bed(bed),
                                transitions)
            del self._free_beds[bed]

        rows: list[dict] = []
        updates: list[dict] = []

        for sim in self.patients.values():
            self._advance_physiology(sim, minutes)
            noisy = sim.scenario == "noisy"
            set_missing = noisy and sim.rng.random() < 0.08
            qualities: list[str] = []
            vitals_payload: dict[str, float | None] = {}
            for vital in ["heart_rate", "respiratory_rate", "systolic_bp",
                          "diastolic_bp", "spo2", "temperature"]:
                value = sim.cur[vital]
                quality = "VALID"
                stored = round(value, 1)
                if set_missing:
                    quality, stored = "MISSING", None
                elif noisy and sim.rng.random() < 0.03:
                    quality = "INVALID"
                    stored = round(value * 2.1, 1)  # sensor fault spike, flagged
                elif sim.rng.random() < 0.004:
                    quality, stored = "MISSING", None
                qualities.append(quality)
                vitals_payload[vital] = None if quality == "MISSING" else stored
                # Dicts for bulk insert (see _bulk_insert_observations):
                # identical values to the previous per-row ORM inserts.
                rows.append({
                    "patient_id": sim.db_id, "timestamp": now,
                    "measurement_type": vital, "value": stored,
                    "unit": UNITS[vital], "source": "VIRTUAL_MONITOR",
                    "quality": quality})
            sbp, dbp = sim.cur["systolic_bp"], sim.cur["diastolic_bp"]
            map_value = None if set_missing else round((sbp + 2 * dbp) / 3, 1)
            vitals_payload["mean_arterial_pressure"] = map_value
            rows.append({
                "patient_id": sim.db_id, "timestamp": now,
                "measurement_type": "mean_arterial_pressure",
                "value": map_value,
                "unit": UNITS["mean_arterial_pressure"],
                "source": "VIRTUAL_MONITOR",
                "quality": "MISSING" if set_missing else "VALID"})

            if set_missing:
                data_quality = "MISSING"
            elif "INVALID" in qualities or "MISSING" in qualities:
                data_quality = "DEGRADED"
            else:
                data_quality = "VALID"

            labs_payload = None
            if sim.next_lab_at and now >= sim.next_lab_at:
                lab_rows = self._labs(sim, now)
                rows.extend(lab_rows)
                labs_payload = [
                    {"name": r["measurement_type"], "value": r["value"],
                     "unit": r["unit"], "measured_at": now}
                    for r in lab_rows
                ]
                sim.next_lab_at = now + timedelta(
                    minutes=sim.rng.uniform(100, 160))

            updates.append({
                "db_id": sim.db_id, "display_id": sim.display_id,
                "vitals": vitals_payload, "data_quality": data_quality,
                "labs": labs_payload, "measured_at": now,
            })

        # Bulk insert: one executemany per chunk instead of one INSERT
        # per row (~176 round-trips). Chunked at 100 rows to respect
        # SQLite (999 vars) and PostgreSQL (65535 vars) parameter limits.
        # The caller (run_pass) commits once per pass; a failure here
        # rolls back the entire pass, never a partial one.
        self._bulk_insert_observations(session, rows)
        # Feed the backfill buffer (goes to pending; merged on commit).
        if buffer is not None:
            buffer.add_observations(rows)
        return updates, transitions

    @staticmethod
    def _bulk_insert_observations(session, rows: list[dict]) -> None:
        """Insert observation dicts in chunks. Values are identical to the
        previous per-row ORM inserts; only the round-trip count changes."""
        CHUNK = 100
        for i in range(0, len(rows), CHUNK):
            session.bulk_insert_mappings(Observation, rows[i:i + CHUNK])

    def _labs(self, sim: PatientSim, now: datetime) -> list[dict]:
        m = sim.last_progress
        vals = {
            "wbc": 7.0 + 9.0 * m + sim.rng.gauss(0, 0.4),
            "lactate": 0.9 + 2.9 * m + sim.rng.gauss(0, 0.12),
            "creatinine": 0.9 + 0.7 * m + sim.rng.gauss(0, 0.05),
            "platelets": 245 - 115 * m + sim.rng.gauss(0, 7),
        }
        return [{
            "patient_id": sim.db_id, "timestamp": now,
            "measurement_type": k, "value": round(max(0.1, v), 2),
            "unit": UNITS[k], "source": "VIRTUAL_LIS", "quality": "VALID"}
            for k, v in vals.items()]

    # -- controls -------------------------------------------------------------
    def deteriorate(self, display_id: str) -> bool:
        sim = self.patients.get(display_id)
        if sim is None:
            return False
        sim.scenario = "rapid_deterioration"
        # EVENT_DEMO acceleration: 30-min deterioration for demo purposes.
        # STANDARD mode preserves the 90-min clinical realism duration.
        # This is a SIMULATED TEST ACTION — in real deployment, deterioration
        # pace is determined by actual patient physiology, not configuration.
        if self.mode == "EVENT_DEMO":
            sim.duration_min = 30.0
        else:
            sim.duration_min = 90.0
        sim.scenario_elapsed = sim.last_progress * sim.duration_min  # continue from current state
        return True

    def deteriorate_accelerated(self, display_id: str) -> bool:
        """One-click accelerated deterioration for evaluation demos.

        Works from any mode (STANDARD or EVENT_DEMO) with a 60-simulated-minute
        rapid deterioration scenario. This is explicitly a SIMULATED TEST ACTION
        for demonstration purposes — real clinical deterioration pace is
        determined by patient physiology, not configuration.

        The 60-minute duration ensures:
        - At 120x (10 min/tick): 6 ticks to complete, visible in ~30 real sec
        - At 240x (20 min/tick): 3 ticks to complete, visible in ~15 real sec
        - At 1x (0.083 min/tick): smooth progression over many ticks
        
        Smooth, physiologically coherent transitions are maintained via the
        existing tau=16min smoothing and smoothstep progression. The duration
        is chosen to avoid single-tick completion at high speeds while
        providing visible results within the 15-30 second evaluation window.
        """
        sim = self.patients.get(display_id)
        if sim is None:
            return False
        sim.scenario = "rapid_deterioration"
        sim.duration_min = 60.0  # Accelerated for demo visibility across speeds
        sim.scenario_elapsed = sim.last_progress * sim.duration_min
        return True


hospital = VirtualHospital()
