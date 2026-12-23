"""Typed LangGraph planner with deterministic estimates and explicit provenance."""

from datetime import date, timedelta
from typing import TypedDict

from app.schemas import (
    Activity,
    AgentStatus,
    Attraction,
    BudgetBreakdown,
    CostEstimate,
    DailyPlan,
    SourceReference,
    TravelOption,
    TripRequest,
    ValidationWarning,
)
from app.settings import settings


class TripState(TypedDict, total=False):
    request: TripRequest
    agents: list[AgentStatus]
    itinerary: list[DailyPlan]
    transportation_options: list[TravelOption]
    accommodation_options: list[TravelOption]
    budget: BudgetBreakdown
    packing_checklist: list[str]
    warnings: list[ValidationWarning]
    summary: str
    mode: str
    fx_rate: float
    exchange_rate_date: date | None
    exchange_source: SourceReference | None
    sources: list[SourceReference]
    attractions: list[Attraction]
    weather_rainy: bool


def money(value: float, r: TripRequest) -> CostEstimate:
    return CostEstimate(amount=round(max(0, value), 2), currency=r.currency, provenance="estimated")


def supervisor(state: TripState) -> TripState:
    r = state["request"]
    days = (r.end_date - r.start_date).days + 1
    return {
        "summary": f"{days} days in {r.destination}",
        "mode": "demo" if settings.demo_mode or not settings.gemini_api_key else "gemini",
        "agents": [
            AgentStatus(
                name="Supervisor",
                status="complete",
                detail="Requirements normalized",
                provenance="ai_generated",
            )
        ],
        "warnings": [
            ValidationWarning(
                code="UNVERIFIED_BOOKING_DATA",
                message="Prices, availability and opening hours are not live verified. Forecasts and place research are labeled separately when available.",
                severity="info",
            ),
            ValidationWarning(
                code="DEMO_ESTIMATE_ASSUMPTIONS",
                message="Cost allowances are rough USD-based planning assumptions converted at the displayed reference rate, not market research or quotes.",
                severity="warning",
            ),
        ],
    }


async def destination(state: TripState) -> TripState:
    attractions: list[Attraction] = []
    source = None
    if not settings.demo_mode:
        from app.providers import research_destination

        try:
            research = await research_destination(state["request"].destination)
            attractions = research.attractions
            source = research.source
        except Exception:  # noqa: BLE001 - provider failure must not reveal internals or block planning
            attractions = []
    return {
        "attractions": attractions,
        "sources": state.get("sources", []) + ([source] if source else []),
        "agents": state["agents"]
        + [
            AgentStatus(
                name="Destination research",
                status="complete" if attractions else "unavailable",
                detail=(
                    f"{len(attractions)} geolocated Wikipedia pages found nearby."
                    if attractions else "Nearby destination pages unavailable."
                ),
                provenance="verified_live" if attractions else "unavailable",
            )
        ],
    }


async def currency_agent(state: TripState) -> TripState:
    r = state["request"]
    if r.currency == "USD":
        rate = 1.0
        rate_date = None
        source = SourceReference(label="USD base assumptions", provenance="estimated")
    else:
        from app.providers import convert_currency

        converted = await convert_currency(1.0, "USD", r.currency)
        rate = converted.rate
        rate_date = converted.rate_date
        source = converted.source
    return {
        "fx_rate": rate,
        "exchange_rate_date": rate_date,
        "exchange_source": source,
        "sources": [source],
        "agents": state["agents"]
        + [
            AgentStatus(
                name="Currency conversion",
                status="complete",
                detail="Base planning allowances converted to the selected currency.",
                provenance="verified_live" if r.currency != "USD" else "estimated",
            )
        ],
    }


def transportation(state: TripState) -> TripState:
    r = state["request"]
    estimate = (
        {"flight": 450, "train": 110, "bus": 65, "car": 180, "any": 330}[r.transportation]
        * r.travelers
        * state.get("fx_rate", 1.0)
    )
    opt = TravelOption(
        category="transportation",
        title=f"{r.transportation.title()} planning allowance",
        description="Estimate only. Compare providers before booking.",
        cost=money(estimate, r),
        source=SourceReference(label="Rule-of-thumb estimate", provenance="estimated"),
        resource_url="https://www.rome2rio.com/",
        resource_label="Compare routes on Rome2Rio",
    )
    return {
        "transportation_options": [opt],
        "agents": state["agents"]
        + [
            AgentStatus(
                name="Transportation",
                status="complete",
                detail="Deterministic planning allowance; no fares queried.",
                provenance="estimated",
            )
        ],
    }


def accommodation(state: TripState) -> TripState:
    r = state["request"]
    nights = max(1, (r.end_date - r.start_date).days)
    nightly = {
        "hostel": 45,
        "hotel": 140,
        "apartment": 125,
        "resort": 280,
        "any": {"economical": 65, "balanced": 130, "premium": 260}[r.style],
    }[r.accommodation]
    estimate = nightly * nights * max(1, (r.travelers + 1) // 2) * state.get("fx_rate", 1.0)
    opt = TravelOption(
        category="accommodation",
        title=f"{r.accommodation.title()} planning allowance",
        description="Per-room estimate; no availability queried.",
        cost=money(estimate, r),
        source=SourceReference(label="Rule-of-thumb estimate", provenance="estimated"),
        resource_url="https://www.booking.com/",
        resource_label="Search stays on Booking.com",
    )
    return {
        "accommodation_options": [opt],
        "agents": state["agents"]
        + [
            AgentStatus(
                name="Accommodation",
                status="complete",
                detail="Room allowance estimated; no inventory queried.",
                provenance="estimated",
            )
        ],
    }


async def weather(state: TripState) -> TripState:
    rainy = False
    status = "unavailable"
    detail = "Forecast unavailable for these dates or provider currently unavailable."
    if not settings.demo_mode:
        from app.providers import forecast

        request = state["request"]
        try:
            result = await forecast(request.destination, request.start_date, request.end_date)
            if result.provenance == "verified_live":
                rainy = any(
                    day.precipitation_probability is not None
                    and day.precipitation_probability >= 60
                    for day in result.days
                )
                status = "complete"
                detail = f"{len(result.days)} daily forecasts checked with Open-Meteo."
        except Exception:  # noqa: BLE001 - an unavailable forecast must not block planning
            detail = "Forecast provider unavailable."
    return {
        "weather_rainy": rainy,
        "agents": state["agents"]
        + [
            AgentStatus(
                name="Weather",
                status=status,
                detail=detail,
                provenance="verified_live" if status == "complete" else "unavailable",
            )
        ]
    }


def budget(state: TripState) -> TripState:
    r = state["request"]
    days = (r.end_date - r.start_date).days + 1
    people = r.travelers
    trans = state["transportation_options"][0].cost.amount
    stay = state["accommodation_options"][0].cost.amount
    factor = {"economical": 0.75, "balanced": 1.0, "premium": 1.65}[r.style]
    fx_rate = state.get("fx_rate", 1.0)
    food = days * people * 42 * factor * fx_rate
    activities = days * people * 24 * factor * fx_rate
    local = days * people * 12 * factor * fx_rate
    contingency = (trans + stay + food + activities + local) * 0.1
    total = trans + stay + food + activities + local + contingency
    over = total > r.budget
    alternatives = (
        [
            "Try bus or rail where practical",
            "Choose a lower-cost lodging category",
            "Reduce paid activities and set a daily meal allowance",
        ]
        if over
        else []
    )
    result = BudgetBreakdown(
        transportation=money(trans, r),
        accommodation=money(stay, r),
        food=money(food, r),
        activities=money(activities, r),
        local_transport=money(local, r),
        contingency=money(contingency, r),
        total=money(total, r),
        remaining=money(r.budget - total, r),
        over_budget=over,
        alternatives=alternatives,
        exchange_rate=fx_rate,
        exchange_rate_date=state.get("exchange_rate_date"),
        exchange_source=state.get("exchange_source"),
    )
    return {
        "budget": result,
        "agents": state["agents"]
        + [
            AgentStatus(
                name="Budget optimization",
                status="complete",
                detail=f"Deterministic estimate for {people} traveller(s).",
                provenance="estimated",
            )
        ],
    }


async def itinerary(state: TripState) -> TripState:
    r = state["request"]
    count = (r.end_date - r.start_date).days + 1
    plan = [
        DailyPlan(
            day=i + 1,
            date=r.start_date + timedelta(days=i),
            title="Explore at your own pace",
            activities=[
                Activity(
                    title="Flexible destination discovery",
                    description="Choose a nearby area or activity after checking current local information.",
                    category="discovery",
                )
            ],
            meals=["Choose a place that fits dietary needs; verify hours directly."],
        )
        for i in range(count)
    ]
    if not settings.demo_mode and settings.gemini_api_key:
        from app.gemini import generate_itinerary

        plan = await generate_itinerary(r, plan, attractions=state.get("attractions", []))
        detail = "Structured itinerary generated with Gemini. Local facts and opening hours remain unverified."
        provenance = "ai_generated"
    else:
        detail = "Generic editable itinerary scaffold in demonstration mode."
        provenance = "demonstration"
    from app.matching import link_attractions

    return {
        "itinerary": link_attractions(plan, state.get("attractions", [])),
        "agents": state["agents"]
        + [AgentStatus(name="Itinerary", status="complete", detail=detail, provenance=provenance)],
    }


def validate(state: TripState) -> TripState:
    r = state["request"]
    warnings = list(state["warnings"])
    count = (r.end_date - r.start_date).days + 1
    if len(state["itinerary"]) != count:
        warnings.append(
            ValidationWarning(
                code="DAY_COUNT",
                message="Itinerary day count does not match dates.",
                severity="error",
            )
        )
    if state["budget"].over_budget:
        warnings.append(
            ValidationWarning(
                code="OVER_BUDGET",
                message="Planning estimate exceeds budget. Review alternatives.",
                severity="warning",
            )
        )
    if state.get("weather_rainy"):
        warnings.append(
            ValidationWarning(
                code="RAIN_FORECAST",
                message="Rain probability reaches 60% on at least one day. Consider indoor activities.",
                severity="info",
            )
        )
    return {
        "warnings": warnings,
        "agents": state["agents"]
        + [
            AgentStatus(
                name="Validation",
                status="complete",
                detail="Date count and budget arithmetic checked.",
                provenance="estimated",
            )
        ],
    }


from langgraph.graph import END, START, StateGraph

graph = StateGraph(TripState)
for name, fn in [
    ("supervisor", supervisor),
    ("currency", currency_agent),
    ("destination", destination),
    ("transportation", transportation),
    ("accommodation", accommodation),
    ("weather", weather),
    ("budget", budget),
    ("itinerary", itinerary),
    ("validation", validate),
]:
    graph.add_node(name, fn)
graph.add_edge(START, "supervisor")
graph.add_edge("supervisor", "currency")
graph.add_edge("currency", "destination")
graph.add_edge("destination", "transportation")
graph.add_edge("transportation", "accommodation")
graph.add_edge("accommodation", "weather")
graph.add_edge("weather", "budget")
graph.add_edge("budget", "itinerary")
graph.add_edge("itinerary", "validation")
graph.add_edge("validation", END)
workflow = graph.compile()
