"""Typed LangGraph planner with deterministic estimates and explicit provenance."""

import asyncio
import re
import unicodedata
from datetime import date, timedelta
from typing import TypedDict

from fastapi import HTTPException

from app.planning_costs import budget_allocations, currency_for_country, trip_context
from app.providers import GeoLocation, WeatherResult
from app.schemas import (
    AgentStatus,
    Attraction,
    BudgetBreakdown,
    CostEstimate,
    DailyPlan,
    DiscoveredStay,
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
    discovered_stays: list[DiscoveredStay]
    weather_rainy: bool
    origin_location: GeoLocation | None
    destination_location: GeoLocation | None
    weather: WeatherResult | None


def profile_for(state: TripState):
    return trip_context(state["request"], state.get("origin_location"), state.get("destination_location"), state.get("itinerary"))


def supervisor(state: TripState) -> TripState:
    r = state["request"]
    days = (r.end_date - r.start_date).days + 1
    return {
        "summary": f"{days} days in {r.destination}",
        "mode": "gemini",
        "agents": [
            AgentStatus(
                name="Supervisor",
                status="complete",
                detail="Requirements normalized",
                provenance="estimated",
            )
        ],
        "warnings": [
            ValidationWarning(
                code="UNVERIFIED_BOOKING_DATA",
                message="Prices, availability and opening hours are not live verified. Forecasts and place research are labeled separately when available.",
                severity="info",
            ),
            ValidationWarning(
                code="ESTIMATE_ASSUMPTIONS",
                message="The budget is incomplete because reliable fares, room rates, meal, local transport and activity prices are unavailable.",
                severity="warning",
            ),
        ],
    }


async def resolve_locations(state: TripState) -> TripState:
    from app.providers import geocode_city

    request = state["request"]
    def normalized(value: str) -> str:
        value = unicodedata.normalize("NFKD", value).casefold()
        value = "".join(c for c in value if not unicodedata.combining(c))
        return " ".join(re.findall(r"[^\W_]+", value, flags=re.UNICODE))

    async def resolve(text, selected):
        if selected is not None:
            label = ", ".join(part for part in (selected.name, selected.admin1, selected.country) if part)
            valid_photon = (selected.id and selected.id.startswith("osm:")
                            and selected.source.label == "OpenStreetMap via Photon")
            valid_open_meteo = (selected.id and selected.id.startswith("geonames:")
                                and selected.source.label == "Open-Meteo Geocoding API")
            valid = ((valid_photon or valid_open_meteo)
                     and selected.source.provenance == "verified_live")
            if not valid or normalized(label) != normalized(text):
                from fastapi import HTTPException
                raise HTTPException(status_code=422, detail="Selected location is invalid or no longer matches the form. Choose a location suggestion again.")
            return selected
        return await geocode_city(text)

    origin, destination_location = await asyncio.gather(
        resolve(request.origin, request.origin_location),
        resolve(request.destination, request.destination_location),
    )
    return {"origin_location": origin, "destination_location": destination_location,
            "sources": [origin.source, destination_location.source],
            "agents": state["agents"] + [AgentStatus(
                name="Location validation", status="complete",
                detail=f"Resolved {origin.name}, {origin.country} → {destination_location.name}, {destination_location.country}.",
                provenance="verified_live")]}


async def destination(state: TripState) -> TripState:
    attractions: list[Attraction] = []
    stays: list[DiscoveredStay] = []
    source = None
    from app.providers import research_destination

    try:
        research = await research_destination(state["request"].destination,
                                              state["destination_location"])
        attractions = research.attractions
        source = research.source
    except Exception:  # noqa: BLE001 - provider failure must not reveal internals or block planning
        attractions = []
    from app.providers import discover_stays

    try:
        stays = await discover_stays(state["destination_location"])
    except Exception:  # noqa: BLE001 - optional property discovery must not block planning
        stays = []
    return {
        "attractions": attractions,
        "discovered_stays": stays,
        "sources": state.get("sources", []) + ([source] if source else []),
        "agents": state["agents"]
        + [
            AgentStatus(
                name="Destination research",
                status="partial" if attractions and not stays else ("complete" if attractions and stays else "unavailable"),
                detail=(
                    f"{len(attractions)} sourced nearby places and {len(stays)} mapped stays found; prices and availability unknown."
                    if attractions else "Nearby destination pages unavailable."
                ),
                provenance="verified_live" if attractions else "unavailable",
            )
        ],
    }


async def currency_agent(state: TripState) -> TripState:
    r = state["request"]
    destination = state.get("destination_location")
    base = currency_for_country(destination.country_code if destination else None)
    if base is None:
        rate = None
        rate_date = None
        source = SourceReference(label="Destination currency not mapped by supported reference data", provenance="unavailable")
        detail = "No destination currency assumption or FX conversion was made."
        provenance = "unavailable"
    elif r.currency == base:
        rate = 1.0
        rate_date = None
        source = SourceReference(label=f"{base} identity conversion", provenance="estimated")
        detail = f"Destination currency is {base}; identity conversion."
        provenance = "estimated"
    else:
        from app.providers import convert_currency

        converted = await convert_currency(1.0, base, r.currency)
        rate = converted.rate
        rate_date = converted.rate_date
        source = converted.source
        detail = f"Reference conversion from {base} to {r.currency}."
        provenance = "verified_live"
    return {
        "fx_rate": rate,
        "exchange_rate_date": rate_date,
        "exchange_source": source,
        "sources": state.get("sources", []) + [source],
        "agents": state["agents"]
        + [
            AgentStatus(
                name="Currency conversion",
                status="complete" if base else "unavailable",
                detail=detail,
                provenance=provenance,
            )
        ],
    }


def transportation(state: TripState) -> TripState:
    r = state["request"]
    context = profile_for(state)
    mode = r.transportation if r.transportation != "any" else "unspecified mode"
    distance = f" Straight-line coordinate distance is {context.distance_km} km; it is not a road distance or bus journey duration." if context.distance_km is not None else " City-to-city distance is unavailable."
    opt = TravelOption(
        category="transportation",
        title=f"Round-trip {mode} fare unavailable",
        description=f"{context.start_date} to {context.end_date}; {context.travelers} traveller(s).{distance} No applicable fare quote is available.",
        cost=CostEstimate(amount=None, currency=r.currency, provenance="unavailable"),
        source=SourceReference(label="No fare source available", provenance="unavailable"),
        resource_url="https://www.rome2rio.com/",
        resource_label="Compare routes on Rome2Rio",
    )
    return {
        "transportation_options": [opt],
        "agents": state["agents"]
        + [
            AgentStatus(
                name="Transportation",
                status="unavailable",
                detail=f"No verified fare quote for {context.transportation_mode}; route distance and schedules are not confirmed.",
                provenance="unavailable",
            )
        ],
    }


def accommodation(state: TripState) -> TripState:
    r = state["request"]
    context = profile_for(state)
    kind = r.accommodation
    opt = TravelOption(
        category="accommodation",
        title=f"{kind.title()} rate unavailable",
        description=(f"Search {kind} stays near the linked itinerary places or your arrival transport area for {context.nights} night(s). "
                     f"Plan provisionally for {context.rooms} room(s), assuming up to two travellers per room; confirm the property's capacity, check-in/out terms, rate and availability."),
        cost=CostEstimate(amount=None, currency=r.currency, provenance="unavailable"),
        source=SourceReference(label="No rate source available", provenance="unavailable"),
        resource_url="https://www.booking.com/",
        resource_label="Search stays on Booking.com",
    )
    return {
        "accommodation_options": [opt],
        "agents": state["agents"]
        + [
            AgentStatus(
                name="Accommodation",
                status="unavailable",
                detail=f"No verified rate for {context.nights} night(s) and {context.accommodation_preference} preference.",
                provenance="unavailable",
            )
        ],
    }


async def weather(state: TripState) -> TripState:
    rainy = False
    result = None
    status = "unavailable"
    detail = "Forecast unavailable for these dates or provider currently unavailable."
    from app.providers import forecast

    request = state["request"]
    try:
        result = await forecast(request.destination, request.start_date, request.end_date,
                                state["destination_location"])
        if result.provenance == "verified_live":
            rainy = any(
                day.precipitation_probability is not None
                and day.precipitation_probability >= 60
                for day in result.days
            )
            status = "complete" if len(result.days) == (request.end_date - request.start_date).days + 1 else "partial"
            detail = f"{len(result.days)} daily forecasts checked with Open-Meteo."
    except Exception:  # noqa: BLE001 - an unavailable forecast must not block planning
        detail = "Forecast provider unavailable."
    return {
        "weather": result if status in {"complete", "partial"} else None,
        "weather_rainy": rainy,
        "agents": state["agents"]
        + [
            AgentStatus(
                name="Weather",
                status=status,
                detail=detail,
                provenance="verified_live" if status in {"complete", "partial"} else "unavailable",
            )
        ]
    }


def budget(state: TripState) -> TripState:
    r = state["request"]
    allocations, allocation_total = budget_allocations(r)
    parts = ("transportation", "accommodation", "food", "activities", "local_transport")
    costs = {
        name: CostEstimate(amount=r.expense_quotes[name], currency=r.currency,
                           provenance="estimated", source=SourceReference(
                               label="User-entered planning quote", provenance="estimated"))
        if name in r.expense_quotes else (
            CostEstimate(amount=0, currency=r.currency, provenance="inapplicable",
                         source=SourceReference(label="Marked inapplicable by traveller", provenance="inapplicable"))
            if name in r.inapplicable_expenses else
            CostEstimate(amount=None, currency=r.currency, provenance="unavailable")
        )
        for name in parts
    }
    missing = [name for name in parts if name not in r.expense_quotes and name not in r.inapplicable_expenses]
    contingency_pct = {"economical": 0.05, "balanced": 0.10, "premium": 0.15}[r.style]
    eligible = sum(r.expense_quotes.get(name, 0) for name in parts)
    # A reserve can be shown against known quotes even while other categories
    # remain unknown. It is never added back into the user-entered subtotal.
    contingency = round(eligible * contingency_pct, 2) if r.expense_quotes or not missing else None
    if contingency is not None:
        costs["contingency"] = CostEstimate(amount=contingency, currency=r.currency, provenance="estimated",
                                             source=SourceReference(label=f"{r.style.title()} planning reserve ({contingency_pct:.0%} of {'known quotes' if missing else 'entered expenses'}; {'partial' if missing else 'complete'} base)", provenance="estimated"))
    else:
        costs["contingency"] = CostEstimate(amount=None, currency=r.currency, provenance="unavailable")
    subtotal = round(sum(r.expense_quotes.get(name, 0) for name in parts), 2)
    complete = not missing
    unknown_labels = {"transportation":"Transport fares", "accommodation":"Accommodation rates and availability", "food":"Meals", "activities":"Activity admission prices", "local_transport":"Local transport fares"}
    unknown = [unknown_labels[name] for name in missing]
    estimated_total = round(subtotal + (contingency or 0), 2)
    total = CostEstimate(amount=estimated_total if complete else None, currency=r.currency,
                         provenance="estimated" if complete else "unavailable",
                         source=SourceReference(label="Entered expense quotes plus calculated contingency", provenance="estimated") if complete else None)
    remaining_amount = max(0, r.budget - (estimated_total if complete else subtotal))
    remaining = CostEstimate(amount=round(remaining_amount, 2), currency=r.currency,
                             provenance="estimated", source=SourceReference(label="Budget less known quotes; unallocated, not confirmed remaining funds", provenance="estimated")) if r.expense_quotes or r.inapplicable_expenses else CostEstimate(amount=None, currency=r.currency, provenance="unavailable")
    alternatives = [
        f"Keep outbound and return travel within the separate {r.currency} spending targets; compare the selected {r.transportation} mode with alternatives before booking.",
        f"Use the accommodation target for {max(0, (r.end_date-r.start_date).days)} night(s) and {max(1, (r.travelers+1)//2)} planning room(s); check the exact stay price and availability before committing.",
        "Group nearby itinerary stops into the same day to reduce backtracking and local travel; these targets do not represent quoted fares.",
        "Protect the emergency reserve and check actual meal and activity prices before treating the trip as affordable.",
    ]
    result = BudgetBreakdown(
        **costs, total=total, remaining=remaining,
        shortfall=CostEstimate(amount=round(max(0, (estimated_total if complete else subtotal)-r.budget),2),currency=r.currency,provenance="estimated",source=SourceReference(label="Known expenses and applicable reserve exceed user budget; minimum shortfall",provenance="estimated")) if (estimated_total if complete else subtotal) > r.budget else None,
        utilization_percent=round(estimated_total/r.budget*100,1) if complete else None,
        per_traveler=CostEstimate(amount=round(estimated_total/r.travelers,2),currency=r.currency,provenance="estimated",source=SourceReference(label="Entered quote subtotal plus planning reserve per traveller",provenance="estimated")) if complete else None,
        daily_estimate=CostEstimate(amount=round(estimated_total/profile_for(state).days,2),currency=r.currency,provenance="estimated",source=SourceReference(label="Entered quote subtotal plus planning reserve per day",provenance="estimated")) if complete else None,
        over_budget=estimated_total > r.budget if complete else None,
        pricing_complete=complete, known_subtotal=CostEstimate(amount=subtotal,currency=r.currency,provenance="estimated",source=SourceReference(label="Sum of entered quotes; excludes unknown categories",provenance="estimated")),
        unpriced_items=unknown,
        alternatives=alternatives,
        exchange_rate=state.get("fx_rate"),
        exchange_rate_date=state.get("exchange_rate_date"),
        exchange_source=state.get("exchange_source"),
        allocations=allocations,
        allocation_total=allocation_total,
    )
    return {
        "budget": result,
        "agents": state["agents"]
        + [
            AgentStatus(
                name="Budget optimization",
                status="complete" if complete else ("partial" if r.expense_quotes else "unavailable"),
                detail=f"Budget incomplete. No supported prices for {', '.join(unknown)}.",
                provenance="unavailable",
            )
        ],
    }


async def itinerary(state: TripState) -> TripState:
    r = state["request"]
    if not settings.gemini_api_key:
        raise HTTPException(status_code=503, detail="AI itinerary generation is not configured.")
    count = (r.end_date - r.start_date).days + 1
    plan = [
        DailyPlan(
            day=i + 1,
            date=r.start_date + timedelta(days=i),
            title="Day awaiting AI planning",
        )
        for i in range(count)
    ]
    from app.gemini import generate_itinerary
    plan = await generate_itinerary(
        r, plan, attractions=state.get("attractions", []),
        destination_location=state.get("destination_location"),
        budget=state["budget"], weather=state.get("weather"),
        origin_location=state.get("origin_location"),
        distance_km=profile_for(state).distance_km,
    )
    detail = "Structured itinerary generated with Gemini. Local facts and opening hours remain unverified."
    from app.matching import link_attractions
    from app.trip_advice import optimize_flexible_routes

    linked = link_attractions(plan, state.get("attractions", []))
    planned = await optimize_flexible_routes(linked, r, state.get("attractions", []))
    optimized_count = sum(day.route_optimization is not None for day in planned)
    if optimized_count:
        detail += f" OSRM road-distance ordering adjusted {optimized_count} flexible day(s); suggested times were recalculated."
    return {
        "itinerary": planned,
        "agents": state["agents"]
        + [AgentStatus(name="Itinerary", status="partial", detail=detail, provenance="ai_generated")],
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
    context = profile_for(state)
    if context.distance_km is not None and (
        (count == 1 and context.distance_km > 250)
        or (r.transportation != "flight" and context.distance_km / max(1, count) > 500)
    ):
        warnings.append(
            ValidationWarning(
                code="TIGHT_TRAVEL_SCHEDULE",
                message="Long travel distance relative to trip duration may leave limited sightseeing time.",
                severity="warning",
            )
        )
    from app.trip_advice import rank_discovered_stays

    ranked_stays = rank_discovered_stays(
        state.get("discovered_stays", []), r, state.get("itinerary", []), state.get("attractions", [])
    )
    return {
        "warnings": warnings,
        "discovered_stays": ranked_stays,
        "agents": state["agents"]
        + [
            AgentStatus(
                name="Validation",
                status="complete",
                detail="Date count and available planning constraints checked; prices remain unavailable.",
                provenance="estimated",
            )
        ],
    }


from langgraph.graph import END, START, StateGraph

graph = StateGraph(TripState)
for name, fn in [
    ("supervisor", supervisor),
    ("resolve", resolve_locations),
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
graph.add_edge("supervisor", "resolve")
graph.add_edge("resolve", "currency")
graph.add_edge("currency", "destination")
graph.add_edge("destination", "transportation")
graph.add_edge("transportation", "accommodation")
graph.add_edge("accommodation", "weather")
graph.add_edge("weather", "budget")
graph.add_edge("budget", "itinerary")
graph.add_edge("itinerary", "validation")
graph.add_edge("validation", END)
workflow = graph.compile()
