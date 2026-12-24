"""Deterministic trip context and explicit pricing availability.

No public source currently supplies a reliable, bookable fare or rate for all
trip inputs. This module therefore calculates trip quantities while leaving
unsupported monetary categories unpriced instead of fabricating allowances.
"""

from dataclasses import dataclass
from math import asin, cos, radians, sin, sqrt

from app.schemas import BudgetAllocation

_COUNTRY_CURRENCY = {"IN": "INR", "US": "USD", "GB": "GBP", "JP": "JPY",
                     "CA": "CAD", "AU": "AUD"}
_EURO_COUNTRIES = {"AT", "BE", "CY", "DE", "EE", "ES", "FI", "FR", "GR", "HR",
                   "IE", "IT", "LT", "LU", "LV", "MT", "NL", "PT", "SI", "SK"}


def currency_for_country(country_code: str | None) -> str | None:
    if country_code in _EURO_COUNTRIES:
        return "EUR"
    return _COUNTRY_CURRENCY.get(country_code or "")


@dataclass(frozen=True)
class TripCostContext:
    distance_km: float | None
    start_date: str
    end_date: str
    days: int
    nights: int
    travelers: int
    rooms: int
    transportation_mode: str
    accommodation_preference: str
    selected_activities: int


def trip_context(request, origin=None, destination=None, itinerary=None) -> TripCostContext:
    """Quantities vary with trip details, without implying market prices."""
    distance = None
    if origin and destination:
        lat1, lat2 = radians(origin.latitude), radians(destination.latitude)
        dlat = lat2 - lat1
        dlon = radians(destination.longitude - origin.longitude)
        a = sin(dlat / 2) ** 2 + cos(lat1) * cos(lat2) * sin(dlon / 2) ** 2
        distance = round(12742 * asin(sqrt(a)), 1)
    return TripCostContext(
        distance_km=distance,
        start_date=request.start_date.isoformat(),
        end_date=request.end_date.isoformat(),
        days=(request.end_date - request.start_date).days + 1,
        nights=max(0, (request.end_date - request.start_date).days),
        travelers=request.travelers,
        rooms=max(1, (request.travelers + 1) // 2),
        transportation_mode=request.transportation,
        accommodation_preference=request.accommodation,
        selected_activities=sum(len(day.activities) for day in (itinerary or [])),
    )


def unpriced_items(request, itinerary=None) -> list[str]:
    return ["Transport fares", "Accommodation rates and availability", "Meals",
            "Local transport fares", "Activity admission prices"]


def budget_allocations(request) -> tuple[list[BudgetAllocation], float]:
    """Split a user budget into actionable targets, never asserting market cost.

    The weights respond to trip length, selected mode, stay type and style. They
    are planning choices the traveller can edit, not destination price data.
    """
    weights = {
        "outbound_transport": 18.0,
        "return_transport": 18.0,
        "accommodation": 22.0 + min(10.0, max(0, (request.end_date-request.start_date).days - 1) * 1.5),
        "food": 16.0,
        "local_transport": 8.0,
        "activities": 10.0,
        "emergency_reserve": 8.0,
    }
    mode = request.transportation
    weights["outbound_transport"] += {"flight": 14, "train": 4, "bus": 1, "car": 5, "any": 5}[mode]
    weights["return_transport"] = weights["outbound_transport"]
    accommodation_shift = {"hostel": -8, "hotel": 0, "apartment": 2, "resort": 10, "any": 0}[request.accommodation]
    weights["accommodation"] += accommodation_shift
    weights["food"] -= accommodation_shift * 0.25
    weights["activities"] -= accommodation_shift * 0.25
    weights["emergency_reserve"] += {"economical": -2, "balanced": 0, "premium": 2}[request.style]
    weights["activities"] += {"economical": -3, "balanced": 0, "premium": 4}[request.style]
    weights["accommodation"] += {"economical": -3, "balanced": 0, "premium": 5}[request.style]
    weights["food"] += min(4, len(request.interests) * 0.4)
    weights["activities"] += min(4, len(request.interests) * 0.6)
    weights = {key: max(1.0, value) for key, value in weights.items()}
    total_weight = sum(weights.values())
    names = {
        "outbound_transport": "Outbound travel spending target",
        "return_transport": "Return travel spending target",
        "accommodation": f"Accommodation target for {max(0, (request.end_date-request.start_date).days)} night(s)",
        "food": f"Food and refreshments target for {request.travelers} traveller(s)",
        "local_transport": "Local transport spending target",
        "activities": "Activities and admission spending target",
        "emergency_reserve": "Protected emergency reserve",
    }
    # Round all but the last row, then absorb rounding into the last so totals
    # reconcile exactly to the entered budget at currency precision.
    allocations = []
    remaining = round(request.budget, 2)
    per_person_remaining = round(request.budget / request.travelers, 2)
    items = list(weights.items())
    for index, (category, weight) in enumerate(items):
        amount = remaining if index == len(items) - 1 else round(request.budget * weight / total_weight, 2)
        remaining = round(remaining - amount, 2)
        per_person = per_person_remaining if index == len(items) - 1 else round(amount / request.travelers, 2)
        per_person_remaining = round(per_person_remaining - per_person, 2)
        share = round(amount / request.budget * 100, 2)
        allocations.append(BudgetAllocation(
            category=category, amount=amount,
            per_traveler=per_person,
            currency=request.currency, share_percent=share,
            basis=f"Suggested allocation only; not a sourced price. {names[category]}.",
        ))
    # Shares may differ from 100 by cents due rounding; keep schema invariant.
    allocations[-1] = allocations[-1].model_copy(update={
        "share_percent": round(100 - sum(a.share_percent for a in allocations[:-1]), 2)
    })
    return allocations, round(request.budget, 2)
