# Deploy: Vercel + Render + Postgres

Three pieces. Nothing about the local workflow changes — with `DATABASE_URL`
unset, the app still uses `data/sentinel.db` and behaves exactly as before.

```
web/index.html  ──►  Vercel          (static dashboard, free)
sentinel/app/server.py ──► Render     (FastAPI, free tier)
data/sentinel.db  ──►  Postgres       (Render managed, free tier)
```

---

## 0. One-time: put it on GitHub

Render and Vercel both deploy from a repo.

```bash
cd C:\Users\divya\OneDrive\Desktop\okk\sentinel
git init
git add .
git commit -m "sentinel: trading intelligence, paper only"
gh repo create sentinel --private --source=. --push
```

`.gitignore` already excludes `.env` and `data/`, so keys and the local database
are not uploaded.

---

## 1. Backend + Postgres

### Database — Neon (free, does not expire)

Already provisioned for this project:

- project `sentinel` (`dawn-dream-11375627`), region `aws-us-east-2`
- database `neondb`, role `neondb_owner`

The connection string lives in `.env` as `DATABASE_URL` (gitignored).
`render.yaml` no longer creates a Render Postgres — its free tier expires
after 30 days, Neon's does not.

### Backend — Render (free, sleeps when idle)

1. Render Dashboard → **New → Web Service** → pick this repo.
2. Build command: `pip install -r requirements.txt`
   Start command: `uvicorn sentinel.app.server:app --host 0.0.0.0 --port $PORT`
3. Environment: paste `DATABASE_URL` from `.env`, and `OMNIROUTE_API_KEY`.

Free tier spins down after 15 minutes idle and wakes in about a minute.

### Alternative — Railway

`railway.json` + `Dockerfile` are included. Railway's free plan is **$1 of
usage credit a month** (~100 MB RAM-month) — not enough for an always-on
service plus a database. Hobby is $5/mo. Use Render if the constraint is cost.

### Either way

`DATABASE_URL` unset → SQLite; set → Postgres. Same code, same SQL.

### What changed in the code

`sentinel/core/db.py` is the seam. Same SQL, same call sites:

```python
from . import db
with db.connect(PAPER_DB) as c:
    c.execute("SELECT * FROM paper_positions WHERE symbol=?", (sym,)).fetchall()
```

- `DATABASE_URL` unset → SQLite file (local, zero config)
- `DATABASE_URL` set → Postgres (`?` → `%s`, `AUTOINCREMENT` → `SERIAL`,
  inserts get `RETURNING id`)

---

## 2. Vercel: dashboard

1. Vercel Dashboard → **Add New → Project**.
2. Import the same repo, but set **Root Directory** to `web`.
3. Framework preset: **Other** / static. No build command needed.
4. Deploy.

Then open the deployed URL, paste the Render API URL into the box, press **Save**.
The URL is stored in the browser's `localStorage` only.

---

## 3. Move your local history into the cloud

Locally the data is two SQLite files; in the cloud it is one Postgres database.
`export` reads both, `import` writes to whatever the process is pointed at.

Already done for this project — the local history (8 decisions, 4 paper
positions) is in Neon. To refresh it later:

```bash
python run.py export
DATABASE_URL=<neon url> python run.py import data/export/sentinel-export.json --clear
```

Ids are preserved, so `outcomes.decision_id` still points at its decision. On
Postgres the serial sequences are reset afterwards so new inserts don't collide.
A repeated import skips rows whose id already exists; `--clear` empties first.

Verify from the dashboard: the KPI row should show your real decisions and
paper positions instead of zeros.

---

## 4. Verify

```bash
curl https://sentinel-api-<id>.onrender.com/api/health
curl https://sentinel-api-<id>.onrender.com/api/overview
curl https://sentinel-api-<id>.onrender.com/api/paper
```

All three should return JSON. If `/api/health` says `degraded` with
"router unreachable", that just means OmniRoute isn't running on the server —
the deterministic layer and the paper engine still work.

---

## 5. Limitations worth knowing

- **The gateway has to run somewhere.** OmniRoute is on `localhost:20128` on your
  PC. On Render the LLM features are dormant. Either run OmniRoute on the VPS
  too, or accept a rule-based-only deployment.
- **Market data is fetched live** (Yahoo/Google/Screener), so the cloud instance
  reads real prices — it does not need your local files.
- **Paper positions live in Postgres** in the cloud. They are separate from the
  local `data/paper.db`. That is intentional: cloud and local are two worlds.
- **The free Render tier sleeps.** For a dashboard you check occasionally, fine.

---

## 5. Local development still works

```bash
python run.py serve          # http://127.0.0.1:8765
python -m pytest tests -q    # 185 tests
```

Nothing to install for the cloud path until you actually deploy.
