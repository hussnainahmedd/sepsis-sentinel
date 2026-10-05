# SEPSIS SENTINEL — Security Document

> Scope: the demo prototype as it exists TODAY. Implementation of any action
> below is OUT OF SCOPE here and requires the user's approval first.

## 0. Security status: CRITICAL open item

- [ ] **CRITICAL — Rotate the Supabase DB password.** On 2026-10-03 a real
  Supabase database password was exposed in a screenshot shared by the user.
  Rotation was advised; **status is UNCONFIRMED**. Until rotated, anyone who
  saw the screenshot can read/write the production database.
  - **Where:** Supabase dashboard → Project → **Settings → Database → Reset
    database password** → copy the new password.
  - **Then:** Render dashboard → service `sepsis-sentinel-backend` →
    **Environment** → update `DATABASE_URL` (Supabase transaction-pooler URI,
    port **6543**) with the new password → save; Render redeploys.
  - **Then:** verify `/api/v1/health` returns `"db": "ONLINE"` and the demo
    runs.
  - **Standing rule: never share environment-variable or config screenshots
    again.** Debug via redacted descriptions, not images.

## 1. Threat model (plain terms)

This is a **public demo with no user auth and 100% fictional data**. What is
*not* at risk: no real patient data, no credentials of users, no payments.
What *is* at risk:

| Asset | Threat |
|---|---|
| Supabase DB password (exposed 2026-10-03) | Full DB read/write/delete until rotated |
| Render backend (public, unauthenticated) | Abuse of state-changing endpoints: anyone can trigger `/simulation/reset` and `/simulation/deteriorate/{id}`, spam `/alerts/{id}/acknowledge`, flood the WebSocket |
| Render free tier | Resource abuse (endless requests = compute quota burn) |
| Vercel frontend (public) | Defacement is not possible (static build), but the public API it calls is |
| Demo credibility | Someone resetting the simulation mid-demo in front of judges |

## 2. Guide checklist, applied item-by-item

Status: **OK** = satisfied today · **GAP** = missing, needs decision/action ·
**N/A** = not applicable to this project.

### Gates (lint → typecheck → unit → integration → E2E)

| Gate | Status | Evidence (one line) |
|---|---|---|
| Lint | GAP | No lint gate configured in backend/frontend pipelines |
| Typecheck | OK | Frontend: `npm run build` (tsc) clean; backend relies on Pydantic runtime validation |
| Unit | OK | 25/25 backend tests pass (`risk calibration, alerts, simulator determinism, restart resilience`) |
| Integration | GAP | No automated API/DB integration suite against the deployed stack |
| E2E | GAP | Full page-by-page button test of the live Vercel site was started twice, never completed (paused on user's word) |

### Pre-deploy checklist

| Item | Status | Evidence |
|---|---|---|
| No secrets in git | OK | `.env.example` files carry placeholders only; real `DATABASE_URL` lives in Render env vars |
| Authentication verified | N/A | No auth by design (public demo prototype) — noted as the #1 abuse vector above |
| Authorization verified | GAP | All API endpoints unauthenticated; no per-user or per-role restrictions exist |
| Database security configured | GAP | DB password exposure unresolved; Supabase RLS posture unconfirmed for this project |
| Input validation | OK | Pydantic schemas (`backend/app/schemas/contracts.py`) on all API inputs; 404 for unknown patients/alerts |
| API validation | OK | FastAPI OpenAPI docs at `/docs`; typed contracts shared via `contracts.py` |

### Pipeline & secrets

| Item | Status | Evidence |
|---|---|---|
| LOCAL → PREVIEW → QA → PRODUCTION | GAP | Only local + production; no preview/QA environment between pushes and live |
| Secrets only in `.env` + platform env vars | OK | Verified: no secret strings in `backend/`, `frontend/`, or `render.yaml` |
| Repo carries only `.env.example` | OK | `backend/.env.example`, `frontend/.env.example` — placeholders only |
| Supabase row-level/access policies | GAP | RLS policy state unconfirmed; backend connects with a single privileged URI |
| DB logic in services, not UI | OK | All persistence in `backend/app/services/` and `database/db.py`; frontend only calls the API |
| Auth verified server-side | N/A | No auth; nothing to verify server-side |
| Users only access their own resources | N/A | No users, no per-user resources |
| File upload validation | N/A | No file uploads anywhere in the product |
| Production QA on live URL | GAP | Live QA halted mid-run; signup/login/wrong-credentials rows not applicable (no auth), but direct-URL access, invalid inputs, and logged-out access (public) remain untested |

### Monitoring

| Item | Status | Evidence |
|---|---|---|
| Error tracking | GAP | No Sentry-style error tracking; backend logs only via Render |
| Backups | GAP | No explicit Supabase backup/PITR verification for the demo database |
| Uptime | GAP | No uptime monitor on backend/frontend/DB; judges only notice when it fails |

### Gaps the guide does NOT cover (honest list)

- Dependency/CVE scanning (no Dependabot/Renovate on this repo)
- Auth audit logging (no auth, hence no login/audit events)
- Mobile-specific guidance (not applicable — web only)

### AI rules ("Never expose API keys · Validate user input · Verify authorization server-side")

- Never expose API keys — **OK** (env vars + `.env.example` placeholders), except the one-off password screenshot incident in §0
- Validate user input — **OK** (Pydantic everywhere)
- Verify authorization server-side — **GAP** (no authorization exists to verify)

## 3. Prioritized actions

Each action states **what** and **where**. Implementing any of them requires
the user's approval first — flagged here, not executed.

### Critical

1. **Rotate the Supabase DB password** — Supabase dashboard → Settings →
   Database → Reset database password; then Render → `sepsis-sentinel-backend` →
   Environment → update `DATABASE_URL` (pooler, port 6543) → redeploy; verify
   `/api/v1/health` = ONLINE. (Open since 2026-10-03; standing rule: never
   share env screenshots again.)
2. **Demo-sabotage hardening before the conference** — ✅ IMPLEMENTED 2026-10-05:
   destructive endpoints (`/simulation/reset`, `/simulation/demo/start`,
   `/simulation/deteriorate/{id}`, `/alerts/{id}/acknowledge`,
   `/alerts/{id}/escalate`) now require `DEMO_TOKEN` (X-Demo-Token header or
   Bearer) via the `require_demo_token` FastAPI dependency
   (`backend/app/core/security.py`); constant-time comparison; fail-open only
   when the var is unset (local dev). Render `render.yaml` generates the token
   on deploy (`generateValue: true`) — copy it from the Render dashboard for
   the demo remote. Covered by `backend/tests/test_security.py` (6 tests).

### High

3. **Run the AI pentest loop (Strix) and fix what it finds** — see §4.
4. **Add rate limiting** — ✅ IMPLEMENTED 2026-10-05: `slowapi` per-IP limits
   wired in `backend/app/main.py` (default 120/min; 20/min on destructive
   simulation endpoints, 60/min on alert mutations), 429s handled.
5. **Confirm Supabase RLS posture** — check which tables have row-level
   policies; the app needs only one service role, but confirm nothing is
   publicly exposed. Where: Supabase dashboard → Database → Policies.
6. **Dependency/CVE scanning** — enable Dependabot (or equivalent) on the
   repo so the Python/Node supply chain is scanned on every PR. Where: GitHub
   repo Settings → Code security.

### Medium

7. **Complete the paused live QA** — finish the page-by-page button test of
   the Vercel site (direct URLs, invalid inputs, stream-drop fallback,
   logged-out/public access). Resume only on the user's word.
8. **Error tracking + uptime monitoring** — wire a free error tracker
   (e.g. Sentry) into the backend and a simple uptime check (e.g. cron ping
   of `/api/v1/health`) before the conference date.
9. **Verify Supabase backups** — confirm PITR/backup is enabled for the demo
   database. Where: Supabase dashboard → Database → Backups.
10. **Add a preview step** — even a Render preview deploy or a staging env
    var set so live is not the first place new code runs.

## 4. Verification loop: Strix AI pentest (pending)

Per the user's security guide (from the @shashwat___agarwal reel), the
verification loop for this app is the free open-source **Strix**
(Strix-AI/Strix on GitHub) AI pentesting tool:

1. **Deploy Strix's autonomous "hacker" agents** (recon, injection, XSS,
   SSTI, auth) against the deployed app: frontend
   `https://sepsis-sentinel-brown.vercel.app`, API
   `https://sepsis-sentinel-backend.onrender.com`, Supabase database.
2. **Collect the report** — real, exploitable loopholes with proof and the
   fix for each (typical findings for this stack: no rate limiting, weak/no
   auth on state-changing endpoints, hardcoded or leaked credentials, verbose
   error surfaces).
3. **Apply the fixes** (with user approval first), then re-run Strix to
   confirm closure.
4. **Wire Strix into CI** so every PR is scanned before it can reach
   production — the guide's standing verification loop.

Status: not yet run. Prerequisite: finish Critical #1 first (no point
pentesting while the DB password is publicly exposed).

## 5. Security-relevant project facts (for the record)

- CORS: backend allows the Vercel origin + localhost dev origins
  (`backend/app/core/config.py`); deployed Render `CORS_ORIGINS` locked to
  `https://sepsis-sentinel-brown.vercel.app`
- No sessions, cookies, JWTs, or login anywhere — `grep` over backend shows
  zero auth/token/password logic outside env-var config
- All data fictional: 24 seeded patients; deterministic reset wipes and
  regenerates everything — a compromised DB is recoverable by rotation +
  reset
