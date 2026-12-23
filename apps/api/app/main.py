import asyncio
import json
from datetime import date
from typing import get_args

from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, StreamingResponse

from app.agents.workflow import (
    accommodation,
    budget,
    currency_agent,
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
)
from app.rate_limit import planner_limiter
from app.schemas import (
    Activity,
    ReplanRequest,
    StyleBudgetOption,
    StyleComparisonResponse,
    TripRequest,
    TripResponse,
)
from app.settings import settings

app = FastAPI(title="TripMind AI API", version="0.2.0")
origins = [item.strip() for item in settings.frontend_origins.split(",") if item.strip()]
app.add_middleware(
    CORSMiddleware,
    allow_origins=origins,
    allow_methods=["GET", "POST"],
    allow_headers=["Content-Type"],
    allow_credentials=False,
)


@app.middleware("http")
async def limit_generation(request: Request, call_next):
    if (not settings.demo_mode and request.method == "POST"
            and request.url.path in {"/api/trips/plan", "/api/trips/progress", "/api/trips/replan-day"}):
        client = request.client.host if request.client else "unknown"
        allowed, retry_after = planner_limiter.allow(client)
        if not allowed:
            return JSONResponse(
                status_code=429,
                content={"detail": "Planning request limit reached. Please retry shortly."},
                headers={"Retry-After": str(retry_after)},
            )
    return await call_next(request)


@app.get("/api/health")
def health():
    return {
        "status": "ok",
        "mode": "demo" if settings.demo_mode else ("gemini" if settings.gemini_api_key else "demo"),
        "live_integrations": not settings.demo_mode,
        "integration_mode": "best_effort_public_services" if not settings.demo_mode else "disabled",
        "gemini_configured": bool(settings.gemini_api_key),
    }


@app.get("/api/providers/geocode")
async def geocode(query: str):
    return await geocode_city(query)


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
async def get_route(request: RouteRequest):
    return await driving_route(request)


@app.post("/api/trips/plan", response_model=TripResponse)
async def plan_trip(request: TripRequest):
    try:
        result = await asyncio.wait_for(workflow.ainvoke({"request": request}), timeout=85)
        result["packing_checklist"] = [
            "Travel documents",
            "Medication and personal essentials",
            "Weather-appropriate layers (check forecast close to departure)",
            "Chargers and adapters",
        ]
        if result.get("weather_rainy"):
            result["packing_checklist"].append("Compact rain jacket or umbrella")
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
    if payload.day > len(payload.itinerary):
        raise HTTPException(status_code=422, detail="Requested day is outside the itinerary")
    days = list(payload.itinerary)
    current = days[payload.day - 1]
    if not settings.demo_mode and settings.gemini_api_key:
        from app.gemini import generate_itinerary

        try:
            regenerated = await generate_itinerary(
                payload.request,
                payload.itinerary,
                f"Change day {payload.day}: {payload.instruction}. Preserve every other day unchanged.",
                attractions=payload.attractions,
            )
            days[payload.day - 1] = link_attractions([regenerated[payload.day - 1]], payload.attractions)[0]
            return {
                "itinerary": days,
                "changed_day": payload.day,
                "provenance": "ai_generated",
                "warning": "Generated suggestions are not source-verified.",
            }
        except Exception as exc:
            if isinstance(exc, GeminiProviderError):
                raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc
            raise HTTPException(
                status_code=502,
                detail=f"Gemini day regeneration failed ({type(exc).__name__}).",
            ) from exc
    days[payload.day - 1] = current.model_copy(
        update={
            "title": payload.instruction,
            "activities": [
                Activity(
                    title=payload.instruction,
                    description="Replanned suggestion. Verify local details before relying on it.",
                    category="suggestion",
                )
            ],
        }
    )
    return {
        "itinerary": days,
        "changed_day": payload.day,
        "provenance": "demonstration",
        "warning": "Replacement is a generic suggestion. Live destination facts are unavailable.",
    }


@app.post("/api/trips/recalculate-budget")
async def recalculate_budget(request: TripRequest):
    state = {"request": request, **supervisor({"request": request})}
    state.update(await currency_agent(state))
    state.update(transportation(state))
    state.update(accommodation(state))
    state.update(budget(state))
    return state["budget"]


@app.post("/api/trips/compare-styles", response_model=StyleComparisonResponse)
async def compare_styles(request: TripRequest):
    options = []
    for style in ("economical", "balanced", "premium"):
        styled_request = request.model_copy(update={"style": style})
        state = {"request": styled_request, **supervisor({"request": styled_request})}
        state.update(await currency_agent(state))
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
            state["packing_checklist"] = ["Travel documents", "Medication and personal essentials", "Weather-appropriate layers", "Chargers and adapters"]
            if state.get("weather_rainy"):
                state["packing_checklist"].append("Compact rain jacket or umbrella")
            result = TripResponse.model_validate(state)
            yield f"event: complete\ndata: {result.model_dump_json()}\n\n"
        except Exception as exc:  # noqa: BLE001 - keep internal error details out of SSE clients
            yield f"event: error\ndata: {json.dumps({'detail': type(exc).__name__})}\n\n"

    return StreamingResponse(
        events(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )
