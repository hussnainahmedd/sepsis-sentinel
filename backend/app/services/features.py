"""Temporal feature engineering.

The risk engine never looks at a single reading in isolation. Given a
patient's stored observation history it derives, per vital sign:

  current value · value 30 clinical-minutes ago · delta · slope (per hour)
  rolling mean / min / max / std over the trailing hour

plus how long multiple systems have been simultaneously abnormal
(sustained-abnormality duration). Trajectory matters — that is the
point of the system.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta

VITAL_KEYS = ["heart_rate", "respiratory_rate", "systolic_bp", "spo2", "temperature"]

# MAP is derived from systolic/diastolic but scored as its own signal.
SCORED_KEYS = ["heart_rate", "respiratory_rate", "blood_pressure", "spo2", "temperature"]


@dataclass
class VitalFeatures:
    current: float | None = None
    value_30m_ago: float | None = None
    delta_30m: float | None = None
    slope_per_hour: float | None = None
    rolling_mean: float | None = None
    rolling_min: float | None = None
    rolling_max: float | None = None
    rolling_std: float | None = None


@dataclass
class FeatureSet:
    vitals: dict[str, VitalFeatures] = field(default_factory=dict)
    map_current: float | None = None
    minutes_multi_abnormal: float = 0.0
    point_count: int = 0


def _slope(points: list[tuple[float, float]]) -> float | None:
    """Least-squares slope per hour from (minutes_offset, value) points."""
    if len(points) < 2:
        return None
    n = len(points)
    mx = sum(p[0] for p in points) / n
    my = sum(p[1] for p in points) / n
    num = sum((p[0] - mx) * (p[1] - my) for p in points)
    den = sum((p[0] - mx) ** 2 for p in points)
    if den == 0:
        return 0.0
    return (num / den) * 60.0  # per hour


def _mildly_abnormal(vital: str, value: float) -> bool:
    """Loose 'worth watching' bands used only for duration tracking."""
    if vital == "heart_rate":
        return value > 95 or value < 55
    if vital == "respiratory_rate":
        return value > 19 or value < 10
    if vital == "systolic_bp":
        return value < 105 or value > 145
    if vital == "spo2":
        return value < 96
    if vital == "temperature":
        return value > 37.6 or value < 35.9
    return False


def build_features(
    rows: list[dict],
    now: datetime,
) -> FeatureSet:
    """rows: tidy observation dicts for ONE patient (any order), each with
    timestamp / measurement_type / value / quality. Invalid or missing
    measurements are ignored for scoring, exactly as the UI reports them.
    """
    series: dict[str, list[tuple[datetime, float]]] = {k: [] for k in VITAL_KEYS}
    bp_points: list[tuple[datetime, float, float]] = []

    for r in rows:
        if r["timestamp"] > now:
            continue  # never score the future (defensive; queries also filter)
        if r.get("quality") in ("INVALID", "MISSING") or r.get("value") is None:
            continue
        mt = r["measurement_type"]
        if mt in series:
            series[mt].append((r["timestamp"], float(r["value"])))

    for k in series:
        series[k].sort()

    feats = FeatureSet()
    window_start = now - timedelta(minutes=60)
    ref_30m = now - timedelta(minutes=30)

    for key in VITAL_KEYS:
        pts = series[key]
        vf = VitalFeatures()
        if pts:
            vf.current = pts[-1][1]
            # value closest to 30 minutes ago
            past = [p for p in pts if p[0] <= ref_30m]
            if past:
                vf.value_30m_ago = past[-1][1]
                vf.delta_30m = vf.current - vf.value_30m_ago
            hour_pts = [( (p[0] - window_start).total_seconds() / 60.0, p[1])
                        for p in pts if p[0] >= window_start]
            if hour_pts:
                vals = [p[1] for p in hour_pts]
                vf.rolling_mean = sum(vals) / len(vals)
                vf.rolling_min = min(vals)
                vf.rolling_max = max(vals)
                if len(vals) > 1:
                    m = vf.rolling_mean
                    vf.rolling_std = (sum((v - m) ** 2 for v in vals) / len(vals)) ** 0.5
                vf.slope_per_hour = _slope(hour_pts)
        feats.vitals[key] = vf

    # MAP from the most recent blood-pressure pair (stored as separate rows
    # sharing a timestamp).
    sbp = series.get("systolic_bp", [])
    if sbp:
        latest_t, latest_sbp = sbp[-1]
        dbp_rows = [r for r in rows
                    if r["measurement_type"] == "diastolic_bp"
                    and r.get("value") is not None
                    and r.get("quality") not in ("INVALID", "MISSING")]
        dbp_rows.sort(key=lambda r: r["timestamp"])
        if dbp_rows:
            dbp = float(dbp_rows[-1]["value"])
            feats.map_current = (latest_sbp + 2 * dbp) / 3.0

    # Sustained multi-system abnormality: walk the aligned timeline.
    feats.point_count = len(series.get("heart_rate", []))
    feats.minutes_multi_abnormal = _multi_abnormal_minutes(series, now)
    return feats


def _multi_abnormal_minutes(series: dict, now: datetime) -> float:
    """Approximate how many of the last 120 minutes had >=2 mildly
    abnormal systems. Uses each vital's nearest reading at each step."""
    keys = [k for k in VITAL_KEYS if series.get(k)]
    if len(keys) < 2:
        return 0.0
    from bisect import bisect_right

    times = {k: [p[0] for p in series[k]] for k in keys}
    abnormal_minutes = 0.0
    step = 5.0  # minutes
    t = now - timedelta(minutes=120)
    while t <= now:
        count = 0
        for k in keys:
            i = bisect_right(times[k], t) - 1
            if i >= 0 and _mildly_abnormal(k, series[k][i][1]):
                count += 1
        if count >= 2:
            abnormal_minutes += step
        t += timedelta(minutes=step)
    return abnormal_minutes


def features_to_dict(feats: FeatureSet) -> dict:
    """JSON-serialisable snapshot stored alongside each risk prediction."""
    out: dict = {"map_current": feats.map_current,
                 "minutes_multi_abnormal": feats.minutes_multi_abnormal}
    for k, vf in feats.vitals.items():
        out[k] = {
            "current": vf.current,
            "delta_30m": vf.delta_30m,
            "slope_per_hour": vf.slope_per_hour,
            "rolling_mean": vf.rolling_mean,
        }
    return out
