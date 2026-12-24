from datetime import date, timedelta

from app.planning_costs import budget_allocations
from app.schemas import TripRequest


def request(**updates):
    base = {
        "origin": "Example origin", "destination": "Example destination",
        "start_date": date.today() + timedelta(days=30),
        "end_date": date.today() + timedelta(days=33),
        "budget": 10000, "travelers": 2, "currency": "INR", "transportation": "bus",
        "accommodation": "hotel", "pace": "balanced", "style": "balanced",
        "interests": ["culture", "food"],
    }
    return TripRequest(**(base | updates))


def test_allocations_reconcile_and_are_explicitly_targets():
    trip = request()
    allocations, total = budget_allocations(trip)
    assert total == trip.budget
    assert round(sum(item.amount for item in allocations), 2) == trip.budget
    assert round(sum(item.share_percent for item in allocations), 2) == 100
    assert all(item.provenance == "estimated" and "not a sourced price" in item.basis for item in allocations)
    assert sum(item.per_traveler for item in allocations) == trip.budget / trip.travelers


def test_allocation_changes_for_supported_preferences_without_destination_rules():
    base, _ = budget_allocations(request())
    more_travelers, _ = budget_allocations(request(travelers=4))
    flight, _ = budget_allocations(request(transportation="flight"))
    resort, _ = budget_allocations(request(accommodation="resort"))
    premium, _ = budget_allocations(request(style="premium"))
    long_stay, _ = budget_allocations(request(end_date=date.today() + timedelta(days=39)))
    def amount(items, key):
        return next(item.amount for item in items if item.category == key)
    def per_person(items, key):
        return next(item.per_traveler for item in items if item.category == key)
    assert per_person(more_travelers, "food") < per_person(base, "food")
    assert amount(flight, "outbound_transport") > amount(base, "outbound_transport")
    assert amount(resort, "accommodation") > amount(base, "accommodation")
    assert amount(premium, "activities") > amount(base, "activities")
    assert amount(long_stay, "accommodation") > amount(base, "accommodation")

