# API security and deployment notes

## Current protections

- Trip generation, progress streaming, and day regeneration use an in-memory per-client sliding-window limit (8 requests per 60 seconds) and a three-slot process-local concurrency gate.
- OSRM route lookups use an in-memory per-client limit (60 requests per 60 seconds), a 12-second provider deadline, coordinate-count/range validation, and a 15-minute process-local cache capped at 256 entries.
- Provider requests use configured timeouts and bounded retry behavior where supported. User-visible provider errors do not expose upstream response bodies or credentials.
- The API rejects declared request bodies larger than 256 KiB. Pydantic schemas constrain supported currencies, trip lengths, traveller counts, quotes, and route coordinate counts.
- CORS permits only the origins configured in `FRONTEND_ORIGINS`; credentials are disabled. Production must set this to the exact HTTPS frontend origin(s), not `*`.
- The Gemini key stays server-side. The frontend only receives `NEXT_PUBLIC_API_URL`.

## Limits to understand before deployment

Rate limits, concurrency slots, and route cache live in one Python process. Restarting the process clears them, and multiple replicas do not share them. This is suitable as best-effort protection for the current account-free, no-database phase, not a distributed abuse-control guarantee. Do not scale replicas while claiming a global per-user limit.

The limiter uses the TCP peer address (`request.client.host`) and intentionally ignores client-supplied `X-Forwarded-For`. If a reverse proxy is introduced, configure Uvicorn to trust forwarded headers only from that exact proxy address (for example, `--proxy-headers --forwarded-allow-ips=<proxy-IP>`). Never trust `*` on an internet-facing deployment.

Keep the API behind HTTPS at deployment, restrict firewall ingress to the proxy, configure provider/Gemini secrets in the hosting platform, and run the existing tests and production build against the final environment. No deployment or live production verification has been performed here.
