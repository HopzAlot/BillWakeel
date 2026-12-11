# Deploying BillWakeel

The app is two parts: a **backend** (FastAPI, run from the `Dockerfile` in the repository root)
and a **frontend** (a static site built with Vite). Deploy the backend first, because the
frontend is built with the backend's address in it.

This page was written in SCRUM-47. The Docker image was built and run locally; **nothing has been
deployed to a hosting service yet**, because that needs an account and a choice of host (see
"What is left to do by hand").

## Settings (environment variables)

Set these in the host's secret or environment settings. Never commit them: `.env` is ignored by git, and a
test (`test_no_secrets_are_committed`) fails if a key-like value is committed.

| Variable | Required | Default | What it does |
|---|---|---|---|
| `GOOGLE_API_KEY` | yes | none | Gemini API key. Without it bills cannot be read; `/health/ready` says so. |
| `GEMINI_MODEL` | no | `gemini-3.5-flash-lite` | Model name. |
| `GEMINI_RPM` | no | `15` | Model calls per minute this server will make (free tier of the default model). |
| `GEMINI_RPD` | no | `450` | Model calls per day this server will make; `0` turns it off. The free tier of the default model allows 500. |
| `SESSION_READS_PER_HOUR` | no | `20` | Bills one browser session may have read per hour; `0` turns it off. |
| `GEMINI_TIMEOUT_SECONDS` | no | `45` | How long to wait for one model call. |
| `FRONTEND_ORIGIN` | yes, when deployed | `http://localhost:5173` | The address of the deployed frontend. Several can be listed, comma separated. |
| `DATABASE_PATH` | no | `data/billwakeel.db` | Where the history database file is. Put it on a mounted volume to keep history across redeploys. |
| `UPLOAD_RETENTION_MINUTES` | no | `120` | Images that were never read are deleted after this long. |
| `KEEP_UPLOADS` | no | off | `1` keeps images after reading. Development and evaluation only; do not set it in production. |
| `MAX_UPLOAD_MB` | no | `10` | Largest accepted upload. |
| `PORT` | no | `8000` | Port the container listens on (many hosts set this for you). |

The free-tier guards (`GEMINI_RPM`, `GEMINI_RPD`, `SESSION_READS_PER_HOUR`) and the short-lived reading cache are kept
in the server's memory, so they reset when it restarts, and each server process counts for itself. Run **one** backend
process (one instance) so the limits mean what they say.

## 1. Backend

```bash
docker build -t billwakeel-backend .
docker run -p 8000:8000 \
  -e GOOGLE_API_KEY=... \
  -e FRONTEND_ORIGIN=https://your-frontend.example \
  -e DATABASE_PATH=/var/lib/billwakeel/billwakeel.db \
  -v billwakeel-data:/var/lib/billwakeel \
  billwakeel-backend
```

On a hosting service that builds from a Dockerfile (Render, Railway, Fly.io and similar), point it at this repository,
use the repository root as the build context, and set the variables above in its settings. The image is large
(it includes the embedding model used to find tariff clauses), so choose a plan with at least 1 GB of memory.

Checks once it is running:

- `GET /health` returns `{"status": "ok"}` (use this as the host's health check).
- `GET /health/ready` returns `"model_key_configured": true`. If it says `false`, the key is not set.
- `GET /docs` shows the API.

Without a volume, the history database is lost whenever the container is replaced. That is acceptable for a demo, but say so.

## 2. Frontend

```bash
cd frontend
npm ci
VITE_API_BASE_URL=https://your-backend.example npm run build
```

Upload the `frontend/dist` folder to any static host (Netlify, Vercel, Cloudflare Pages, GitHub Pages). Because the app uses
client-side routes (`/upload`, `/history`), the host must send unknown paths to `index.html` (Netlify: a `_redirects`
file with `/* /index.html 200`; Vercel and Cloudflare Pages: enable the single-page-app fallback).

Then set the backend's `FRONTEND_ORIGIN` to the frontend's address and restart it. If the browser reports a CORS error,
the two addresses do not match exactly (including `https://` and no trailing slash).

## 3. Smoke test after deploying

1. Open the frontend. Upload `data/samples/iesco_002.jpg`. It should be read and show four steps, with no findings.
2. Open History: the bill is listed. Press "Delete all my data": the list is empty.
3. Upload the same image twice in a row: the second reading is instant (it comes from the cache).
4. In the host's logs, check that no API key or bill values appear.

## What is left to do by hand

- Create the hosting accounts and deploy both parts (this page is the runbook).
- Put `GOOGLE_API_KEY` in the host's secret store. Use a key that is only for the deployed demo, and rotate it afterwards.
- Decide whether history must survive redeploys (mount a volume and set `DATABASE_PATH`).
- Put the deployed address in the demo script (SCRUM-49).

## Known limits

- One backend process only (the free-tier counters and the cache are per process).
- History is a SQLite file: fine for a demo, not for many users.
- The embedding model is downloaded when the image is built; the image needs no internet to find tariff clauses, but reading a bill needs to reach Google's Gemini service.
