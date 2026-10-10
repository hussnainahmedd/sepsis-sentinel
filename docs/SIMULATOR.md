# Virtual Hospital Simulator

Stands in for the bedside monitors / HIS / LIS feeds a production deployment
would receive over HL7/FHIR. All 24 patients are fictional.

## Patients

IDs `P-1047`…`P-1291`, beds `ICU-07`, `ER-04`, `Ward-21`… across ICU (8),
Emergency (6) and Medical Ward (10). The showcase patient is **P-1047 ·
ICU-07**, whose baseline (HR 88, RR 17, BP 118/76, SpO₂ 97 %, 37.2 °C) follows
the spec trajectory toward HR 112, RR 28, BP 98/61, SpO₂ 93 %, 39.1 °C.

## Physiology model

Each patient has a baseline and a scenario curve. Vitals approach their
scenario target with first-order (exponential) dynamics plus correlated
noise — no jumps, no independent random numbers. Diastolic pressure tracks
systolic; MAP is derived. Laboratories (WBC, lactate, creatinine, platelets)
arrive every ~2 clinical hours and move with the same deterioration
multiplier, so labs corroborate the vitals story.

## Scenarios

| Scenario | Patients | Behaviour |
|---|---|---|
| Stable | 14 | Mean-reverting around baseline |
| Moderate concern | 3 | Drifts to a moderately abnormal plateau |
| Gradual deterioration | 2 | S-curve over 6–8 clinical hours (P-1047 showcases this) |
| Rapid deterioration | 1 (+ on demand) | Full arc in ~90 clinical minutes |
| Recovery | 2 | Starts elevated, improves to baseline |
| Transient abnormality | 1 | Single-vital spike that resolves — must not alarm |
| Missing / noisy data | 1 | Dropouts and flagged sensor faults; UI shows data quality |

## Time

Simulated clinical time advances 2 min per real second (120×); Event Demo
Mode runs 4 min/s (240×) so the full deterioration arc plays in ~60–90 real
seconds. Every timestamp in the system (observations, predictions, alerts,
audit) is simulated clinical time.

Deterministic per-patient RNG seeds mean **Reset Demo replays the identical
day** — essential for repeatable judging.

## Data quality

Every observation carries `VALID / MISSING / INVALID / DELAYED`. The noisy
patient produces dropouts and implausible flagged spikes; invalid readings
are stored (they happened) but excluded from feature engineering and shown
as unavailable in the UI.
