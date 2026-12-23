"""Small provider adapters with bounded timeouts and a process-local response cache."""

from __future__ import annotations

import asyncio
from datetime import date, timedelta
from time import monotonic
from typing import Any

import httpx
from fastapi import HTTPException
from pydantic import BaseModel, Field, field_validator

from app.schemas import Attraction, Currency, Provenance, SourceReference
from app.settings import settings

_cache: dict[str, tuple[float, Any]] = {}
_cache_lock = asyncio.Lock()
_TTL = 600


async def _get_json(url: str, params: dict[str, Any] | None = None) -> Any:
    key = f"{url}?{sorted((params or {}).items())}"
    async with _cache_lock:
        stored = _cache.get(key)
        if stored and stored[0] > monotonic():
            return stored[1]
    try:
        async with httpx.AsyncClient(
            timeout=settings.provider_timeout_seconds,
            headers={"User-Agent": "TripMindAI/0.1 (travel planning prototype)"},
        ) as client:
            response = await client.get(url, params=params)
            response.raise_for_status()
            data = response.json()
    except httpx.TimeoutException as exc:
        raise HTTPException(status_code=504, detail="Travel data provider timed out") from exc
    except (httpx.HTTPError, ValueError) as exc:
        raise HTTPException(status_code=502, detail="Travel data provider is unavailable") from exc
    async with _cache_lock:
        _cache[key] = (monotonic() + _TTL, data)
    return data


class GeoLocation(BaseModel):
    name: str
    country: str | None = None
    latitude: float = Field(ge=-90, le=90)
    longitude: float = Field(ge=-180, le=180)
    timezone: str | None = None
    provenance: Provenance = "verified_live"
    source: SourceReference


class DestinationResearch(BaseModel):
    location: GeoLocation
    attractions: list[Attraction]
    source: SourceReference


async def research_destination(query: str) -> DestinationResearch:
    location = await geocode_city(query)
    data = await _get_json(
        "https://en.wikipedia.org/w/api.php",
        {
            "action": "query",
            "generator": "geosearch",
            "ggscoord": f"{location.latitude}|{location.longitude}",
            "ggsradius": 10000,
            "ggslimit": 12,
            "prop": "coordinates|extracts|info",
            "inprop": "url",
            "exintro": 1,
            "explaintext": 1,
            "exsentences": 2,
            "format": "json",
            "formatversion": 2,
        },
    )
    pages = data.get("query", {}).get("pages", [])
    attractions = []
    for page in pages:
        coordinates = page.get("coordinates") or []
        if not coordinates or not page.get("fullurl"):
            continue
        coordinate = coordinates[0]
        try:
            attraction = Attraction(
                id=f"wikipedia:{page.get('pageid', page['fullurl'])}",
                name=page["title"],
                latitude=coordinate["lat"],
                longitude=coordinate["lon"],
                description=(page.get("extract") or "")[:400],
                source=SourceReference(
                    label="Wikipedia",
                    url=page["fullurl"],
                    provenance="verified_live",
                ),
            )
        except (KeyError, ValueError):
            continue
        if attraction.name.casefold() != location.name.casefold():
            attractions.append(attraction)
    return DestinationResearch(
        location=location,
        attractions=attractions,
        source=SourceReference(
            label="Wikipedia Geosearch",
            url="https://www.mediawiki.org/wiki/API:Geosearch",
            provenance="verified_live",
        ),
    )


class WeatherDay(BaseModel):
    date: date
    min_c: float | None = None
    max_c: float | None = None
    precipitation_probability: int | None = Field(default=None, ge=0, le=100)
    condition: str


class WeatherResult(BaseModel):
    location: GeoLocation
    days: list[WeatherDay]
    status: str
    provenance: Provenance
    source: SourceReference


class RouteRequest(BaseModel):
    coordinates: list[tuple[float, float]] = Field(
        min_length=2, max_length=10, description="Latitude, longitude pairs"
    )

    @staticmethod
    def _validate_coordinates(coords: list[tuple[float, float]]) -> list[tuple[float, float]]:
        for lat, lon in coords:
            if not -90 <= lat <= 90 or not -180 <= lon <= 180:
                raise ValueError("Coordinate is outside valid latitude or longitude bounds")
        return coords

    @field_validator("coordinates")
    @classmethod
    def valid_coordinates(cls, value):
        return cls._validate_coordinates(value)


class RouteResult(BaseModel):
    distance_km: float
    duration_minutes: float
    geometry: list[tuple[float, float]] = Field(
        default_factory=list, description="Latitude, longitude pairs"
    )
    mode: str = "driving"
    provenance: Provenance = "verified_live"
    source: SourceReference
    legs_km: list[float] = Field(default_factory=list)
    legs_minutes: list[float] = Field(default_factory=list)


class ConversionResult(BaseModel):
    amount: float
    converted_amount: float
    base: Currency
    quote: Currency
    rate: float
    rate_date: date
    provenance: Provenance = "verified_live"
    source: SourceReference


def _wmo_condition(code: int | None) -> str:
    if code is None:
        return "Condition unavailable"
    if code == 0:
        return "Clear"
    if code in {1, 2, 3}:
        return "Partly cloudy"
    if code in {45, 48}:
        return "Fog"
    if code in {51, 53, 55, 56, 57}:
        return "Drizzle"
    if code in {61, 63, 65, 66, 67, 80, 81, 82}:
        return "Rain showers"
    if code in {71, 73, 75, 77, 85, 86}:
        return "Snow"
    if code in {95, 96, 99}:
        return "Thunderstorms"
    return "Mixed conditions"


async def geocode_city(query: str) -> GeoLocation:
    value = query.strip()
    if len(value) < 2 or len(value) > 100:
        raise HTTPException(status_code=422, detail="City query must be 2–100 characters")
    data = await _get_json(
        "https://geocoding-api.open-meteo.com/v1/search",
        {"name": value, "count": 1, "language": "en", "format": "json"},
    )
    results = data.get("results") or []
    if not results:
        raise HTTPException(status_code=404, detail="No matching location was found")
    item = results[0]
    return GeoLocation(
        name=item["name"],
        country=item.get("country"),
        latitude=item["latitude"],
        longitude=item["longitude"],
        timezone=item.get("timezone"),
        source=SourceReference(
            label="Open-Meteo Geocoding API",
            url="https://open-meteo.com/en/docs/geocoding-api",
            provenance="verified_live",
        ),
    )


async def forecast(query: str, start: date, end: date) -> WeatherResult:
    if end < start or (end - start).days > 30:
        raise HTTPException(
            status_code=422, detail="Weather date range must be valid and no longer than 31 days"
        )
    location = await geocode_city(query)
    today = date.today()
    if start < today or end > today + timedelta(days=15):
        return WeatherResult(
            location=location,
            days=[],
            status="forecast_unavailable_outside_supported_window",
            provenance="unavailable",
            source=SourceReference(
                label="Open-Meteo forecast availability",
                url="https://open-meteo.com/en/docs",
                provenance="unavailable",
            ),
        )
    data = await _get_json(
        "https://api.open-meteo.com/v1/forecast",
        {
            "latitude": location.latitude,
            "longitude": location.longitude,
            "daily": "temperature_2m_max,temperature_2m_min,precipitation_probability_max,weather_code",
            "timezone": "auto",
            "start_date": start.isoformat(),
            "end_date": end.isoformat(),
        },
    )
    daily = data.get("daily", {})
    dates = daily.get("time", [])
    fields = [
        daily.get("temperature_2m_min", []),
        daily.get("temperature_2m_max", []),
        daily.get("precipitation_probability_max", []),
        daily.get("weather_code", []),
    ]
    if any(len(values) < len(dates) for values in fields):
        raise HTTPException(
            status_code=502, detail="Weather provider returned an incomplete forecast"
        )
    days = [
        WeatherDay(
            date=date.fromisoformat(dates[i]),
            min_c=daily.get("temperature_2m_min", [None] * len(dates))[i],
            max_c=daily.get("temperature_2m_max", [None] * len(dates))[i],
            precipitation_probability=daily.get(
                "precipitation_probability_max", [None] * len(dates)
            )[i],
            condition=_wmo_condition(daily.get("weather_code", [None] * len(dates))[i]),
        )
        for i in range(len(dates))
    ]
    return WeatherResult(
        location=location,
        days=days,
        status="forecast_available" if days else "forecast_unavailable",
        provenance="verified_live" if days else "unavailable",
        source=SourceReference(
            label="Open-Meteo Forecast API",
            url="https://open-meteo.com/en/docs",
            provenance="verified_live" if days else "unavailable",
        ),
    )


async def convert_currency(amount: float, base: Currency, quote: Currency) -> ConversionResult:
    if amount <= 0 or amount > 1_000_000_000:
        raise HTTPException(
            status_code=422,
            detail="Amount must be greater than zero and within the supported limit",
        )
    if base == quote:
        return ConversionResult(
            amount=amount,
            converted_amount=amount,
            base=base,
            quote=quote,
            rate=1,
            rate_date=date.today(),
            source=SourceReference(label="Identity conversion", provenance="estimated"),
            provenance="estimated",
        )
    rows = await _get_json("https://api.frankfurter.dev/v2/rates", {"base": base, "quotes": quote})
    if not rows:
        raise HTTPException(status_code=502, detail="Exchange-rate provider returned no rate")
    row = rows[0]
    rate = float(row["rate"])
    return ConversionResult(
        amount=amount,
        converted_amount=round(amount * rate, 2),
        base=base,
        quote=quote,
        rate=rate,
        rate_date=date.fromisoformat(row["date"]),
        source=SourceReference(
            label="Frankfurter reference rates",
            url="https://frankfurter.dev/",
            provenance="verified_live",
        ),
    )


async def driving_route(request: RouteRequest) -> RouteResult:
    # OSRM expects lon,lat even though the public request contract uses lat,lon.
    coordinates = ";".join(f"{lon},{lat}" for lat, lon in request.coordinates)
    data = await _get_json(
        f"https://router.project-osrm.org/route/v1/driving/{coordinates}",
        {"overview": "full", "geometries": "geojson", "steps": "false"},
    )
    routes = data.get("routes", [])
    if data.get("code") != "Ok" or not routes:
        raise HTTPException(
            status_code=502, detail="Routing provider could not calculate this route"
        )
    route = routes[0]
    geometry = [(lat, lon) for lon, lat in route.get("geometry", {}).get("coordinates", [])]
    return RouteResult(
        distance_km=round(route["distance"] / 1000, 2),
        duration_minutes=round(route["duration"] / 60, 1),
        geometry=geometry,
        legs_km=[round(leg["distance"] / 1000, 2) for leg in route.get("legs", [])],
        legs_minutes=[round(leg["duration"] / 60, 1) for leg in route.get("legs", [])],
        source=SourceReference(
            label="OSRM public routing service",
            url="https://project-osrm.org/docs/v5.24.0/api/",
            provenance="verified_live",
        ),
    )
