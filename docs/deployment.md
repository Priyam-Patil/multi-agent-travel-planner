# Deployment preparation

This repository has a Next.js frontend in `apps/web` and a FastAPI backend in `apps/api`. The Render blueprint at the repository root configures the API build, start command, health check, and production environment variable names. It deliberately leaves `FRONTEND_ORIGINS` and `GEMINI_API_KEY` for dashboard configuration.

## Render API

1. Create a Render Web Service from this repository and select the root `render.yaml` Blueprint (or configure a Web Service manually).
2. Choose the Free plan only if its limits are acceptable. The current Render Free web service sleeps after inactivity, has an ephemeral filesystem, and is intended for hobby/testing use rather than production. First requests can wait for a cold start. Render documents included-usage limits; monitor them and do not add a payment method if the expenditure target is zero.
3. Confirm the generated API URL, such as `https://<service>.onrender.com`.
4. Set `GEMINI_API_KEY` in Render's secret environment settings. Set `FRONTEND_ORIGINS` to the exact HTTPS Vercel production origin after the frontend is created (for example `https://<project>.vercel.app`). Do not use `*` or include a path. The configured API uses no credentialed CORS.
5. Confirm `GET https://<service>.onrender.com/api/health` reports a healthy status. The API binds to Render's `$PORT` on `0.0.0.0` through the configured command.

## Vercel frontend

1. Import this repository into Vercel and set the project Root Directory to `apps/web`.
2. Use the detected Next.js framework and the existing scripts: build `npm run build`; start is managed by Vercel. No custom output or server command is needed.
3. Add `NEXT_PUBLIC_API_URL=https://<service>.onrender.com` to the Vercel Production environment. This public variable is compiled into the browser bundle and must contain only the API base URL, never credentials.
4. Deploy, note the exact Vercel production origin, then update Render's `FRONTEND_ORIGINS` to that origin and redeploy/restart the API.
5. Verify the deployed health endpoint, browser network requests, autocomplete, plan generation, budget quote recalculation, day regeneration, and PDF download.

## Security and free-tier limits

`GEMINI_API_KEY` is read only by FastAPI. Keep it out of Vercel and `NEXT_PUBLIC_*` variables. Planning rate limiting and concurrency are in-memory and per process; they reset on restart and do not coordinate across replicas. The limiter uses the TCP peer address and does not trust client-provided forwarded headers. Before relying on per-client limits behind a hosting proxy, verify that the platform's proxy identity can be trusted and configured safely; do not enable wildcard forwarded-header trust. A free Render instance is single-instance, but its sleeping/restarts clear in-memory limits. Provider services are best-effort and can be unavailable.

This is deployment configuration, not evidence of a completed hosted deployment or production security review. No hosted URLs, provider calls, or browser checks have been verified from this workspace yet.
