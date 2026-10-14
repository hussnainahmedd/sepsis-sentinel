# SEPSIS SENTINEL — Windows Local Backend via Cloudflare Quick Tunnel

## Emergency Evaluation Setup (No Credit Card Required)

This guide sets up the SEPSIS SENTINEL backend on a Windows laptop, exposed via Cloudflare Quick Tunnel (free, no account needed), for use with the existing Vercel frontend.

**Time required:** ~20 minutes  
**Cost:** $0

---

## Prerequisites

- Windows 10/11 with PowerShell
- Python 3.12 (download from python.org)
- Git (download from git-scm.com)
- Cloudflared (download from developers.cloudflare.com/cloudflare-one/connections/connect-networks/downloads/)

---

## Step 1: Clone Repository (2 min)

```powershell
# Open PowerShell as Administrator (for first-time setup)

# Clone the repository
cd $HOME\Documents
git clone https://github.com/hussnainahmedd/sepsis-sentinel.git
cd sepsis-sentinel

# Switch to the emergency branch (contains all fixes)
git checkout feature/live-hospital
git pull origin feature/live-hospital
```

---

## Step 2: Python Environment (5 min)

```powershell
# Navigate to backend
cd $HOME\Documents\sepsis-sentinel\backend

# Create virtual environment (Python 3.12 required for ML dependencies)
py -3.12 -m venv .venv

# Activate
.\.venv\Scripts\Activate.ps1

# Upgrade pip
python -m pip install --upgrade pip

# Install dependencies (takes ~3-5 min for xgboost, scikit-learn, pandas)
pip install -r requirements.txt
```

**Verify XGBoost loads:**
```powershell
python -c "from app.ml.v1_adapter import get_v1_adapter; a = get_v1_adapter(); print(f'V1 loaded: {len(a.feature_columns)} features')"
# Expected: "V1 loaded: 172 features"
```

---

## Step 3: Environment Variables (2 min)

Create `.env` file in `backend/` directory:

```powershell
# Open Notepad to create .env
notepad .env
```

Paste (replace with your actual values from Render dashboard):
```env
# Database (copy from Render dashboard - DO NOT CHANGE the database itself)
DATABASE_URL=postgresql://postgres.[ref]:[password]@aws-0-ap-south-1.pooler.supabase.com:6543/postgres

# Operator auth (copy from Render dashboard)
DEMO_TOKEN=your-existing-demo-token

# Safety: MUST be false
ALLOW_DEMO_RESET=false

# Simulation mode
RISK_MODEL_MODE=parallel
SIMULATION_TICK_SECONDS=5

# CORS: Allow Vercel frontend
CORS_ORIGINS=https://sepsis-sentinel-brown.vercel.app

# CRITICAL: Start with simulation DISABLED (standby mode)
# This prevents duplicate writers while Render is still active
SIMULATION_ENABLED=false
```

**Save and close Notepad.**

---

## Step 4: Start Backend with Simulation DISABLED (2 min)

```powershell
# Ensure venv is activated
.\.venv\Scripts\Activate.ps1

# Start backend (simulation worker will NOT run)
# The API, WebSocket, and XGBoost will work, but no new observations generated
uvicorn app.main:app --host 0.0.0.0 --port 8000
```

**Verify in a NEW PowerShell window:**
```powershell
# Health check
Invoke-RestMethod -Uri "http://localhost:8000/api/v1/health" | ConvertTo-Json

# Expected:
# {
#   "status": "ok",
#   "database": "ONLINE",
#   ...
# }

# Verify simulation is disabled (check logs in first window)
# Should see: "SIMULATION_ENABLED=false: background simulation worker disabled."
```

**Verify XGBoost:**
```powershell
# Check a patient (should show V1 data from database, but no new predictions)
Invoke-RestMethod -Uri "http://localhost:8000/api/v1/patients/P-1608" | 
  Select-Object -ExpandProperty v1 | 
  Select-Object model_version, threshold
# Expected: SEPSIS-SENTINEL-V1, 0.6
```

---

## Step 5: Cloudflare Quick Tunnel (2 min)

**In a NEW PowerShell window:**

```powershell
# Download cloudflared if not already installed
# https://developers.cloudflare.com/cloudflare-one/connections/connect-networks/downloads/

# Start tunnel (free, no account needed, random URL)
cloudflared tunnel --url http://localhost:8000
```

**Output will show:**
```
+--------------------------------------------------------------------------------------------+
|  Your quick Tunnel has been created! Visit it at (it may take some time to be reachable):  |
|  https://random-words-here.trycloudflare.com                                               |
+--------------------------------------------------------------------------------------------+
```

**COPY THIS URL** — you'll need it for Vercel.

**Keep this window open** — closing it stops the tunnel.

---

## Step 6: Test with Vercel Frontend (DO NOT SWITCH YET)

The Vercel frontend currently points to Render. To test the tunnel WITHOUT switching production:

1. Open browser to: `https://sepsis-sentinel-brown.vercel.app`
2. Open DevTools (F12) → Console
3. Temporarily override the API URL:
   ```javascript
   // This only affects your browser session, not production
   localStorage.setItem('debug-api-url', 'https://your-tunnel-url.trycloudflare.com');
   location.reload();
   ```
   *Note: This requires frontend support for debug override. If not available, skip to cutover.*

**Better approach:** Test via direct API calls:
```powershell
# Replace with your tunnel URL
$TUNNEL = "https://your-tunnel-url.trycloudflare.com"

# Test health
Invoke-RestMethod -Uri "$TUNNEL/api/v1/health"

# Test patients
Invoke-RestMethod -Uri "$TUNNEL/api/v1/patients" | Select-Object -First 3

# Test WebSocket (using Python)
python -c "
import asyncio, websockets
async def test():
    uri = 'wss://your-tunnel-url.trycloudflare.com/ws/clinical-stream'
    # Note: wss:// not ws:// for Cloudflare
    print('WebSocket test - manual verification needed in browser')
asyncio.run(test())
"
```

---

## SAFE CUTOVER PROCEDURE (After Verification)

### Phase A: Prepare (5 min)

1. **Verify new backend:**
   - [ ] Health returns 200 with database ONLINE
   - [ ] XGBoost loads (172 features)
   - [ ] Speed control endpoint exists (will 401 without token, not 404)
   - [ ] Accelerated deterioration endpoint exists (will 401, not 404)
   - [ ] WebSocket connects

2. **Document current Render state:**
   - [ ] Note current sim_time from Render
   - [ ] Note active patient count
   - [ ] Screenshot dashboard (for comparison)

### Phase B: Stop Render Writer (2 min)

**CRITICAL: Do this ONLY when ready to cut over.**

1. Go to Render dashboard → sepsis-sentinel-backend
2. Click **"Suspend"** (NOT Delete)
   - This stops the service but preserves configuration
   - Can be resumed if rollback needed
3. Wait 30 seconds
4. Verify old backend is down:
   ```powershell
   # Should fail/timeout
   Invoke-RestMethod -Uri "https://sepsis-sentinel-backend.onrender.com/api/v1/health" -TimeoutSec 10
   ```

### Phase C: Enable Simulation on New Backend (2 min)

1. **Stop** the local backend (Ctrl+C in PowerShell)
2. Edit `.env`: Change `SIMULATION_ENABLED=false` → `SIMULATION_ENABLED=true`
3. **Restart** backend:
   ```powershell
   uvicorn app.main:app --host 0.0.0.0 --port 8000
   ```
4. Verify in logs: Simulation worker started (no "disabled" warning)
5. Verify health shows simulation RUNNING

### Phase D: Switch Vercel to New Backend (5 min)

1. Go to Vercel dashboard → sepsis-sentinel → Settings → Environment Variables
2. Find `VITE_API_URL`
3. Change from `https://sepsis-sentinel-backend.onrender.com` to your tunnel URL
   - Example: `https://random-words-here.trycloudflare.com`
   - **NO trailing slash**
4. Go to Deployments → Redeploy (with updated env var)
5. Wait for deployment (~2 min)
6. Open `https://sepsis-sentinel-brown.vercel.app`
7. Verify:
   - [ ] Dashboard loads with 24 patients
   - [ ] Vitals update without refresh (wait 30s, watch numbers change)
   - [ ] WebSocket shows "connected" / "LIVE"
   - [ ] Speed shows 120× (not 2.0×)

### Phase E: Verify Deterioration (5 min)

1. **Setup operator access:**
   - Go to System page → Demo Access
   - Enter DEMO_TOKEN (from your Render env vars)
   - Click Save

2. **Test deterioration:**
   - Go to Patients → select a stable patient (e.g., P-1608)
   - Record baseline: HR, Risk
   - Click "Simulate Deterioration"
   - Wait 30 seconds (DO NOT refresh)
   - Record: HR should increase, Risk should increase
   - Verify alert appears if thresholds crossed

3. **Verify XGBoost:**
   - Patient detail should show V1 section
   - Model: SEPSIS-SENTINEL-V1
   - Probability should be independent of DEMO risk

---

## ROLLBACK PROCEDURE (If Issues)

If the new backend has problems:

1. **Vercel:** Change `VITE_API_URL` back to `https://sepsis-sentinel-backend.onrender.com`, redeploy
2. **Render:** Dashboard → sepsis-sentinel-backend → **Resume**
3. **Local:** Stop the local backend (Ctrl+C) and close tunnel

Total rollback time: ~5 minutes.

---

## TROUBLESHOOTING

### "Module not found" errors
```powershell
# Ensure venv is activated and dependencies installed
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

### "Port 8000 already in use"
```powershell
# Find and kill process
Get-Process -Id (Get-NetTCPConnection -LocalPort 8000).OwningProcess | Stop-Process
```

### Cloudflare tunnel disconnects
- Quick Tunnels are temporary. If it disconnects, restart `cloudflared` and update Vercel with the new URL.
- For evaluation, keep the PowerShell window open and laptop awake.

### Database connection fails
- Verify DATABASE_URL is the Supabase **pooler** URL (port 6543, not 5432)
- Check Supabase dashboard: project is not paused
- Verify IP allowlist (Supabase allows all by default)

### WebSocket fails through tunnel
- Cloudflare Quick Tunnels support WebSocket
- Ensure using `wss://` (not `ws://`) for the tunnel URL
- Check browser console for specific errors

---

## SECURITY NOTES

- **NEVER** commit `.env` to GitHub (it's in .gitignore)
- **NEVER** share your DEMO_TOKEN publicly
- The tunnel URL is random and temporary — safe to use for evaluation
- Close the tunnel after evaluation to revoke access
- Render service is **suspended** (not deleted) — can resume if needed

---

## EVALUATION CHECKLIST

Before 11 AM PKT:

- [ ] Local backend running with SIMULATION_ENABLED=true
- [ ] Cloudflare tunnel active with URL copied
- [ ] Vercel pointing to tunnel URL
- [ ] Dashboard shows 24 patients updating
- [ ] Speed shows 120×
- [ ] Demo token saved in browser session
- [ ] Test deterioration works (one test only)
- [ ] XGBoost V1 showing on patient pages
- [ ] Laptop plugged in, sleep disabled
- [ ] Backup: Render can be resumed if needed

**Good luck!**
