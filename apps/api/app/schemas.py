from datetime import date, time
from typing import Literal

from pydantic import BaseModel, Field, model_validator

Currency = Literal["USD", "EUR", "GBP", "INR", "CAD", "AUD", "JPY"]
Provenance = Literal["verified_live", "estimated", "ai_generated", "demonstration", "unavailable"]


class TripRequest(BaseModel):
    origin: str = Field(min_length=2, max_length=100)
    destination: str = Field(min_length=2, max_length=100)
    start_date: date
    end_date: date
    travelers: int = Field(default=2, ge=1, le=20)
    budget: float = Field(gt=0, le=1_000_000)
    currency: Currency = "USD"
    interests: list[str] = Field(default_factory=list, max_length=12)
    transportation: Literal["any", "flight", "train", "bus", "car"] = "any"
    accommodation: Literal["any", "hostel", "hotel", "apartment", "resort"] = "any"
    pace: Literal["relaxed", "balanced", "active"] = "balanced"
    style: Literal["economical", "balanced", "premium"] = "balanced"
    dietary_requirements: str = Field(default="", max_length=300)
    accessibility_requirements: str = Field(default="", max_length=300)

    @model_validator(mode="after")
    def validate_dates(self):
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


class Attraction(BaseModel):
    id: str | None = None
    name: str
    latitude: float = Field(ge=-90, le=90)
    longitude: float = Field(ge=-180, le=180)
    category: str = "point of interest"
    description: str = ""
    source: SourceReference


class AgentStatus(BaseModel):
    name: str
    status: Literal["complete", "unavailable", "skipped", "failed"]
    detail: str
    provenance: Provenance = "demonstration"
    duration_ms: int = 0


class CostEstimate(BaseModel):
    amount: float = Field(ge=0)
    currency: Currency
    provenance: Provenance = "estimated"


class Activity(BaseModel):
    title: str
    attraction_id: str | None = None
    description: str = ""
    start_time: time | None = None
    duration_minutes: int = Field(default=90, ge=15, le=720)
    category: str = "sightseeing"
    indoor: bool | None = None
    cost: CostEstimate | None = None
    source: SourceReference = Field(
        default_factory=lambda: SourceReference(label="AI suggestion", provenance="ai_generated")
    )


class DailyPlan(BaseModel):
    day: int = Field(ge=1)
    date: date
    title: str
    activities: list[Activity] = Field(default_factory=list)
    meals: list[str] = Field(default_factory=list)
    notes: list[str] = Field(default_factory=list)


class BudgetBreakdown(BaseModel):
    transportation: CostEstimate
    accommodation: CostEstimate
    food: CostEstimate
    activities: CostEstimate
    local_transport: CostEstimate
    contingency: CostEstimate
    total: CostEstimate
    remaining: CostEstimate
    over_budget: bool
    alternatives: list[str] = Field(default_factory=list)
    exchange_rate: float | None = None
    exchange_rate_date: date | None = None
    exchange_source: SourceReference | None = None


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
    mode: Literal["demo", "gemini"]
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


class ReplanRequest(BaseModel):
    request: TripRequest
    itinerary: list[DailyPlan]
    attractions: list[Attraction] = Field(default_factory=list)
    day: int = Field(ge=1)
    instruction: str = Field(min_length=3, max_length=500)


class StyleBudgetOption(BaseModel):
    style: Literal["economical", "balanced", "premium"]
    budget: BudgetBreakdown


class StyleComparisonResponse(BaseModel):
    options: list[StyleBudgetOption]
    provenance: Provenance = "estimated"
