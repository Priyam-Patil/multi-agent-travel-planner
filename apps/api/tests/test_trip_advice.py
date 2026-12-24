from datetime import date, time, timedelta

import pytest

from app.providers import GeoLocation, RouteMatrix, WeatherDay, WeatherResult
from app.schemas import (
    Activity,
    Attraction,
    DailyPlan,
    DiscoveredStay,
    SourceReference,
    TripRequest,
)
from app.trip_advice import (
    optimize_flexible_routes,
    packing_recommendations,
    prepare_itinerary,
    rank_discovered_stays,
)


def trip(start: date, end: date) -> TripRequest:
    return TripRequest(origin="Mumbai", destination="Goa", start_date=start, end_date=end,
                       budget=30000, currency="INR", interests=["outdoors"])


def test_travel_days_are_unscheduled_and_note_unknown_hotel_and_transfer_timing():
    start = date.today() + timedelta(days=3)
    request = trip(start, start + timedelta(days=2))
    days = [DailyPlan(day=i + 1, date=start + timedelta(days=i), title=f"Day {i + 1}",
                      activities=[Activity(title="Walk", start_time=time(10))]) for i in range(3)]
    prepared = prepare_itinerary(days, request)
    assert prepared[0].activities[0].start_time is None
    assert prepared[-1].activities[0].start_time is None
    assert "check in" in prepared[0].notes[-1]
    assert "check out" in prepared[-1].notes[-1]
    assert prepared[1].activities[0].start_time == time(10)


def test_same_day_trip_is_both_arrival_and_departure_with_no_scheduled_times():
    today = date.today() + timedelta(days=1)
    day = DailyPlan(day=1, date=today, title="Day trip",
                    activities=[Activity(title="Visit", start_time=time(11))])
    prepared = prepare_itinerary([day], trip(today, today))[0]
    assert prepared.activities[0].start_time is None
    assert any("transfers" in note for note in prepared.notes)
    assert not any("check in" in note or "check out" in note for note in prepared.notes)


def test_untimed_interior_day_gets_suggested_windows_with_breaks():
    start = date.today() + timedelta(days=5)
    request = trip(start, start + timedelta(days=2))
    days = [DailyPlan(day=1, date=start, title="Arrival"),
            DailyPlan(day=2, date=start + timedelta(days=1), title="Places", activities=[
                Activity(title="Morning visit"), Activity(title="Afternoon visit"),
                Activity(title="Evening walk"),
            ]),
            DailyPlan(day=3, date=start + timedelta(days=2), title="Departure")]
    prepared = prepare_itinerary(days, request)
    assert [a.start_time for a in prepared[1].activities] == [time(9), time(13, 30), time(16, 30)]
    assert prepared[0].activities == [] and prepared[2].activities == []


def test_stays_rank_by_requested_type_then_linked_itinerary_proximity():
    request = trip(date.today() + timedelta(days=3), date.today() + timedelta(days=5))
    request.accommodation = "hotel"
    places = [Attraction(id="p1", name="Museum", latitude=10, longitude=10,
                         source=SourceReference(label="Fixture", provenance="verified_live"))]
    day = DailyPlan(day=1, date=request.start_date, title="Visit",
                    activities=[Activity(title="Museum visit", attraction_id="p1")])
    def stay(name, category, latitude):
        return DiscoveredStay(id=name, name=name, category=category, latitude=latitude,
                              longitude=10, source=SourceReference(label="Fixture", provenance="verified_live"))
    ranked = rank_discovered_stays([stay("Near guest house", "guest_house", 10.001),
                                    stay("Far hotel", "hotel", 11),
                                    stay("Near hotel", "hotel", 10.01)], request, [day], places)
    assert [item.name for item in ranked] == ["Near hotel", "Far hotel", "Near guest house"]
    assert ranked[0].nearest_plan_place == "Museum"
    assert ranked[0].distance_to_plan_km is not None


@pytest.mark.asyncio
async def test_flexible_route_reorders_only_after_measured_road_gain_and_retimes(monkeypatch):
    from app import providers
    start = date.today() + timedelta(days=20)
    request = trip(start, start + timedelta(days=3))
    places = [Attraction(id=key, name=key, latitude=10 + index / 10, longitude=20,
                         source=SourceReference(label="OSM fixture", provenance="verified_live"))
              for index, key in enumerate(("a", "b", "c"))]
    day = DailyPlan(day=2, date=start + timedelta(days=1), title="Flexible visits", activities=[
        Activity(title=place.name, attraction_id=place.id, start_time=time(9 + index))
        for index, place in enumerate(places)
    ])
    base = [DailyPlan(day=1, date=start, title="Arrival"), day,
            DailyPlan(day=3, date=start + timedelta(days=2), title="Open day"),
            DailyPlan(day=4, date=start + timedelta(days=3), title="Departure")]
    distances = [[0, 20, 8], [20, 0, 30], [30, 8, 0]]
    durations = [[0, 40, 16], [40, 0, 60], [60, 16, 0]]
    async def matrix(_request):
        return RouteMatrix(distances=distances, durations=durations,
                           source=SourceReference(label="OSRM fixture", url="https://project-osrm.org/", provenance="verified_live"))
    monkeypatch.setattr(providers, "driving_distance_matrix", matrix)
    optimized = await optimize_flexible_routes(base, request, places)
    assert [activity.attraction_id for activity in optimized[1].activities] == ["a", "c", "b"]
    assert optimized[1].route_optimization.original_distance_km == 50
    assert optimized[1].route_optimization.optimized_distance_km == 16
    assert [activity.start_time for activity in optimized[1].activities] == [time(9), time(13, 30), time(16, 30)]
    assert [activity.title for activity in optimized[3].activities] == []


@pytest.mark.asyncio
@pytest.mark.parametrize("flags,repeated", [({"fixed_order": True}, False), ({"time_sensitive": True}, False), ({}, True)])
async def test_route_optimizer_preserves_constrained_or_repeated_stops(monkeypatch, flags, repeated):
    from app import providers
    start = date.today() + timedelta(days=10)
    request = trip(start, start + timedelta(days=3))
    places = [Attraction(id=f"p{i}", name=f"P{i}", latitude=10+i, longitude=20,
                         source=SourceReference(label="fixture", provenance="verified_live")) for i in range(3)]
    ids = ["p0", "p1", "p0" if repeated else "p2"]
    day = DailyPlan(day=2, date=start + timedelta(days=1), title="Visits", activities=[
        Activity(title=key, attraction_id=key, **(flags if i == 1 else {})) for i, key in enumerate(ids)
    ])
    days = [DailyPlan(day=1, date=start, title="Arrive"), day,
            DailyPlan(day=3, date=start + timedelta(days=2), title="Open"),
            DailyPlan(day=4, date=start + timedelta(days=3), title="Leave")]
    async def matrix(_request):
        raise AssertionError("constrained stops must not call routing for reordering")
    monkeypatch.setattr(providers, "driving_distance_matrix", matrix)
    result = await optimize_flexible_routes(days, request, places)
    assert [a.attraction_id for a in result[1].activities] == ids
    assert result[1].route_optimization is None


def test_unverified_booking_is_not_stated_as_a_fact():
    start = date.today() + timedelta(days=4)
    request = trip(start, start + timedelta(days=2))
    days = [DailyPlan(day=i + 1, date=start + timedelta(days=i), title="Travel",
                      activities=[Activity(title="Arrival", description="Check in at the booked hostel.")])
            for i in range(3)]
    prepared = prepare_itinerary(days, request)
    assert "booked hostel" not in prepared[0].activities[0].description
    assert "if reserved" in prepared[0].activities[0].description


def test_middle_day_overlap_or_excessive_schedule_is_rejected():
    start = date.today() + timedelta(days=4)
    request = trip(start, start + timedelta(days=2))
    bad = [DailyPlan(day=1, date=start, title="Arrival"),
           DailyPlan(day=2, date=start + timedelta(days=1), title="Busy", activities=[
               Activity(title="First", start_time=time(10), duration_minutes=120),
               Activity(title="Second", start_time=time(11), duration_minutes=120),
           ]),
           DailyPlan(day=3, date=start + timedelta(days=2), title="Departure")]
    with pytest.raises(ValueError, match="overlapping"):
        prepare_itinerary(bad, request)


def test_packing_advice_responds_to_duration_interests_and_verified_weather():
    start = date.today() + timedelta(days=5)
    request = trip(start, start + timedelta(days=3))
    forecast = WeatherResult(location=GeoLocation(name="Goa", country="India", country_code="IN",
        latitude=15.5, longitude=73.8, source=SourceReference(label="Test", provenance="verified_live")), days=[WeatherDay(
        date=start, min_c=8, max_c=32, precipitation_probability=70, condition="rain")],
        status="forecast_available", provenance="verified_live",
        source=SourceReference(label="Open-Meteo", provenance="verified_live"))
    items = packing_recommendations(request, forecast)
    assert any("4 travel days" in item for item in items)
    assert any("footwear" in item for item in items)
    assert any("rain layer" in item for item in items)
    assert any("warm layer" in item for item in items)
    assert any("heat" in item for item in items)
    assert packing_recommendations(request, None) == packing_recommendations(request, None)


def test_packing_advice_distinguishes_domestic_international_and_transport_modes():
    start = date.today() + timedelta(days=5)
    india_origin = GeoLocation(
        name="Mumbai", country="India", country_code="IN", latitude=19.08, longitude=72.88,
        source=SourceReference(label="Test", provenance="verified_live"),
    )
    india_dest = GeoLocation(
        name="Goa", country="India", country_code="IN", latitude=15.5, longitude=73.83,
        source=SourceReference(label="Test", provenance="verified_live"),
    )
    japan_dest = GeoLocation(
        name="Tokyo", country="Japan", country_code="JP", latitude=35.68, longitude=139.76,
        source=SourceReference(label="Test", provenance="verified_live"),
    )
    domestic_req = TripRequest(
        origin="Mumbai", destination="Goa", start_date=start, end_date=start + timedelta(days=2),
        budget=20000, currency="INR", transportation="train", accommodation="hostel",
        interests=["culture"],
    )
    domestic_items = packing_recommendations(
        domestic_req, None, origin_location=india_origin, destination_location=india_dest
    )
    assert any("domestic travel" in item for item in domestic_items)
    assert any("offline tickets" in item for item in domestic_items)
    assert any("padlock" in item for item in domestic_items)
    assert any("Forecast is unavailable" in item for item in domestic_items)

    intl_req = TripRequest(
        origin="Mumbai", destination="Tokyo", start_date=start, end_date=start + timedelta(days=4),
        budget=150000, currency="INR", transportation="flight",
    )
    intl_items = packing_recommendations(
        intl_req, None, origin_location=india_origin, destination_location=japan_dest
    )
    assert any("passport" in item for item in intl_items)
    assert any("cabin and checked baggage" in item for item in intl_items)
