# TripMind AI

TripMind AI is a multi-agent travel planning prototype. The backend runs a LangGraph sequence for supervision, currency conversion, destination, transportation, accommodation, weather, budget, itinerary and validation responsibilities. It includes provider adapters for Open-Meteo geocoding and weather, Wikipedia Geosearch for nearby places, Frankfurter reference rates and OSRM driving routes. External provider calls have bounded timeouts and short process-local caching.

## Structure

```text
apps/
  api/       FastAPI service, Pydantic contracts, workflow foundation, tests
  web/       Next.js App Router application
```

## Local development

Requirements are Node.js 20.19+ and Python 3.11+. From the repository root, run `npm ci`, then `npm run dev`. The frontend uses `http://localhost:8000` by default for its API. Frontend checks are `npm run typecheck`, `npm run lint`, `npm test --workspace apps/web`, and `npm run build`.

For the API, activate `apps/api/.venv`, then run `python -m pip install -e '.[dev]'` from `apps/api`, followed by `uvicorn app.main:app --reload --port 8000`. Backend checks are `python -m pytest` and `ruff check .`. Health check is `GET /api/health`. Set `FRONTEND_ORIGINS` to a comma-separated exact allowlist. Example environment files only contain non-secret configuration names.

## Planning modes and provider status

Set `DEMO_MODE=false` and `GEMINI_API_KEY` in the backend environment to enable the official Google Gen AI SDK adapter. `GEMINI_MODEL` defaults to `gemini-3.5-flash-lite`. A Gemini failure returns an error, with no silent demo fallback. Live Gemini generation has not been verified in automated tests. Destination research uses nearby geolocated Wikipedia pages through the MediaWiki Geosearch API. Flight and accommodation booking searches are not connected. Transportation and lodging values remain rough USD-based planning allowances, converted using the displayed Frankfurter reference rate when a non-USD currency is selected. They are not quotes. Open-Meteo free API usage is restricted to non-commercial use and requires attribution. OSM public tiles and OSRM public routing are best-effort and have no production SLA. The interface uses CSS illustration and no hero photography.

To enable Gemini locally, get a key from [Google AI Studio](https://aistudio.google.com/app/apikey), copy `apps/api/.env.example` to `apps/api/.env`, set `DEMO_MODE=false`, and set `GEMINI_API_KEY` in that local file or process environment. Keep the key server-side. Do not put it in the frontend environment or commit the `.env` file. Google’s [Gemini model deprecation schedule](https://ai.google.dev/gemini-api/docs/deprecations) is the source for checking model availability before a live integration test.

## Verification

Web checks are `npm run typecheck`, `npm run lint`, `npm test --workspace apps/web`, and `npm run build`. API checks are `python -m pytest` and `ruff check .` from `apps/api`. Gemini credentials are only required for live model calls.

## Security and deployment status

Trip generation, saved trips and personal dashboards are not authenticated yet. Do not deploy the current API as a public production service. Phase 4 must add Supabase authentication, authorization and Row Level Security before personal data is stored or private pages are exposed. Current API inputs use Pydantic validation, provider calls have bounded timeouts, and generation endpoints have a per-process limit of eight requests per IP per minute outside demo mode. A multi-instance deployment needs a shared rate-limit store and proxy-aware client identity. HTTPS, production CORS, database policies, exports and sharing still require implementation and verification.
