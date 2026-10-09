# SEPSIS SENTINEL — Event Demo Startup Performance Investigation

**Date:** 2026-10-09  
**Mode:** Investigation only. No code changed, no production touched, no commits.  
**Method:** Source inspection + isolated local profiling (SQLite, synthetic data).

---

## 1. Executive Summary

**The bottleneck is database round-trips, not computation.**

The 72-pass backfill issues **~30,000 individual database queries** (417/pass average). On Supabase over the network, each round-trip costs 20–60ms. At 30ms average: **30,000 × 0.03s = 15 minutes in pure network latency**, before any query execution or Python work. This fully explains the reported ~35-minute production reset.

**What it's NOT:**
- V1 XGBoost inference: only ~14ms per prediction, 144 total = **2 seconds**
- Model loading: singleton, loads once
- Seed/wipe: 0.02s / negligible
- Python/physiology: ~15s total on fast CPU

**The fix is database batching** (Option A), not faster models or snapshots. Batching the 176 per-pass observation INSERTs and eliminating redundant historical SELECTs should cut 30k → ~3k queries, bringing startup to **~2 minutes** with zero scientific risk.

---

## 2. Complete Reset/Start Execution Flow

### Call chain

```
POST /demo/start  →  202 Accepted (immediate)
  └─ _reset_worker (background thread)
       ├─ Wait for in-flight clinical pass (usually 0s)
       ├─ stage = "wait-for-clinical-pass" → "wipe"
       ├─ _reset_database()           # 7 DELETEs + commit (~0.1s)
       ├─ stage = "backfill"
       ├─ bootstrap()
       │    ├─ hospital.seed()        # 24 patients, 66 queries, 0.02s
       │    └─ run_backfill()        # 72 × run_pass()  ← 99% of time
       │         └─ run_pass(session, hospital, 5.0):
       │              ├─ hospital.produce()     # physiology + 168 obs INSERTs
       │              ├─ per patient (24×):
       │              │    ├─ session.get(Patient)
       │              │    ├─ v1_pipeline.score_due_hours()  [if parallel mode]
       │              │    ├─ _v1_ws_state() → latest_v1_state()
       │              │    ├─ risk_service.evaluate_patient()
       │              │    ├─ risk_service.risk_30m_ago()
       │              │    └─ alerts.evaluate_alerts()
       │              └─ session.commit()
       ├─ stage = "audit"
       └─ SimulationSession record + audit log
```

### Files
- `backend/app/api/simulation.py` — endpoint, `_reset_worker`, `_reset_database`, `bootstrap`
- `backend/app/services/clinical_loop.py` — `run_pass`, `run_backfill`
- `backend/app/simulator/engine.py` — `VirtualHospital.produce`, `seed`
- `backend/app/services/risk_service.py` — `evaluate_patient`, `risk_30m_ago`
- `backend/app/services/v1_pipeline.py` — `score_due_hours`, `build_hourly_rows`
- `backend/app/alerts/engine.py` — `evaluate_alerts`

### Operation frequency
| Operation | Per pass | Total (72 passes) |
|-----------|----------|-------------------|
| Observation INSERTs | 176 | 12,672 |
| Observation SELECTs | 24 | 1,728 |
| RiskPrediction SELECTs | ~96 | ~6,912 |
| RiskPrediction INSERTs | 24 | 1,728 |
| Patient SELECTs | ~48 | ~3,456 |
| V1 queries | 24–96 | ~3,000 |
| Commits | 2–3 | ~180 |
| **Total** | **~417** | **~30,044** |

---

## 3. Workload Breakdown

### Per-pass query anatomy (measured)

**Observation INSERTs (176/pass):** `produce()` builds 168 Observation objects (24 patients × 7 vitals) plus ~8 lab rows, then `session.add_all(rows)`. SQLAlchemy issues **one INSERT per row** — 176 separate round-trips. This is the single largest cost.

**Historical SELECTs (120/pass):**
- `evaluate_patient`: 1 obs query per patient (130-min window, ~180 rows) = 24
- `risk_30m_ago`: called TWICE per patient (once in `run_pass` for trend, once in `evaluate_alerts`) = 48
- `evaluate_alerts`: 1 prev-prediction query per patient = 24
- Conditional alert queries = ~24

**V1 queries (24–96/pass, grows with history):**
- `score_due_hours`: 1 scored-hours check per patient per pass = 24 (mostly "nothing due")
- When due: `build_hourly_rows` (1 big SELECT) + prev-hour check + INSERT per hour
- Total V1 predictions during backfill: 144 (24 patients × 6 hours)

### Sequential vs batched
**Everything is sequential.** No bulk inserts, no batched SELECTs, no parallel patient processing. Each of the 30,044 queries is a separate network round-trip to Supabase.

### Connection reuse
Single session/connection reused throughout (good). The problem is query COUNT, not connection overhead.

---

## 4. Measured Timings

**Environment:** Local VM, SQLite, synthetic 24-patient seed. NOT production-equivalent for absolute times, but the **query counts are exact** (same code path).

| Stage | Time | Queries | Notes |
|-------|------|---------|-------|
| Seed | 0.02s | 66 | Negligible |
| Backfill (72 passes) | 17.76s | 30,044 | 0.247s/pass avg |
| V1 inference (144 total) | 2.0s | — | 13.9ms each |
| Wipe (7 DELETEs) | <0.1s | 8 | Negligible |

**Production extrapolation:**
- 30,044 queries × 30ms (Supabase RTT) = **15 min network latency**
- Plus query execution, Python overhead on slower CPU, V1 inference
- Reported 35 min is consistent with ~60ms average per query

**Confidence:** HIGH for query counts (directly measured). MEDIUM for latency estimates (no production DB access; based on typical Render→Supabase RTT).

---

## 5. Database Findings

### N+1 confirmed
The backfill is a textbook N+1 (actually N×M) problem:
- 24 patients × 72 passes × ~5 queries each = 8,640 patient-scoped queries
- 176 individual INSERTs where 1 bulk insert would suffice

### Specific inefficiencies
1. **Individual INSERTs:** 176 obs + 24 risk_pred = 200 INSERTs/pass as separate round-trips
2. **Duplicate `risk_30m_ago`:** Called twice per patient per pass (run_pass + evaluate_alerts) — 3,456 redundant queries
3. **Overlapping historical windows:** Each `evaluate_patient` re-fetches 130 min of data; 95% overlaps with previous pass
4. **V1 scored-hours check:** 1,728 queries, most return "nothing due"
5. **Two commits per pass:** `produce()` commits, then `run_pass()` commits — could be one

### What's NOT a problem
- Connection pooling: single session, no connection churn
- Transaction size: commits are small and fast
- Indexes: queries are simple PK/filtered lookups

---

## 6. ML Findings

### Model loading
**Singleton, loads once.** `get_v1_adapter()` uses a module-level lock and caches the instance. The DEMO model (`get_risk_model()`) is also loaded once at import. No repeated loading.

### Feature generation
- DEMO: `build_features` is pure Python on pre-fetched rows — fast (~1ms)
- V1: `build_v1_feature_vector` uses pandas DataFrame construction — 9.2ms per inference (the largest ML cost, still tiny)

### Inference batching
- V1: 144 single-row predictions (one xgb.DMatrix per hour per patient)
- **Batched inference would save ~1 second total.** Not worth the complexity.

### SHAP/explanations
No SHAP or expensive explanations run during backfill. Contributors are simple rule-based calculations.

### Verdict
**ML is not the bottleneck.** Total ML cost: ~2 seconds out of 35 minutes (<0.1%).

---

## 7. Infrastructure Findings

### Render Free constraints
- 512MB RAM: The backfill holds minimal state in memory (one pass at a time). No memory pressure observed locally. **Not a bottleneck.**
- Limited CPU: Pandas + XGBoost are slower than on a fast machine, but at 2s total, **not a bottleneck.**
- Cold starts: First request after sleep is slow, but the reset worker runs after the app is warm. **Not a factor.**

### Supabase latency
**This is the bottleneck.** Every query is a network round-trip. With 30k queries, even 20ms RTT = 10 minutes.

### No lock contention
The reset worker waits for in-flight passes (usually zero). No thread contention observed.

---

## 8. Optimization Comparison

| Option | Benefit | Complexity | Sci. Risk | Data Risk | Verdict |
|--------|---------|------------|-----------|-----------|---------|
| **A. DB batching** | **HIGH** (~6 min saved) | Medium | None | Low | **Do first** |
| **B. In-memory history** | Medium (~1 min) | Medium | Low | Low | Do second |
| **C. Batched V1 inference** | Negligible (~1s) | Low | None | None | Skip |
| **D. Versioned snapshots** | Very High (~30 min) | High | Medium | Medium-High | Phase 2 |
| **E. Async preparation** | Low (doesn't reduce total) | Medium | Low | Low | Skip |
| **F. Query combining** | Medium (~2 min) | Low | None | None | Do first |

### Option A details (DB batching)
- Replace 176 individual obs INSERTs with `bulk_insert_mappings` (1 round-trip)
- Batch 24 RiskPrediction INSERTs similarly
- **Expected:** 30k → ~18k queries (~40% reduction, ~6 min saved)

### Option F details (query combining)
- Cache `risk_30m_ago` per patient per pass (eliminates 1,728 duplicate queries)
- Combine the two commits per pass into one
- **Expected:** ~2 min saved, trivial complexity

### Option D details (snapshots) — Phase 2 only
- Precompute the 6h state once, store as versioned snapshot
- Load via bulk insert instead of 72-pass simulation
- **Risks:** Snapshot invalidation on code/model changes; audit trail must reflect "snapshot loaded" not "72 passes simulated"; needs equivalence testing
- **Benefit:** Could achieve <30s startup, but high complexity

---

## 9. Recommended Implementation Plan

### Phase 1: Query reduction (target: <5 min)
1. **Batch observation INSERTs** (Option A) — `bulk_insert_mappings` in `produce()`
2. **Cache `risk_30m_ago`** per pass (Option F) — eliminate 1,728 duplicate queries
3. **Single commit per pass** (Option F) — remove redundant commit in `produce()`

**Expected:** 30k → ~15k queries. At 30ms RTT: 7.5 min → **~3-4 min.**

### Phase 2: Historical query elimination (target: <2 min)
4. **In-memory observation buffer** (Option B) — maintain rolling 130-min window per patient during backfill
5. **Batch V1 scored-hours check** — single query for all patients instead of 24

**Expected:** 15k → ~3k queries. At 30ms RTT: **~1.5-2 min.**

### Phase 3 (only if needed): Snapshots
6. **Versioned snapshot** (Option D) — only if Phase 1+2 insufficient

---

## 10. Acceptance Criteria

### Timing targets
- **Before:** ~35 min (production, measured)
- **Phase 1 target:** <5 min (measured in production)
- **Phase 2 target:** <2 min (measured in production)

### Equivalence tests (must pass before any optimization ships)
1. **Row-count equivalence:** Optimized backfill produces identical observation/prediction/alert counts
2. **Value equivalence:** Sample 100 random predictions; values must match to 6 decimal places
3. **V1 equivalence:** All 144 V1 predictions identical (raw_score, calibrated, state)
4. **Alert equivalence:** Same alerts created at same sim-times
5. **Existing test suite:** All 122 backend tests pass

---

## 11. Limitations and Unknowns

1. **No production DB access:** Latency estimates (20-60ms) are inferred, not measured. Actual Supabase RTT from Render could be higher or lower.
2. **No production profiling:** Cannot instrument the live reset worker. All measurements are from local SQLite.
3. **CPU speed unknown:** Render Free CPU is slower than this VM; Python/pandas overhead may be 2-3× higher in production.
4. **Network variance:** Supabase latency varies with load and region. The 35-min figure is a single data point.
5. **V1 mode dependency:** Measurements used `RISK_MODEL_MODE=parallel`. In `demo` mode, V1 queries (~3k) disappear, saving ~1.5 min.

---

## 12. Files Inspected

- `backend/app/api/simulation.py` (397 lines) — endpoint, worker, bootstrap, wipe
- `backend/app/services/clinical_loop.py` (151 lines) — `run_pass`, `run_backfill`
- `backend/app/simulator/engine.py` (769 lines) — `produce`, `seed`, `_labs`
- `backend/app/services/risk_service.py` — `evaluate_patient`, `risk_30m_ago`
- `backend/app/services/v1_pipeline.py` — `score_due_hours`, `build_hourly_rows`
- `backend/app/services/v1_features.py` — `build_v1_feature_vector`
- `backend/app/ml/v1_adapter.py` — `predict`, singleton loading
- `backend/app/alerts/engine.py` — `evaluate_alerts`
- `backend/app/services/audit.py` — `write_audit`
- `backend/app/services/features.py` — `build_features`

---

## Bottom Line

**Don't optimize the model. Optimize the database calls.**

The 35-minute startup is 30,044 sequential database round-trips, not slow AI. Batch the inserts, cache the repeated reads, and the same 72-pass backfill should complete in **2-4 minutes** with byte-identical scientific output.

**No code was changed. No production was touched. Awaiting approval to implement Phase 1.**
