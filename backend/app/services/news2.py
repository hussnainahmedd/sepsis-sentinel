"""NEWS2 (National Early Warning Score 2) — Royal College of
Physicians, adult patients, SpO2 Scale 1.

This is a faithful implementation of the official NEWS2 scoring
chart (RCP, 2017 revision). It scores PHYSIOLOGICAL RISK only — it
is not a sepsis probability, not a cardiac-risk probability, and not
a diagnosis of any kind.

Completeness rule (patient-safety critical): the camera channel
measures five parameters (respiratory rate, SpO2, systolic BP, heart
rate, temperature). NEWS2 has seven (those five plus supplemental
oxygen and consciousness/ACVPU). A score computed from a subset is
reported as a PARTIAL score over the measured parameters, with the
missing ones named — never presented as a complete NEWS2. When
oxygen/ACVPU are supplied by a clinician they are included and the
score can be complete.

Reference: Royal College of Physicians — National Early Warning
Score (NEWS) 2: https://www.rcp.ac.uk/resources/
national-early-warning-score-news-2/
"""
from __future__ import annotations

from dataclasses import dataclass


# Each band function returns 0..3 exactly per the RCP chart.

def _score_respiratory_rate(v: float) -> int:
    if v <= 8:
        return 3
    if v <= 11:
        return 1
    if v <= 20:
        return 0
    if v <= 24:
        return 2
    return 3


def _score_spo2_scale1(v: float) -> int:
    if v <= 91:
        return 3
    if v <= 93:
        return 2
    if v <= 95:
        return 1
    return 0


def _score_systolic_bp(v: float) -> int:
    if v <= 90:
        return 3
    if v <= 100:
        return 2
    if v <= 110:
        return 1
    if v <= 219:
        return 0
    return 3


def _score_heart_rate(v: float) -> int:
    if v <= 40:
        return 3
    if v <= 50:
        return 1
    if v <= 90:
        return 0
    if v <= 110:
        return 1
    if v <= 130:
        return 2
    return 3


def _score_temperature(v: float) -> int:
    if v <= 35.0:
        return 3
    if v <= 36.0:
        return 1
    if v <= 38.0:
        return 0
    if v <= 39.0:
        return 1
    return 2  # >= 39.1 scores 2 in NEWS2 — there is no 3 band


PARAMETER_SCORERS = {
    "respiratory_rate": _score_respiratory_rate,
    "spo2": _score_spo2_scale1,
    "systolic_bp": _score_systolic_bp,
    "heart_rate": _score_heart_rate,
    "temperature": _score_temperature,
}

#: All seven NEWS2 parameters (camera measures the first five).
ALL_PARAMETERS = ("respiratory_rate", "spo2", "systolic_bp",
                  "heart_rate", "temperature",
                  "supplemental_oxygen", "consciousness")


@dataclass
class News2Result:
    total: int                      # sum over MEASURED parameters
    complete: bool                  # all 7 parameters present
    per_parameter: dict[str, int]   # parameter -> 0..3
    missing: list[str]              # parameters not supplied
    max_single: int                 # highest single-parameter score
    red_single: bool                # any single parameter scored 3

    def to_dict(self) -> dict:
        return {
            "total": self.total,
            "complete": self.complete,
            "basis": ("complete NEWS2" if self.complete else
                      "partial NEWS2 over measured parameters"),
            "per_parameter": dict(self.per_parameter),
            "missing": list(self.missing),
            "max_single_parameter": self.max_single,
            "single_parameter_red": self.red_single,
        }


def score_news2(vitals: dict[str, float],
                supplemental_oxygen: bool | None = None,
                consciousness: str | None = None) -> News2Result:
    """Score the supplied vitals. Missing inputs stay missing.

    vitals keys: respiratory_rate, spo2, systolic_bp, heart_rate,
    temperature. consciousness: 'A' (alert, 0) or any of 'C','V','P',
    'U' / 'new confusion' (3), per the RCP chart.
    """
    per: dict[str, int] = {}
    for name, scorer in PARAMETER_SCORERS.items():
        if name in vitals and vitals[name] is not None:
            per[name] = scorer(float(vitals[name]))
    if supplemental_oxygen is not None:
        per["supplemental_oxygen"] = 2 if supplemental_oxygen else 0
    if consciousness is not None:
        per["consciousness"] = 0 if consciousness.strip().upper() == "A" else 3
    missing = [p for p in ALL_PARAMETERS if p not in per]
    scores = list(per.values())
    return News2Result(
        total=sum(scores),
        complete=not missing,
        per_parameter=per,
        missing=missing,
        max_single=max(scores) if scores else 0,
        red_single=any(s == 3 for s in scores),
    )
