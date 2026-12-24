"""Deterministic checks and practical advice for trip drafts."""

import asyncio
import re
from datetime import time
from itertools import pairwise, permutations
from math import asin, cos, radians, sin, sqrt

from app.schemas import DailyPlan, RouteOptimization, TripRequest


def prepare_itinerary(days: list[DailyPlan], request: TripRequest, requested_day: int | None = None) -> list[DailyPlan]:
    """Avoid assigning fixed activities to unknown arrival/departure windows."""
    expected = (request.end_date - request.start_date).days + 1
    if len(days) != (1 if requested_day else expected):
        raise ValueError("Itinerary day count did not match requested dates")
    prepared = []
    for index, day in enumerate(days):
        day_number = requested_day or day.day
        is_arrival = day_number == 1
        is_departure = day_number == expected
        notes = list(day.notes)
        if expected == 1:
            notes.append("Arrival and departure times are unconfirmed. Keep plans flexible and allow time for transfers.")
        else:
            if is_arrival:
                notes.append("Arrival time and transfer are unconfirmed. Keep plans flexible and allow time to reach your stay and check in if reserved.")
            if is_departure:
                notes.append("Departure time and transfer are unconfirmed. Allow time to check out if applicable and reach your onward transport.")
        activities = day.activities
        activities = [activity.model_copy(update={"description": re.sub(
            r"\b(?:the|your) (?:booked|reserved|confirmed) (hotel|hostel|room|stay|accommodation)\b",
            r"a \1, if reserved", activity.description, flags=re.IGNORECASE,
        )}) for activity in activities]
        if is_arrival or is_departure:
            activities = [activity.model_copy(update={"start_time": None}) for activity in activities]
        else:
            # If AI leaves an interior day wholly untimed, provide visibly
            # suggested local-time windows with room for meal/rest gaps. These
            # are itinerary planning targets, never opening hours or schedules.
            if activities and all(activity.start_time is None for activity in activities):
                slots_by_pace = {
                    "relaxed": (time(10, 0), time(14, 0), time(17, 0), time(19, 0)),
                    "balanced": (time(9, 0), time(13, 30), time(16, 30), time(19, 0)),
                    "active": (time(8, 0), time(10, 30), time(13, 30), time(16, 0)),
                }
                slots = slots_by_pace[request.pace]
                activities = [activity.model_copy(update={"start_time": slots[index]})
                              for index, activity in enumerate(activities[:4])] + activities[4:]
            previous_end = None
            total_minutes = 0
            for activity in activities:
                total_minutes += activity.duration_minutes or 0
                if activity.start_time:
                    start = activity.start_time.hour * 60 + activity.start_time.minute
                    end = start + (activity.duration_minutes or 0)
                    if start < 7 * 60 or end > 22 * 60:
                        raise ValueError("Timed activities must fit within a practical 07:00–22:00 day")
                    if previous_end is not None and start < previous_end:
                        raise ValueError("Itinerary contains overlapping timed activities")
                    previous_end = end
            if total_minutes > 12 * 60:
                raise ValueError("Itinerary schedules more than twelve activity hours in one day")
        prepared.append(day.model_copy(update={"activities": activities, "notes": list(dict.fromkeys(notes))}))
    return prepared


async def optimize_flexible_routes(days: list[DailyPlan], request: TripRequest, attractions,
                                   requested_day: int | None = None) -> list[DailyPlan]:
    """Reorder only unconstrained, unique, sourced interior-day stops when OSRM proves a material gain."""
    if len(days) != (request.end_date - request.start_date).days + 1:
        return days
    if request.end_date == request.start_date:
        return days
    by_id = {place.id: place for place in attractions if place.id}
    indexed = list(enumerate(days))
    if requested_day:
        indexed = [(index, day) for index, day in indexed if day.day == requested_day]
    eligible = []
    trip_day_count = (request.end_date - request.start_date).days + 1
    for index, day in indexed:
        if day.day in {1, trip_day_count} or len(day.activities) < 3 or len(day.activities) > 8:
            continue
        meal_or_rest = re.compile(r"\b(?:breakfast|brunch|lunch|dinner|meal|rest|break)\b", re.IGNORECASE)
        if any(activity.category.casefold() in {"meal", "rest", "break"}
               or meal_or_rest.search(activity.title) for activity in day.activities):
            continue
        ids = [activity.attraction_id for activity in day.activities]
        if any(activity.fixed_order or activity.time_sensitive for activity in day.activities):
            continue
        if any(not place_id or place_id not in by_id for place_id in ids) or len(set(ids)) != len(ids):
            continue
        places = [by_id[place_id] for place_id in ids]
        if len({(place.latitude, place.longitude) for place in places}) != len(places):
            continue
        eligible.append((index, day, places))
    if not eligible:
        return days

    from app.providers import RouteRequest, driving_distance_matrix

    semaphore = asyncio.Semaphore(3)

    async def optimize_one(index, day, places):
        async with semaphore:
            try:
                matrix = await driving_distance_matrix(RouteRequest(
                    coordinates=[(place.latitude, place.longitude) for place in places]
                ))
            except Exception:  # noqa: BLE001 - unavailable routing preserves the original order
                return index, day
        size = len(places)
        if (len(matrix.distances) != size or len(matrix.durations) != size
                or any(len(row) != size for row in matrix.distances + matrix.durations)):
            return index, day
        def totals(order):
            legs = list(pairwise(order))
            distances = [matrix.distances[a][b] for a, b in legs]
            durations = [matrix.durations[a][b] for a, b in legs]
            if any(value is None for value in distances + durations):
                return None
            return sum(distances), sum(durations)
        original_order = tuple(range(size))
        original = totals(original_order)
        if original is None:
            return index, day
        best_order, best = original_order, original
        for order in permutations(range(size)):
            candidate = totals(order)
            if candidate is not None and candidate[0] < best[0]:
                best_order, best = order, candidate
        minimum_gain = max(0.5, original[0] * 0.03)
        if original[0] - best[0] < minimum_gain or best[1] > original[1] * 1.05:
            return index, day
        activities = [day.activities[position].model_copy(update={"start_time": None}) for position in best_order]
        optimized = day.model_copy(update={
            "activities": activities,
            "route_optimization": RouteOptimization(
                method="osrm_driving_matrix", original_distance_km=round(original[0], 2),
                optimized_distance_km=round(best[0], 2), original_duration_minutes=round(original[1], 1),
                optimized_duration_minutes=round(best[1], 1), source=matrix.source,
            ),
        })
        return index, prepare_itinerary([optimized], request, day.day)[0]

    optimized_days = await asyncio.gather(*(optimize_one(*item) for item in eligible))
    result = list(days)
    for index, day in optimized_days:
        result[index] = day
    return result


def packing_recommendations(
    request: TripRequest,
    forecast=None,
    origin_location=None,
    destination_location=None,
    itinerary=None,
) -> list[str]:
    """Offer practical prompts; weather-specific items require forecast data."""
    days = (request.end_date - request.start_date).days + 1
    domestic = bool(
        origin_location
        and destination_location
        and origin_location.country_code
        and origin_location.country_code == destination_location.country_code
    )
    items = [
        (
            "Carry a valid government photo ID and your booking or ticket details for domestic travel."
            if domestic
            else "Check passport, visa, entry-document and local transport requirements for your route."
        ),
        "Bring regular medication and keep essential documents accessible.",
        f"Plan clothing for {days} travel day{'s' if days != 1 else ''} in {request.destination}.",
    ]
    if request.transportation == "flight":
        items.append("Pack liquids and essentials within your airline's cabin and checked baggage rules.")
    elif request.transportation in {"train", "bus"}:
        items.append("Keep a compact daypack, water bottle, and offline tickets handy for boarding.")
    elif request.transportation == "car":
        items.append("Keep your driving licence, vehicle documents, and offline maps accessible.")
    else:
        items.append("Check your carrier's baggage rules and bring chargers for your devices.")

    if request.accommodation == "hostel" and days > 1:
        items.append("Pack a small padlock, quick-dry towel, and earplugs for hostel stays.")

    interests = set(request.interests)
    has_outdoor = bool(interests.intersection({"outdoors", "nature", "walking", "hiking"})) or any(
        activity.indoor is False for day in (itinerary or []) for activity in day.activities
    )
    has_cultural = bool(interests.intersection({"culture", "history", "art"})) or any(
        activity.indoor is True for day in (itinerary or []) for activity in day.activities
    )
    if has_outdoor:
        items.append("Pack comfortable footwear and sun protection for outdoor time.")
    if has_cultural:
        items.append("Include comfortable layers for museums, heritage sites, and indoor venues.")

    if forecast and getattr(forecast, "days", None):
        if any(day.precipitation_probability is not None and day.precipitation_probability >= 50
               for day in forecast.days):
            items.append("Pack a compact rain layer or umbrella for forecast rain.")
        if any(day.min_c is not None and day.min_c < 10 for day in forecast.days):
            items.append("Pack a warm layer for the forecast low temperatures.")
        if any(day.max_c is not None and day.max_c >= 30 for day in forecast.days):
            items.append("Pack sun protection and breathable clothing for forecast heat.")
    else:
        items.append("Forecast is unavailable for these dates; check local weather closer to departure before finalizing layers.")
    return items


def rank_discovered_stays(stays, request: TripRequest, itinerary, attractions):
    """Rank mapped properties by preference category and sourced itinerary proximity."""
    places = {place.id: place for place in attractions if place.id}
    planned = [places[activity.attraction_id] for day in itinerary for activity in day.activities
               if activity.attraction_id in places]

    def distance(a_lat, a_lon, b_lat, b_lon):
        lat1, lat2 = radians(a_lat), radians(b_lat)
        dlat, dlon = lat2 - lat1, radians(b_lon - a_lon)
        h = sin(dlat / 2) ** 2 + cos(lat1) * cos(lat2) * sin(dlon / 2) ** 2
        return 12742 * asin(sqrt(h))

    preferred = {"hotel": "hotel", "hostel": "hostel", "apartment": "guest_house",
                 "resort": "hotel", "any": None}.get(request.accommodation)
    ranked = []
    for index, stay in enumerate(stays):
        nearest = min(planned, key=lambda place: distance(stay.latitude, stay.longitude, place.latitude, place.longitude), default=None)
        km = distance(stay.latitude, stay.longitude, nearest.latitude, nearest.longitude) if nearest else None
        category_penalty = 0 if not preferred or stay.category == preferred else 1
        ranked.append((category_penalty, km if km is not None else float("inf"), index,
                       stay.model_copy(update={"nearest_plan_place": nearest.name if nearest else None,
                                               "distance_to_plan_km": round(km, 1) if km is not None else None})))
    return [item[3] for item in sorted(ranked, key=lambda item: item[:3])]
