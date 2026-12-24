# TripMind AI

TripMind AI is a multi-agent travel planning prototype. The backend runs a LangGraph sequence for supervision, currency conversion, destination, transportation, accommodation, weather, budget, itinerary and validation responsibilities. It uses Wikipedia and Wikidata for qualified locations and nearby places, Open-Meteo for geocoding fallback and weather, OpenStreetMap for named nearby stays, Frankfurter for reference exchange rates, and OSRM for driving routes. External provider calls have bounded timeouts and short process-local caching.

## Structure

```text
apps/
  api/       FastAPI service, Pydantic contracts, workflow foundation, tests
  web/       Next.js App Router application
```

## Local development

Requirements are Node.js 20.19+ and Python 3.11+. From the repository root, run `npm ci`, then `npm run dev`. The frontend uses `http://localhost:8000` by default for its API. Frontend checks are `npm run typecheck`, `npm run lint`, `npm test --workspace apps/web`, and `npm run build`.

For the API, activate `apps/api/.venv`, then run `python -m pip install -e '.[dev]'` from `apps/api`, followed by `uvicorn app.main:app --reload --port 8000`. Backend checks are `python -m pytest` and `ruff check .`. Health check is `GET /api/health`. Set `FRONTEND_ORIGINS` to a comma-separated exact allowlist. Example environment files only contain non-secret configuration names.

## Planning and provider status

Set `GEMINI_API_KEY` in the backend environment to enable itinerary generation through the official Google Gen AI SDK. `GEMINI_MODEL` defaults to `gemini-3.5-flash-lite`; confirm model availability for your account. If the key or provider is unavailable, planning returns an error rather than a fictional itinerary. Automated tests use isolated provider fixtures. AI activity descriptions are suggestions; linked places and coordinates come from separately retrieved records. Flight fares, accommodation rates, availability, meals, local travel fares and admission prices are not connected. Their amounts are `null`, and affordability remains unconfirmed. Frankfurter rates are available for converting supported amounts but do not supply prices. Daily routes display itinerary order; they are not optimized. Open-Meteo free API usage is restricted to non-commercial use and requires attribution. Public OSM tiles and OSRM routing are best effort without a production SLA. The interface uses CSS backgrounds and no hero photography.

To enable Gemini locally, get a key from [Google AI Studio](https://aistudio.google.com/app/apikey), copy `apps/api/.env.example` to `apps/api/.env`, and set `GEMINI_API_KEY` in that local file or process environment. Keep the key server-side. Do not put it in the frontend environment or commit the `.env` file. Check [model availability and deprecations](https://ai.google.dev/gemini-api/docs/deprecations) before a live integration test.

## Verification

Web checks are `npm run typecheck`, `npm run lint`, `npm test --workspace apps/web`, and `npm run build`. API checks are `python -m pytest` and `ruff check .` from `apps/api`. Gemini credentials are only required for live model calls.

## Security and deployment status

Trip generation, saved trips and personal dashboards are not authenticated yet. Do not deploy the current API as a public production service. Authentication, authorization and Row Level Security must be added before personal data is stored or private pages are exposed. Current API inputs use Pydantic validation, provider calls have bounded timeouts, and generation endpoints have a per-process limit of eight requests per IP per minute. A multi-instance deployment needs a shared rate-limit store and proxy-aware client identity. HTTPS, production CORS, database policies, exports and sharing still require implementation and verification.
