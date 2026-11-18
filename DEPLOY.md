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

### Option A — Railway (no sleeping, no 30-day database expiry)

1. Push the repo to GitHub.
2. Railway → **New Project → Deploy from GitHub repo**.
3. It reads `railway.json` and builds `Dockerfile`.
4. **New → Database → PostgreSQL** in the same project.
5. Add the `DATABASE_URL` variable to the service (Railway can reference the
   DB's `DATABASE_URL` directly: `${{Postgres.DATABASE_URL}}`).
6. Add `OMNIROUTE_API_KEY`.

`railway.json` sets the health check on `/api/health` and restarts on failure.

### Option B — Render (free, but the service sleeps)

1. Render Dashboard → **New → Blueprint**.
2. Pick the repo; `render.yaml` creates `sentinel-api` + `sentinel-db`.
3. Add `OMNIROUTE_API_KEY`.

Free tier sleeps after inactivity — first request takes ~30 s. The free Postgres
**expires after 30 days**, so plan to move to a paid plan or Neon.

### Either way

`Dockerfile` is the same image for both. `DATABASE_URL` unset → SQLite;
set → Postgres. Nothing else changes.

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

```bash
# on this machine — writes data/export/sentinel-export.json
python run.py export

# copy the file to the cloud box (scp / OneDrive / whatever), then:
DATABASE_URL=postgresql://... python run.py import sentinel-export.json --clear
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
