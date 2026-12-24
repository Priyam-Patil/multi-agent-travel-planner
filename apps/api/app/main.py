import asyncio
import json
from datetime import date
from time import monotonic
from typing import get_args

from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, StreamingResponse

from app.agents.workflow import (
    accommodation,
    budget,
    currency_agent,
    resolve_locations,
    supervisor,
    transportation,
    workflow,
)
from app.gemini import GeminiProviderError
from app.matching import link_attractions
from app.providers import (
    RouteRequest,
    convert_currency,
    driving_route,
    forecast,
    geocode_city,
    research_destination,
    suggest_locations,
)
from app.rate_limit import SlidingWindowLimiter, planner_limiter
from app.schemas import (
    ReplanRequest,
    StyleBudgetOption,
    StyleComparisonResponse,
    TripRequest,
    TripResponse,
)
from app.settings import settings
from app.trip_advice import optimize_flexible_routes, packing_recommendations

app = FastAPI(title="TripMind AI API", version="0.2.0")
origins = [item.strip() for item in settings.frontend_origins.split(",") if item.strip()]
app.add_middleware(
    CORSMiddleware,
    allow_origins=origins,
    allow_methods=["GET", "POST"],
    allow_headers=["Content-Type"],
    allow_credentials=False,
)
planning_slots = asyncio.Semaphore(3)
route_limiter = SlidingWindowLimiter(limit=60, window_seconds=60)
route_cache: dict[str, tuple[float, dict]] = {}
route_cache_lock = asyncio.Lock()


@app.middleware("http")
async def limit_generation(request: Request, call_next):
    if request.method == "POST" and request.headers.get("content-length"):
        try:
            if int(request.headers["content-length"]) > 256 * 1024:
                return JSONResponse(status_code=413, content={"detail": "Request body is too large."})
        except ValueError:
            return JSONResponse(status_code=400, content={"detail": "Invalid request length."})
    limited = request.method == "POST" and request.url.path in {
        "/api/trips/plan", "/api/trips/progress", "/api/trips/replan-day",
    }
    if limited:
        client = request.client.host if request.client else "unknown"
        allowed, retry_after = planner_limiter.allow(client)
        if not allowed:
            return JSONResponse(
                status_code=429,
                content={"detail": "Planning request limit reached. Please retry shortly."},
                headers={"Retry-After": str(retry_after)},
            )
        try:
            await asyncio.wait_for(planning_slots.acquire(), timeout=2)
        except TimeoutError:
            return JSONResponse(
                status_code=503,
                content={"detail": "Planner is busy. Please retry shortly."},
                headers={"Retry-After": "2"},
            )
    try:
        return await call_next(request)
    finally:
        if limited:
            planning_slots.release()


@app.get("/api/health")
def health():
    return {
        "status": "ok",
        "mode": "gemini" if settings.gemini_api_key else "unconfigured",
        "live_integrations": True,
        "integration_mode": "best_effort_public_services",
        "gemini_configured": bool(settings.gemini_api_key),
    }


@app.get("/api/providers/geocode")
async def geocode(query: str):
    return await geocode_city(query)


@app.get("/api/providers/suggest")
async def suggest(query: str):
    return await suggest_locations(query)


@app.get("/api/providers/destination")
async def get_destination(query: str):
    return await research_destination(query)


@app.get("/api/providers/weather")
async def get_weather(destination: str, start_date: date, end_date: date):
    return await forecast(destination, start_date, end_date)


@app.get("/api/providers/currency")
async def get_conversion(amount: float, base: str, quote: str):
    from app.schemas import Currency

    supported = get_args(Currency)
    base_code = base.upper()
    quote_code = quote.upper()
    if base_code not in supported or quote_code not in supported:
        raise HTTPException(status_code=422, detail="Currency is not supported")
    return await convert_currency(amount, base_code, quote_code)


@app.post("/api/providers/route")
async def get_route(payload: RouteRequest, request: Request):
    client = request.client.host if request.client else "unknown"
    allowed, retry_after = route_limiter.allow(client)
    if not allowed:
        raise HTTPException(status_code=429, detail="Route lookup limit reached. Please retry shortly.",
                            headers={"Retry-After": str(retry_after)})
    key = json.dumps(payload.coordinates, separators=(",", ":"))
    now = monotonic()
    async with route_cache_lock:
        cached = route_cache.get(key)
        if cached and cached[0] > now:
            return cached[1]
        if cached:
            route_cache.pop(key, None)
    result = await asyncio.wait_for(driving_route(payload), timeout=12)
    encoded = result.model_dump(mode="json")
    async with route_cache_lock:
        if len(route_cache) >= 256:
            route_cache.pop(next(iter(route_cache)))
        route_cache[key] = (monotonic() + 900, encoded)
    return encoded


@app.post("/api/trips/plan", response_model=TripResponse)
async def plan_trip(request: TripRequest):
    try:
        result = await asyncio.wait_for(workflow.ainvoke({"request": request}), timeout=85)
        result["packing_checklist"] = packing_recommendations(
            request,
            result.get("weather"),
            origin_location=result.get("origin_location"),
            destination_location=result.get("destination_location"),
            itinerary=result.get("itinerary"),
        )
        for key in ("origin_location", "destination_location", "weather"):
            if result.get(key):
                result[key] = result[key].model_dump(mode="json")
        return result
    except TimeoutError as exc:
        raise HTTPException(
            status_code=504, detail="Trip planning exceeded its time limit. Please retry."
        ) from exc
    except GeminiProviderError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(
            status_code=502, detail=f"Trip planning failed ({type(exc).__name__})."
        ) from exc


@app.post("/api/trips/replan-day")
async def replan_day(payload: ReplanRequest):
    if not settings.gemini_api_key:
        raise HTTPException(status_code=503, detail="AI itinerary generation is not configured.")
    days = list(payload.itinerary)
    from app.gemini import generate_itinerary

    try:
        origin_location, location = await asyncio.gather(
            geocode_city(payload.request.origin), geocode_city(payload.request.destination)
        )
        research = await research_destination(payload.request.destination, location)
        regenerated = await generate_itinerary(
            payload.request,
            payload.itinerary,
            f"Change day {payload.day}: {payload.instruction}. Preserve every other day unchanged.",
            attractions=research.attractions,
            destination_location=location,
            requested_day=payload.day,
        )
        days[payload.day - 1] = link_attractions(regenerated, research.attractions)[0]
        days = await optimize_flexible_routes(days, payload.request, research.attractions,
                                              requested_day=payload.day)
        try:
            current_weather = await forecast(
                payload.request.destination, payload.request.start_date,
                payload.request.end_date, location,
            )
        except Exception:  # noqa: BLE001 - weather is optional context
            current_weather = None
        return {
            "itinerary": days,
            "attractions": research.attractions,
            "packing_checklist": packing_recommendations(
                payload.request, current_weather, origin_location, location, days,
            ),
            "weather": current_weather.model_dump(mode="json") if current_weather else None,
            "changed_day": payload.day,
            "provenance": "ai_generated",
            "warning": "Generated activity details are not source-verified.",
        }
    except Exception as exc:
        if isinstance(exc, GeminiProviderError):
            raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc
        raise HTTPException(
            status_code=502,
            detail=f"Gemini day regeneration failed ({type(exc).__name__}).",
        ) from exc


@app.post("/api/trips/recalculate-budget")
async def recalculate_budget(request: TripRequest):
    state = {"request": request, **supervisor({"request": request})}
    state.update(await resolve_locations(state))
    state.update(await currency_agent(state))
    state.update(transportation(state))
    state.update(accommodation(state))
    state.update(budget(state))
    return {
        **state["budget"].model_dump(mode="json"),
        "transportation_options": state["transportation_options"],
        "accommodation_options": state["accommodation_options"],
    }


@app.post("/api/trips/compare-styles", response_model=StyleComparisonResponse)
async def compare_styles(request: TripRequest):
    options = []
    base = {"request": request, **supervisor({"request": request})}
    base.update(await resolve_locations(base))
    base.update(await currency_agent(base))
    for style in ("economical", "balanced", "premium"):
        styled_request = request.model_copy(update={"style": style})
        state = {**base, "request": styled_request}
        state.update(transportation(state))
        state.update(accommodation(state))
        state.update(budget(state))
        options.append(StyleBudgetOption(style=style, budget=state["budget"]))
    return StyleComparisonResponse(options=options)


@app.post("/api/trips/progress")
async def trip_progress(request: TripRequest):
    async def events():
        state = {"request": request}
        try:
            async for event in workflow.astream({"request": request}, stream_mode="updates"):
                for node, payload in event.items():
                    state.update(payload)
                    agent = (
                        payload.get("agents", [])[-1].model_dump()
                        if payload.get("agents")
                        else None
                    )
                    yield f"event: agent\ndata: {json.dumps({'node': node, 'agent': agent})}\n\n"
            state["packing_checklist"] = packing_recommendations(
                request,
                state.get("weather"),
                origin_location=state.get("origin_location"),
                destination_location=state.get("destination_location"),
                itinerary=state.get("itinerary"),
            )
            for key in ("origin_location", "destination_location", "weather"):
                if state.get(key):
                    state[key] = state[key].model_dump(mode="json")
            result = TripResponse.model_validate(state)
            yield f"event: complete\ndata: {result.model_dump_json()}\n\n"
        except Exception as exc:  # noqa: BLE001 - keep internal error details out of SSE clients
            detail = exc.detail if isinstance(exc, HTTPException) else "Planning could not complete. Please retry."
            yield f"event: error\ndata: {json.dumps({'detail': detail})}\n\n"

    return StreamingResponse(
        events(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )
