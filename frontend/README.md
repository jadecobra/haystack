# LongMuch frontend

Next.js App Router UI for LongMuch (`longmuch-web`).

## Dev

Start both the frontend and backend from the repo root with isolated ports (`3457-3464` for Next.js, `8015-8022` for FastAPI):

```bash
scripts/dev
```

`scripts/dev` wraps `.cursor/skills/verify-haystack/helpers/launch`, prints the allocated `FRONTEND_ORIGIN` and `BACKEND_ORIGIN`, and avoids `:3000` and `:8000` (which collide with sibling repos and are outside the backend CORS allowlist). Check health with `scripts/dev doctor` and stop the servers with `scripts/dev stop`.

Only one `next dev` process can run per `frontend/` tree because Next.js holds `frontend/.next/dev/lock`. If another process holds that lock, `scripts/dev` exits with the owning PID and command.

## Backend origin

`app/api/analyze/[ticker]/route.ts` proxies to the FastAPI backend. Set one of:

- `BACKEND_ORIGIN`
- `HAYSTACK_BACKEND_ORIGIN`

`scripts/dev` sets both variables to the allocated isolated backend origin. On Vercel, set `BACKEND_ORIGIN` to the Render API URL.
