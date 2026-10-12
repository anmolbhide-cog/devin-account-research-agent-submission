# Deploying Cog

Two pieces, two hosts:

| Piece | Host | Why |
| --- | --- | --- |
| Web console (`web/`, Next.js) | Vercel | static assets, rep login, and the `/api/ara/*` relay |
| API (`ara/`, FastAPI) | Render (`render.yaml`) | long-running Python, a persistent disk for the store, caches and rep networks |

The browser never calls the API directly. It calls `/api/ara/...` on the Vercel site; the middleware checks the
rep's session first, and the relay (`web/app/api/ara/[...path]/route.ts`) forwards with the shared `X-ARA-Key`.
The API rejects every call without that key (`ARA_API_KEY`), except `/health` and the signed `/webhooks/*`.

## 1. API on Render

1. render.com -> New -> Blueprint -> pick this GitHub repo. It reads `render.yaml` (Starter instance + 2 GB disk).
2. Fill the `sync: false` values: `ANTHROPIC_API_KEY`, `CRUSTDATA_API_KEY`, `TOGETHER_API_KEY`, `PARALLEL_API_KEY`,
   `HUBSPOT_ACCESS_TOKEN` (optional; fake CRM until set), `ARA_UI_URL` (the Vercel URL, after step 2).
3. Copy the generated `ARA_API_KEY` value (Environment tab) for Vercel.
4. Check `https://<service>.onrender.com/health` answers 200.

## 2. Console on Vercel

Project root directory: `web`. Environment variables (Production):

| Variable | Value |
| --- | --- |
| `NEXT_PUBLIC_API_URL` | `/api/ara` |
| `ARA_API_URL` | `https://<service>.onrender.com` |
| `ARA_API_KEY` | the value from Render |
| `COG_SESSION_SECRET` | `openssl rand -hex 32` |
| `COG_REPS` | output of `.venv/bin/ara reps env` (or `ara reps vercel-sync`) |
| `COG_PASSWORD` | optional shared fallback password for the `admin` login |

Leave `NEXT_PUBLIC_DATA_MODE` unset for the live site (set it to `static` only for a read-only demo with no API).

From the repo: `cd web && npx vercel link` once, then `npx vercel --prod`, or connect the GitHub repo in the
Vercel dashboard with root directory `web` so every push to `main` deploys.
