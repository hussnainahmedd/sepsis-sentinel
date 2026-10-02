# Deployment

Targets (all free tiers, no Docker):

- **Database** → Supabase PostgreSQL
- **Backend** → Render (Python web service)
- **Frontend** → Vercel (static Vite build)

## 1. Supabase (database)

1. Create a project (any name, e.g. `sepsis-sentinel`).
2. Project Settings → Database → **Connection string → URI**. Use the
   *transaction pooler* string (port 6543) for Render.
3. Keep it secret — it contains the database password. It goes into Render
   as an environment variable, never into this repo.

The schema is created automatically by SQLAlchemy on first boot
(`Base.metadata.create_all`). No SQL to run by hand.

## 2. Render (backend)

Blueprint: `render.yaml` at the repo root. Either:

- **Blueprint**: Render → New → Blueprint → connect this repo (root
  directory config is already inside `render.yaml`), or
- **Manual**: New → Web Service → root directory `backend`,
  build `pip install -r requirements.txt`,
  start `uvicorn app.main:app --host 0.0.0.0 --port $PORT`,
  health check `/api/v1/health`.

Environment variables:

| Name | Value |
|---|---|
| `DATABASE_URL` | Supabase URI from step 1 (set as a secret) |
| `CORS_ORIGINS` | Your Vercel frontend URL, e.g. `https://sepsis-sentinel.vercel.app` |

Free-tier note: Render sleeps idle services. The first request after sleep
takes ~30–60 s, and the app then re-seeds and backfills (~20 s) before the
hospital is alive. For the conference, prefer **event local mode** (below).

## 3. Vercel (frontend)

1. Import the repo, set **root directory** to `frontend`
   (`frontend/vercel.json` already declares the build and SPA rewrites).
2. Environment variable: `VITE_API_URL` = your Render backend URL
   (e.g. `https://sepsis-sentinel-backend.onrender.com`). The WebSocket
   URL is derived from it automatically.
3. After the frontend URL exists, set it as `CORS_ORIGINS` on Render
   (step 2) and redeploy the backend.

## Event local mode (recommended for the conference)

No accounts, no Wi-Fi dependency:

```bash
cd backend  && .venv/bin/uvicorn app.main:app --port 8000
cd frontend && npm run dev
```

SQLite is the default database, so the whole system — simulator, risk
engine, alerts, WebSocket — runs on one laptop. Reset Demo gives the
presenter an identical run every time.

## Environment variables summary

| Where | Name | Purpose |
|---|---|---|
| backend | `DATABASE_URL` | Postgres (Supabase) or SQLite default |
| backend | `CORS_ORIGINS` | Comma-separated frontend origins |
| frontend | `VITE_API_URL` | Backend base URL (empty = dev proxy) |
