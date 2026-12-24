from datetime import date, time, timedelta
from typing import Literal

from pydantic import BaseModel, Field, model_validator

Currency = Literal["USD", "EUR", "GBP", "INR", "CAD", "AUD", "JPY"]
Provenance = Literal["verified_live", "estimated", "ai_generated", "unavailable", "inapplicable"]


class TripRequest(BaseModel):
    origin: str = Field(min_length=2, max_length=100)
    destination: str = Field(min_length=2, max_length=100)
    origin_location: "ResolvedLocation | None" = None
    destination_location: "ResolvedLocation | None" = None
    start_date: date
    end_date: date
    travelers: int = Field(default=1, strict=True, ge=1, le=20)
    budget: float = Field(gt=0, le=1_000_000)
    currency: Currency = "INR"
    interests: list[str] = Field(default_factory=list, max_length=12)
    transportation: Literal["any", "flight", "train", "bus", "car"] = "any"
    accommodation: Literal["any", "hostel", "hotel", "apartment", "resort"] = "any"
    pace: Literal["relaxed", "balanced", "active"] = "balanced"
    style: Literal["economical", "balanced", "premium"] = "balanced"
    dietary_requirements: str = Field(default="", max_length=300)
    accessibility_requirements: str = Field(default="", max_length=300)
    expense_quotes: dict[str, float] = Field(default_factory=dict, max_length=6)
    inapplicable_expenses: list[str] = Field(default_factory=list, max_length=5)

    @model_validator(mode="after")
    def validate_quotes(self):
        allowed = {"transportation", "accommodation", "food", "activities", "local_transport"}
        if set(self.expense_quotes) - allowed:
            raise ValueError("Expense quote category is not supported")
        if set(self.inapplicable_expenses) - allowed or len(set(self.inapplicable_expenses)) != len(self.inapplicable_expenses):
            raise ValueError("Inapplicable expense categories must be unique supported categories")
        if set(self.expense_quotes) & set(self.inapplicable_expenses):
            raise ValueError("An expense cannot be both quoted and inapplicable")
        if any(not 0 <= value <= 1_000_000 for value in self.expense_quotes.values()):
            raise ValueError("Expense quotes must be between zero and 1,000,000")
        return self

    @model_validator(mode="after")
    def validate_dates(self):
        self.origin = " ".join(self.origin.strip().split())
        self.destination = " ".join(self.destination.strip().split())
        if self.origin.casefold() == self.destination.casefold():
            raise ValueError("Origin and destination must be different places")
        if self.start_date < date.today():
            raise ValueError("Departure date cannot be in the past")
        if self.end_date < self.start_date:
            raise ValueError("End date must be on or after start date")
        if (self.end_date - self.start_date).days > 30:
            raise ValueError("Trips are limited to 31 days in this phase")
        return self


class SourceReference(BaseModel):
    label: str
    url: str | None = None
    provenance: Provenance = "unavailable"
    checked_at: str | None = None


class ResolvedLocation(BaseModel):
    id: str | None = None
    name: str
    country: str | None = None
    country_code: str | None = None
    admin1: str | None = None
    feature_code: str | None = None
    latitude: float = Field(ge=-90, le=90)
    longitude: float = Field(ge=-180, le=180)
    timezone: str | None = None
    provenance: Provenance = "verified_live"
    source: SourceReference


TripRequest.model_rebuild()


class Attraction(BaseModel):
    id: str | None = None
    name: str
    latitude: float = Field(ge=-90, le=90)
    longitude: float = Field(ge=-180, le=180)
    category: str = "point of interest"
    description: str = ""
    source: SourceReference


class DiscoveredStay(BaseModel):
    id: str
    name: str
    category: Literal["hotel", "hostel", "guest_house"]
    latitude: float = Field(ge=-90, le=90)
    longitude: float = Field(ge=-180, le=180)
    source: SourceReference
    nearest_plan_place: str | None = None
    distance_to_plan_km: float | None = Field(default=None, ge=0)


class AgentStatus(BaseModel):
    name: str
    status: Literal["complete", "partial", "unavailable", "failed"]
    detail: str
    provenance: Provenance = "unavailable"
    duration_ms: int = 0


class CostEstimate(BaseModel):
    amount: float | None = Field(default=None, ge=0)
    currency: Currency
    provenance: Provenance = "unavailable"
    source: SourceReference | None = None

    @model_validator(mode="after")
    def validate_price(self):
        if self.provenance == "inapplicable" and self.amount != 0:
            raise ValueError("Inapplicable expenses must be represented as zero with inapplicable provenance")
        if self.provenance == "inapplicable" and self.source is None:
            raise ValueError("Inapplicable expenses need an explanation")
        if self.provenance == "unavailable" and self.amount is not None:
            raise ValueError("Unavailable prices must have a null amount")
        if self.provenance != "unavailable" and self.amount is None:
            raise ValueError("Priced expenses must have a numeric amount")
        if self.provenance in {"verified_live", "estimated"} and self.source is None:
            raise ValueError("A priced expense needs a source")
        return self


class BudgetAllocation(BaseModel):
    """A planning target carved from the traveller's budget, never a market price."""
    category: Literal["outbound_transport", "return_transport", "accommodation", "food", "local_transport", "activities", "emergency_reserve"]
    amount: float = Field(ge=0)
    per_traveler: float = Field(ge=0)
    currency: Currency
    share_percent: float = Field(ge=0, le=100)
    basis: str
    provenance: Literal["estimated"] = "estimated"


class Activity(BaseModel):
    title: str
    attraction_id: str | None = None
    description: str = ""
    start_time: time | None = None
    duration_minutes: int = Field(default=90, ge=15, le=720)
    category: str = "sightseeing"
    fixed_order: bool = False
    time_sensitive: bool = False
    indoor: bool | None = None
    cost: CostEstimate | None = None
    source: SourceReference = Field(
        default_factory=lambda: SourceReference(label="AI suggestion", provenance="ai_generated")
    )


class RouteOptimization(BaseModel):
    method: Literal["osrm_driving_matrix"]
    original_distance_km: float = Field(ge=0)
    optimized_distance_km: float = Field(ge=0)
    original_duration_minutes: float = Field(ge=0)
    optimized_duration_minutes: float = Field(ge=0)
    source: SourceReference


class DailyPlan(BaseModel):
    day: int = Field(ge=1)
    date: date
    title: str
    activities: list[Activity] = Field(default_factory=list)
    meals: list[str] = Field(default_factory=list)
    notes: list[str] = Field(default_factory=list)
    route_optimization: RouteOptimization | None = None


class BudgetBreakdown(BaseModel):
    transportation: CostEstimate
    accommodation: CostEstimate
    food: CostEstimate
    activities: CostEstimate
    local_transport: CostEstimate
    contingency: CostEstimate
    total: CostEstimate
    remaining: CostEstimate
    shortfall: CostEstimate | None = None
    utilization_percent: float | None = None
    per_traveler: CostEstimate | None = None
    daily_estimate: CostEstimate | None = None
    over_budget: bool | None = None
    pricing_complete: bool = False
    unpriced_items: list[str] = Field(default_factory=list)
    alternatives: list[str] = Field(default_factory=list)
    known_subtotal: CostEstimate | None = None
    exchange_rate: float | None = None
    exchange_rate_date: date | None = None
    exchange_source: SourceReference | None = None
    allocations: list[BudgetAllocation] = Field(default_factory=list)
    allocation_total: float | None = Field(default=None, ge=0)

    @model_validator(mode="after")
    def validate_completeness(self):
        parts = (self.transportation, self.accommodation, self.food,
                 self.activities, self.local_transport, self.contingency)
        has_unknown = any(part.amount is None for part in parts)
        if has_unknown:
            if self.pricing_complete or self.total.amount is not None:
                raise ValueError("Unknown expenses cannot produce a complete total")
            if self.over_budget is not None:
                raise ValueError("Unknown expenses cannot establish overall affordability")
            if not self.unpriced_items:
                raise ValueError("Unknown expenses must be identified")
        elif self.pricing_complete and self.total.amount is None:
            raise ValueError("A complete budget needs a total")
        if self.allocations:
            if self.allocation_total is None or abs(sum(item.amount for item in self.allocations) - self.allocation_total) > 0.02:
                raise ValueError("Budget allocation amounts must add up to the planning target")
            if abs(sum(item.share_percent for item in self.allocations) - 100) > 0.02:
                raise ValueError("Budget allocation shares must add up to 100 percent")
        return self


class TravelOption(BaseModel):
    category: str
    title: str
    description: str
    cost: CostEstimate
    source: SourceReference
    resource_url: str | None = None
    resource_label: str | None = None


class ValidationWarning(BaseModel):
    code: str
    message: str
    severity: Literal["info", "warning", "error"] = "warning"


class TripResponse(BaseModel):
    mode: Literal["gemini"]
    summary: str
    agents: list[AgentStatus]
    itinerary: list[DailyPlan]
    transportation_options: list[TravelOption]
    accommodation_options: list[TravelOption]
    budget: BudgetBreakdown
    packing_checklist: list[str]
    warnings: list[ValidationWarning]
    sources: list[SourceReference] = Field(default_factory=list)
    attractions: list[Attraction] = Field(default_factory=list)
    discovered_stays: list[DiscoveredStay] = Field(default_factory=list)
    origin_location: ResolvedLocation | None = None
    destination_location: ResolvedLocation | None = None
    weather: dict | None = None


class ReplanRequest(BaseModel):
    request: TripRequest
    itinerary: list[DailyPlan]
    attractions: list[Attraction] = Field(default_factory=list)
    day: int = Field(ge=1)
    instruction: str = Field(min_length=3, max_length=500)

    @model_validator(mode="after")
    def validate_itinerary(self):
        expected = (self.request.end_date - self.request.start_date).days + 1
        if len(self.itinerary) != expected or self.day > expected:
            raise ValueError("Replan itinerary must match the requested trip dates")
        if any(item.day != index + 1 or item.date != self.request.start_date + timedelta(days=index)
               for index, item in enumerate(self.itinerary)):
            raise ValueError("Replan itinerary days and dates are inconsistent")
        return self


class StyleBudgetOption(BaseModel):
    style: Literal["economical", "balanced", "premium"]
    budget: BudgetBreakdown


class StyleComparisonResponse(BaseModel):
    options: list[StyleBudgetOption]
    provenance: Provenance = "estimated"
