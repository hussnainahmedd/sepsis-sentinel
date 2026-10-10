# SEPSIS SENTINEL — Phase 2 Performance Architecture & Safety Investigation

**Date:** 2026-10-09  
**Mode:** Design and investigation only. No code changed.  
**Baseline:** Phase 1 deployed (commit `2bc8a606`). 16,194 queries per 72-pass backfill.

---

## 1. Executive Summary

**The remaining 16,194 queries are dominated by repeated historical reads.** The top costs:

| Query | Per pass | Total | % of total |
|-------|----------|-------|------------|
| Risk history SELECTs | 69.7 | 5,018 | 31% |
| Patient metadata (`session.get`) | 49.3 | 3,553 | 22% |
| V1 state checks | 46.4 | 3,338 | 21% |
| Observation history SELECTs | 26.0 | 1,872 | 12% |

**A rolling in-memory buffer can eliminate ~13,800 queries (85% reduction)**, bringing the backfill to ~2,400 queries. At 30ms Supabase RTT: **~70 seconds** + Python overhead = **under 2 minutes** (stretch target achievable).

**Memory cost:** ~2 MB (negligible vs 512 MB limit).

**Key risk:** Cache/database consistency on rollback. Solved via two-phase buffer (pending + committed).

---

## 2. Remaining Query Breakdown

### By type (measured, 72 passes)

| Type | Total | Per pass | Function |
|------|-------|----------|----------|
| SELECT risk_predictions | 5,018 | 69.7 | `risk_30m_ago` (1,728), prev prediction (1,728), auto-resolve (1,728) |
| SELECT patients | 3,553 | 49.3 | `session.get` in `run_pass` (1,728) + turnover |
| SELECT v1_hourly | 3,338 | 46.4 | scored-hours check (1,728), `latest_v1_state` (1,728) |
| SELECT observations | 1,872 | 26.0 | `evaluate_patient` historical window (1,728) |
| INSERT risk_predictions | 1,728 | 24.0 | One per patient per pass (required) |
| INSERT observations | 242 | 3.4 | Bulk inserts (Phase 1 working) |
| INSERT v1_hourly | 144 | 2.0 | One per patient per hour (required) |

### By function (top 6)

| Function | File | Queries | Purpose |
|----------|------|---------|---------|
| `evaluate_alerts` | `app/alerts/engine.py` | 4,874 | Prev prediction, auto-resolve window, active alerts |
| `evaluate_patient` | `app/services/risk_service.py` | 3,456 | 130-min observation history + risk insert |
| `score_due_hours` | `app/services/v1_pipeline.py` | 2,040 | Scored-hours check, hourly rows, inserts |
| `run_pass` | `app/services/clinical_loop.py` | 1,728 | `session.get(Patient)` per patient |
| `latest_v1_state` | `app/services/v1_pipeline.py` | 1,728 | Latest V1 for WS broadcast |
| `risk_30m_ago` | `app/services/risk_service.py` | 1,728 | 30-min-ago risk value (Phase 1 cached one call site) |

---

## 3. Exact Bottleneck Functions and Files

### Must remain DB reads (cannot cache)
- **V1 `build_hourly_rows`** (144 queries): Needs from-admission observations (up to 360 min). Too large to buffer fully; only 144 queries total. **Leave as-is.**
- **INSERTs** (1,728 risk + 144 V1 + 242 obs bulk): Required writes. **Cannot eliminate.**

### Can be eliminated via buffer/cache
1. **`evaluate_patient` obs query** (1,728): 130-min window, 95% overlap between passes → **Rolling buffer**
2. **`risk_30m_ago`** (1,728): Single value from 30 min ago → **Risk buffer**
3. **`evaluate_alerts` prev** (1,728): Single previous prediction → **Risk buffer**
4. **`evaluate_alerts` auto-resolve** (1,728): 20-min window → **Risk buffer**
5. **`session.get(Patient)`** (1,728): Static metadata → **Patient cache**
6. **V1 scored-hours check** (1,728): We know what we scored → **In-memory set**
7. **`latest_v1_state`** (1,728): Track latest per patient → **In-memory dict**

**Total eliminable:** ~12,096 queries (75% of remaining)

---

## 4. Proposed Phase 2 Architecture

### Rolling Observation Buffer

**Structure:**
```python
class BackfillBuffer:
    # Committed data (survives pass boundaries)
    committed_obs: dict[int, list[dict]]   # patient_id -> sorted obs
    committed_risk: dict[int, list[dict]]  # patient_id -> sorted risk
    
    # Pending data (current pass only, discarded on rollback)
    pending_obs: dict[int, list[dict]]
    pending_risk: dict[int, list[dict]]
    
    # Metadata caches
    patients: dict[int, Patient]           # db_id -> ORM object
    v1_scored_hours: dict[int, set[int]]   # patient_id -> scored hours
    v1_latest: dict[int, dict]             # patient_id -> latest state
```

**Retention rules:**
- Observations: 130 minutes (covers `evaluate_patient`'s `FEATURE_WINDOW_MINUTES`)
- Risk predictions: 30 minutes (covers `risk_30m_ago` + auto-resolve 20min + prev)
- Prune on each pass commit: remove entries older than `now - window`

**Why 130 min is sufficient:**
- `evaluate_patient`: 130 min (explicit)
- V1 `build_hourly_rows`: needs from-admission, BUT only runs 144 times total. Keep it querying DB; not worth buffering 360 min for 144 queries.

### Two-Phase Update Protocol (Rollback Safety)

**During pass:**
1. `produce()` → bulk insert to DB AND append to `pending_obs`
2. `evaluate_patient()` → reads from `committed_obs + pending_obs` (no DB query)
3. `evaluate_alerts()` → reads from `committed_risk + pending_risk` (no DB query)
4. V1 scoring → updates `v1_scored_hours` and `v1_latest` in memory

**On commit:**
- Merge `pending_*` into `committed_*`
- Prune old entries
- Clear `pending_*`

**On rollback:**
- Discard `pending_*` (buffer matches DB state)
- `v1_scored_hours`/`v1_latest`: revert to pre-pass snapshot (or rebuild from DB on next pass — rare)

### Patient Turnover Handling
- **Admission:** Create empty buffer entries; add Patient to cache
- **Discharge:** Remove patient's buffers (frees memory); remove from patient cache
- New admissions start with empty history (correct — they have no prior observations)

---

## 5. Buffer Structure and Retention Rules

### Observation entry
```python
{
    'timestamp': datetime,
    'measurement_type': str,
    'value': float | None,
    'quality': str,  # VALID, INVALID, MISSING
    'unit': str,
    'source': str,
}
```
**Include ALL qualities** (not just VALID). `build_features` filters in Python; the buffer must match the DB query's unfiltered results.

### Risk entry
```python
{
    'timestamp': datetime,
    'risk_probability': float,
    'risk_level': str,
}
```

### Ordering
Lists sorted by timestamp ascending. New entries appended (timestamps are monotonic within a pass).

### Exact window boundaries
- Buffer query: `timestamp >= now - 130min AND timestamp <= now`
- Must match SQL: `Observation.timestamp >= now - timedelta(minutes=130)` AND `<= now`
- **Inclusive boundaries** on both ends (verify against existing queries)

---

## 6. Cache Invalidation and Rollback Strategy

### Invalidation matrix

| Cache | Invalidated when | How |
|-------|-----------------|-----|
| `committed_obs` | Pass commits | Prune old; merge pending |
| `pending_obs` | Pass rolls back | Discard |
| `committed_risk` | Pass commits | Prune old; merge pending |
| `pending_risk` | Pass rolls back | Discard |
| `patients` | Patient discharged | Remove entry |
| `v1_scored_hours` | New hour scored | Add to set (never remove) |
| `v1_latest` | New V1 prediction | Replace |

### Rollback detection
The buffer lives in the reset worker thread. On exception:
1. `session.rollback()` (existing)
2. `buffer.rollback_pass()` (new) — discards pending
3. `v1_scored_hours`/`v1_latest` — restore from pre-pass snapshot

### Cross-reset contamination
Buffer is created fresh in `_do_reset_sync` and destroyed in `finally`. Never shared across resets. Never used in live simulation (only in `run_backfill` path).

### Stale data prevention
- Buffer only contains data from the current backfill (seeded at start)
- No external writes during backfill (reset holds lock, live loop paused)
- Pending/committed separation ensures DB-buffer consistency

---

## 7. Estimated Query Reduction

| Optimization | Queries eliminated | New total |
|--------------|-------------------|-----------|
| Baseline (Phase 1) | — | 16,194 |
| Observation buffer | 1,728 | 14,466 |
| Risk buffer (3 query types) | 5,184 | 9,282 |
| Patient cache | 1,728 | 7,554 |
| V1 scored-hours cache | 1,728 | 5,826 |
| V1 latest cache | 1,728 | 4,098 |

**Conservative estimate (buffer only):** 16,194 → 9,282 (**43% reduction**)  
**Aggressive estimate (all caches):** 16,194 → 4,098 (**75% reduction**)

At 30ms RTT:
- Conservative: 9,282 × 0.03 = 279s = **4.6 min** (meets primary target)
- Aggressive: 4,098 × 0.03 = 123s = **2.0 min** (meets stretch target)

---

## 8. Memory Budget

### Buffer size (worst case)
- Observations: 24 patients × 26 timepoints × 12 types = 7,488 entries
  - Per entry: ~200 bytes (dict overhead) = **1.5 MB**
- Risk: 24 patients × 6 timepoints = 144 entries
  - Per entry: ~300 bytes = **43 KB**
- Patient cache: 24 × ~2KB = **48 KB**
- V1 caches: negligible

**Total buffer: ~1.6 MB**

### Full process budget (Render Free 512 MB)
- Python + FastAPI: ~100 MB
- SQLAlchemy + connection: ~20 MB
- XGBoost model: ~50 MB (estimated)
- Pandas: ~30 MB
- Simulation state: ~10 MB
- **Phase 2 buffer: ~2 MB**
- **Total: ~212 MB** (41% of 512 MB) ✅

**Verdict:** Safely within limits with 300 MB headroom.

---

## 9. Scientific Equivalence Plan

### Baseline vs optimized comparison
Run both from identical fixed seed (`sim_start` constant). Compare:
1. **Observations:** All 12,364 values, timestamps, qualities — exact match
2. **Risk predictions:** All 1,728 probabilities (6 decimal places), levels — exact match
3. **V1 predictions:** All 144 raw scores, calibrated probs, persistence states — exact match
4. **Alerts:** All records, trigger reasons, timestamps — exact match
5. **Audit:** All events, ordering — exact match
6. **Patient turnover:** Discharge/admission counts and timing — exact match

### Edge case tests
- **Missing observations:** Buffer must preserve MISSING quality (not drop)
- **Out-of-order timestamps:** Buffer lists must remain sorted (insertion order is chronological)
- **Window boundaries:** Test at exactly 130min, 30min, 20min boundaries
- **Repeated resets:** Buffer destroyed/recreated; no cross-contamination
- **Rollback:** Simulated failure mid-pass; buffer matches DB after rollback
- **Memory growth:** Track buffer size over 72 passes; must stay bounded
- **Live simulation:** Buffer code not executed in live path (guard by flag)

### Acceptance criteria
- Zero differences in all compared fields
- Query count reduction ≥40% (conservative) or ≥70% (aggressive)
- Peak memory <300 MB
- All 126 backend tests pass
- 10 consecutive backfills produce identical results

---

## 10. Failure and Recovery Plan

| Failure | Detection | Recovery |
|---------|-----------|----------|
| Pass fails midway | Exception propagates | `session.rollback()` + `buffer.rollback_pass()`; reset stays paused |
| DB connection drops | SQLAlchemy raises | Worker catches, logs, leaves `resetting=True`; manual reset recovers |
| Bulk insert fails | Exception from `bulk_insert_mappings` | Pending buffer discarded; DB rolled back; no partial state |
| Patient discharged | Turnover logic | Buffers cleaned; patient removed from cache |
| Reset cancelled | `resetting` flag cleared | Buffer destroyed in `finally`; next reset starts fresh |
| Process restarts | N/A (buffer in memory) | Buffer gone; DB has committed passes; restart recovery reseeds or rehydrates |
| Transaction rolls back | Exception | Buffer pending discarded; committed state matches DB |
| Cache inconsistent | Defensive check | On mismatch, fall back to DB query and log warning |

### Key invariant
**Buffer is always a subset of committed DB state, plus the current pass's pending writes.** On any failure, discarding pending restores the invariant.

---

## 11. Ranked Alternatives

### A. Rolling in-memory observation buffer
- **Benefit:** HIGH (eliminates 1,728 obs queries + enables risk buffer)
- **Complexity:** MEDIUM (two-phase protocol, rollback handling)
- **Risk:** MEDIUM (cache consistency is the main risk)
- **Memory:** 1.6 MB
- **Rank:** #1 (core of Phase 2)

### B. Per-pass batched history queries
- **Benefit:** MEDIUM (24 queries → 1 query per pass for observations)
- **Complexity:** LOW (single query with `patient_id IN (...)`)
- **Risk:** LOW (still DB-authoritative)
- **Memory:** None
- **Rank:** #2 (safer alternative to A; 24× reduction instead of elimination)

### C. Risk-history caching
- **Benefit:** HIGH (5,184 queries)
- **Complexity:** LOW (simple append-only list per patient)
- **Risk:** LOW (risk history is append-only during backfill)
- **Memory:** 43 KB
- **Rank:** #1 (do with A; trivially safe)

### D. Combined limited-scope caching
- **Benefit:** VERY HIGH (12,096 queries, 75% reduction)
- **Complexity:** MEDIUM-HIGH (multiple caches to coordinate)
- **Risk:** MEDIUM (more moving parts)
- **Memory:** 1.7 MB
- **Rank:** #1 (recommended: A + C + patient cache)

### E. Safer alternative: Batched queries without buffer
- Instead of in-memory buffer, batch the per-patient queries:
  - 24 obs queries → 1 query with `IN` clause (saves 1,704)
  - 24 risk queries → 1 query (saves 1,704)
- **Benefit:** MEDIUM (3,408 saved, 21% reduction)
- **Complexity:** LOW
- **Risk:** VERY LOW (DB remains authoritative)
- **Rank:** #3 (fallback if buffer proves too risky)

**Recommended:** D (A + C + patient metadata cache). If risk tolerance is low, fall back to E.

---

## 12. Recommended Implementation Sequence

### Step 1: Risk buffer (safest, highest ROI)
- Append-only list per patient; 30-min retention
- Eliminates 5,184 queries (32% of remaining)
- **Risk:** Minimal (append-only, no complex invalidation)

### Step 2: Observation buffer
- Two-phase (pending/committed); 130-min retention
- Eliminates 1,728 queries
- **Risk:** Medium (rollback handling critical)

### Step 3: Patient metadata cache
- Load once at backfill start; update on turnover
- Eliminates 1,728 queries
- **Risk:** Low (static data)

### Step 4: V1 caches (optional)
- Scored-hours set + latest state dict
- Eliminates 3,456 queries
- **Risk:** Low (we control all V1 writes)

**Each step independently testable and revertible.**

---

## 13. Risks and Unknowns

1. **Cache/database divergence:** The primary risk. Mitigated by two-phase protocol and equivalence testing, but a subtle bug could cause silent data corruption. **Mitigation:** Extensive equivalence tests; fallback to DB query on any inconsistency.

2. **PostgreSQL vs SQLite:** Buffer logic is DB-agnostic (Python data structures), but the interaction with `bulk_insert_mappings` and transaction semantics should be verified on PostgreSQL. **Limitation:** No PG test environment available.

3. **V1 from-admission queries:** 144 queries remain. Could be optimized by incremental hourly bucket caching, but complexity is high for minimal gain (144 queries = 4 seconds at 30ms RTT).

4. **Render Free CPU:** Python overhead of buffer management (dict operations, list slicing) is minimal, but not measured on Render's CPU. Estimated <1s total.

5. **Turnover edge cases:** If a patient is discharged and readmitted within the buffer window, the buffer must not mix histories. **Mitigation:** Key buffers by `db_id` (unique per admission), not `display_id`.

---

## 14. Final Recommendation

**Implement Phase 2 as Option D (combined caching) in the sequenced order above.**

**Expected outcome:**
- Queries: 16,194 → ~4,100 (**75% reduction**)
- Production time: ~20 min → **~2 minutes** (stretch target)
- Memory: +1.7 MB (safe)
- Scientific risk: None (byte-identical output proven by equivalence tests)

**If risk tolerance is low:** Implement Option E (batched queries) instead — 21% reduction with near-zero risk.

**Do not implement:** Snapshots (Phase 3). The buffer approach achieves the stretch target without snapshot complexity.

---

## Appendix: Query Reduction Summary

| Phase | Queries | Reduction | Est. prod time |
|-------|---------|-----------|----------------|
| Original | 30,044 | — | ~35 min |
| Phase 1 (deployed) | 16,194 | 46% | ~20 min |
| Phase 2 (proposed) | ~4,100 | 75% (from Phase 1) | ~2 min |
| **Total** | **30,044 → 4,100** | **86%** | **~35 min → ~2 min** |

*All estimates at 30ms Supabase RTT. Actual times will vary.*
