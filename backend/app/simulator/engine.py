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

from app.models.tables import Observation, Patient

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


@dataclass
class VirtualHospital:
    status: str = "RUNNING"             # RUNNING / PAUSED
    mode: str = "STANDARD"              # STANDARD / EVENT_DEMO
    minutes_per_tick: float = 2.0
    sim_now: datetime | None = None
    session_started_at: datetime | None = None
    patients: dict[str, PatientSim] = field(default_factory=dict)

    # -- seeding ------------------------------------------------------------
    def seed(self, session: Session, sim_start: datetime) -> None:
        """sim_start is the LIVE start time. The engine clock begins
        BACKFILL_MINUTES earlier so history can be generated."""
        backfill_start = sim_start - timedelta(minutes=BACKFILL_MINUTES)
        self.sim_now = backfill_start
        self.session_started_at = sim_start
        self.patients = {}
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
        self.minutes_per_tick = 2.0
        self.patients = {}

        latest = session.query(func.max(Observation.timestamp)).scalar()
        self.sim_now = latest or datetime.now().replace(microsecond=0)
        self.session_started_at = self.sim_now
        sim_now = self.sim_now

        rows_by_id = {p.display_id: p for p in session.query(Patient).all()}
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

    # -- observation generation --------------------------------------------
    def produce(self, session: Session, minutes: float) -> list[dict]:
        """Advance the clock, generate one vitals set per patient (plus labs
        when due), persist as observations. Returns per-patient live updates
        (vitals + data quality) for the WebSocket stream."""
        assert self.sim_now is not None
        self.sim_now += timedelta(minutes=minutes)
        now = self.sim_now
        rows: list[Observation] = []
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
                rows.append(Observation(
                    patient_id=sim.db_id, timestamp=now, measurement_type=vital,
                    value=stored, unit=UNITS[vital], source="VIRTUAL_MONITOR",
                    quality=quality))
            sbp, dbp = sim.cur["systolic_bp"], sim.cur["diastolic_bp"]
            map_value = None if set_missing else round((sbp + 2 * dbp) / 3, 1)
            vitals_payload["mean_arterial_pressure"] = map_value
            rows.append(Observation(
                patient_id=sim.db_id, timestamp=now,
                measurement_type="mean_arterial_pressure",
                value=map_value,
                unit=UNITS["mean_arterial_pressure"], source="VIRTUAL_MONITOR",
                quality="MISSING" if set_missing else "VALID"))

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
                    {"name": r.measurement_type, "value": r.value, "unit": r.unit,
                     "measured_at": now}
                    for r in lab_rows
                ]
                sim.next_lab_at = now + timedelta(
                    minutes=sim.rng.uniform(100, 160))

            updates.append({
                "db_id": sim.db_id, "display_id": sim.display_id,
                "vitals": vitals_payload, "data_quality": data_quality,
                "labs": labs_payload, "measured_at": now,
            })

        session.add_all(rows)
        session.commit()
        return updates

    def _labs(self, sim: PatientSim, now: datetime) -> list[Observation]:
        m = sim.last_progress
        vals = {
            "wbc": 7.0 + 9.0 * m + sim.rng.gauss(0, 0.4),
            "lactate": 0.9 + 2.9 * m + sim.rng.gauss(0, 0.12),
            "creatinine": 0.9 + 0.7 * m + sim.rng.gauss(0, 0.05),
            "platelets": 245 - 115 * m + sim.rng.gauss(0, 7),
        }
        return [Observation(patient_id=sim.db_id, timestamp=now,
                            measurement_type=k, value=round(max(0.1, v), 2),
                            unit=UNITS[k], source="VIRTUAL_LIS", quality="VALID")
                for k, v in vals.items()]

    # -- controls -------------------------------------------------------------
    def deteriorate(self, display_id: str) -> bool:
        sim = self.patients.get(display_id)
        if sim is None:
            return False
        sim.scenario = "rapid_deterioration"
        sim.duration_min = 90.0
        sim.scenario_elapsed = sim.last_progress * 90.0  # continue from current state
        return True


hospital = VirtualHospital()
