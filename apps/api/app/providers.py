"""Small provider adapters with bounded timeouts and a process-local response cache."""

from __future__ import annotations

import asyncio
import logging
import math
import re
import unicodedata
from datetime import date, timedelta
from time import monotonic
from typing import Any

import httpx
from fastapi import HTTPException
from pydantic import BaseModel, Field, field_validator

from app.schemas import (
    Attraction,
    Currency,
    DiscoveredStay,
    Provenance,
    ResolvedLocation,
    SourceReference,
)
from app.settings import settings

_cache: dict[str, tuple[float, Any]] = {}
_cache_lock = asyncio.Lock()
_TTL = 600
logger = logging.getLogger(__name__)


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


GeoLocation = ResolvedLocation


async def discover_stays(location: GeoLocation) -> list[DiscoveredStay]:
    """Find named mapped stays near a validated destination. Prices are unavailable."""
    lat, lon = location.latitude, location.longitude
    dlat = 0.11
    dlon = 0.11 / max(0.2, abs(math.cos(math.radians(lat))))
    south, west, north, east = (
        round(lat - dlat, 4),
        round(lon - dlon, 4),
        round(lat + dlat, 4),
        round(lon + dlon, 4),
    )
    query = (
        "[out:json][timeout:8];("
        f'nwr["tourism"="hotel"]["name"]({south},{west},{north},{east});'
        f'nwr["tourism"="hostel"]["name"]({south},{west},{north},{east});'
        f'nwr["tourism"="guest_house"]["name"]({south},{west},{north},{east});'
        ");out center 30;"
    )
    endpoints = (
        "https://overpass-api.de/api/interpreter",
        "https://overpass.private.coffee/api/interpreter",
        "https://overpass.kumi.systems/api/interpreter",
    )
    data = None
    last_exc: HTTPException | None = None
    for endpoint in endpoints:
        try:
            data = await _get_json(endpoint, {"data": query})
            break
        except HTTPException as exc:
            last_exc = exc
    if data is None:
        raise last_exc or HTTPException(status_code=502, detail="Travel data provider is unavailable")
    result: list[DiscoveredStay] = []
    seen: set[str] = set()
    for element in data.get("elements", []):
        tags = element.get("tags") or {}
        name = tags.get("name")
        category = tags.get("tourism")
        center = element.get("center") or element
        if not name or category not in {"hotel", "hostel", "guest_house"}:
            continue
        try:
            latitude, longitude = float(center["lat"]), float(center["lon"])
            if _km(location, latitude, longitude) > 12:
                continue
            osm_id = f"{element['type']}/{element['id']}"
            if osm_id in seen:
                continue
            seen.add(osm_id)
            result.append(DiscoveredStay(
                id=f"osm:{osm_id}", name=name[:120], category=category,
                latitude=latitude, longitude=longitude,
                source=SourceReference(
                    label="OpenStreetMap contributors",
                    url=f"https://www.openstreetmap.org/{osm_id}",
                    provenance="verified_live",
                ),
            ))
        except (KeyError, ValueError, TypeError):
            continue
    return result


class DestinationResearch(BaseModel):
    location: GeoLocation
    attractions: list[Attraction]
    source: SourceReference


async def suggest_locations(query: str) -> list[GeoLocation]:
    value = " ".join(query.strip().split())
    if len(value) < 2 or len(value) > 100:
        return []
    # Photon explicitly supports search-as-you-type and indexes city, state,
    # region and country features, including regions such as Goa, India.
    try:
        data = await _get_json("https://photon.komoot.io/api/",
                               {"q": value, "limit": 12, "lang": "en"})
    except HTTPException as photon_error:
        # Open-Meteo's free Geocoding API supports name search (including partial
        # city names). Keep diagnostics provider/status only; never log user input.
        logger.warning("autocomplete provider failed: provider=photon status=%s", photon_error.status_code)
        try:
            fallback = await _get_json("https://geocoding-api.open-meteo.com/v1/search",
                {"name": value, "count": 12, "language": "en", "format": "json"})
        except HTTPException as fallback_error:
            logger.warning("autocomplete provider failed: provider=open-meteo status=%s", fallback_error.status_code)
            raise
        places = []
        seen_fallback = set()
        for item in fallback.get("results") or []:
            name, region, country = item.get("name"), item.get("admin1"), item.get("country")
            if not name or _normal(value) not in _normal(" ".join(str(p or "") for p in (name, region, country))):
                continue
            key = (_normal(name), _normal(region or ""), _normal(country or ""))
            if key in seen_fallback:
                continue
            seen_fallback.add(key)
            places.append(GeoLocation(id=f"geonames:{item['id']}" if item.get("id") else None,
                name=name, country=country, country_code=item.get("country_code"), admin1=region,
                feature_code=item.get("feature_code"), latitude=item["latitude"], longitude=item["longitude"],
                timezone=item.get("timezone"), source=SourceReference(label="Open-Meteo Geocoding API",
                    url="https://open-meteo.com/en/docs/geocoding-api", provenance="verified_live")))
        places.sort(key=lambda p: 0 if _normal(p.name) == _normal(value) else 1)
        return places
    found: list[GeoLocation] = []
    seen: set[tuple[str, str, str]] = set()
    for feature in data.get("features") or []:
        item = feature.get("properties") or {}
        coordinates = (feature.get("geometry") or {}).get("coordinates") or []
        if len(coordinates) != 2:
            continue
        name = " ".join(str(item.get("name", "")).split())
        admin1 = item.get("state") or item.get("county")
        country = item.get("country")
        if not name or _normal(value) not in _normal(" ".join(str(part or "") for part in (name, admin1, country))):
            continue
        key = (_normal(name), _normal(admin1 or ""), _normal(country or ""))
        if key in seen:
            continue
        seen.add(key)
        identifier = f"osm:{item['osm_type']}:{item['osm_id']}" if item.get("osm_type") and item.get("osm_id") else None
        found.append(GeoLocation(id=identifier, name=name, country=country,
            country_code=item.get("countrycode"), admin1=admin1, feature_code=item.get("osm_value"),
            latitude=float(coordinates[1]), longitude=float(coordinates[0]),
            source=SourceReference(label="OpenStreetMap via Photon", url="https://photon.komoot.io/", provenance="verified_live")))
    # Keep Photon's relevance order within exact-name matches. Alphabetically
    # sorting countries pushed Goa, India below unrelated Goa records.
    found.sort(key=lambda place: 0 if _normal(place.name) == _normal(value) else 1)
    return found


def _normal(value: str) -> str:
    normalized = unicodedata.normalize("NFKD", value).casefold()
    normalized = "".join(char for char in normalized if not unicodedata.combining(char))
    return " ".join(re.findall(r"[^\W_]+", normalized, re.UNICODE))


def _km(a: GeoLocation, lat: float, lon: float) -> float:
    lat1, lon1, lat2, lon2 = map(math.radians, (a.latitude, a.longitude, lat, lon))
    value = math.sin((lat2 - lat1) / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin((lon2 - lon1) / 2) ** 2
    return 12742 * math.asin(math.sqrt(value))


async def research_destination(query: str, location: GeoLocation | None = None) -> DestinationResearch:
    location = location or await geocode_city(query)
    if location.country_code and re.fullmatch(r"[A-Z]{2}", location.country_code):
        try:
            attractions = await _wikidata_attractions(location)
            if attractions:
                return DestinationResearch(
                    location=location, attractions=attractions,
                    source=SourceReference(label="Wikidata nearby places",
                                           url="https://query.wikidata.org/",
                                           provenance="verified_live"),
                )
        except HTTPException:
            pass  # Wikipedia remains available as a smaller, local fallback.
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
                description=(page.get("extract") or "")[:180],
                source=SourceReference(
                    label="Wikipedia",
                    url=page["fullurl"],
                    provenance="verified_live",
                ),
            )
        except (KeyError, ValueError):
            continue
        if attraction.name.casefold() != location.name.casefold() and _km(location, attraction.latitude, attraction.longitude) <= 12:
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


async def _wikidata_attractions(location: GeoLocation) -> list[Attraction]:
    """Find typed, country-matched places around the validated destination."""
    query = f"""SELECT DISTINCT ?item ?itemLabel ?coord ?distance ?typeLabel WHERE {{
      SERVICE wikibase:around {{
        ?item wdt:P625 ?coord .
        bd:serviceParam wikibase:center "Point({location.longitude} {location.latitude})"^^geo:wktLiteral ;
          wikibase:radius "50" ; wikibase:distance ?distance .
      }}
      VALUES ?type {{ wd:Q570116 wd:Q40080 wd:Q33506 wd:Q23413 wd:Q4989906 wd:Q22698 wd:Q16970
                       wd:Q46169 wd:Q759421 wd:Q167346 wd:Q11707 wd:Q30022 }}
      ?item wdt:P31/wdt:P279* ?type ; wdt:P17 ?country .
      ?country wdt:P297 "{location.country_code}" .
      SERVICE wikibase:label {{ bd:serviceParam wikibase:language "en". }}
    }} ORDER BY ?distance LIMIT 150"""
    data = await _get_json("https://query.wikidata.org/sparql", {"query": query, "format": "json"})
    places = []
    seen = set()
    for row in data.get("results", {}).get("bindings", []):
        try:
            entity = row["item"]["value"].rsplit("/", 1)[-1]
            point = re.fullmatch(r"Point\(([-\d.]+) ([-\d.]+)\)", row["coord"]["value"])
            if not point or not re.fullmatch(r"Q\d+", entity) or entity in seen:
                continue
            lon, lat = map(float, point.groups())
            if _km(location, lat, lon) > 50:
                continue
            name = row["itemLabel"]["value"]
            if name == entity or _normal(name) == _normal(location.name):
                continue
            category = row.get("typeLabel", {}).get("value", "point of interest")
            places.append(Attraction(
                id=f"wikidata:{entity}", name=name, latitude=lat, longitude=lon,
                category=category, description=f"{category.capitalize()} near {location.name}.",
                source=SourceReference(label="Wikidata", url=f"https://www.wikidata.org/wiki/{entity}",
                                       provenance="verified_live"),
            ))
            seen.add(entity)
        except (KeyError, ValueError):
            continue
    # Keep nearby results varied when a single type dominates the area.
    groups: dict[str, list[Attraction]] = {}
    for place in places:
        groups.setdefault(place.category, []).append(place)
    varied = []
    while groups and len(varied) < 30:
        for category in list(groups):
            varied.append(groups[category].pop(0))
            if not groups[category]:
                del groups[category]
            if len(varied) == 30:
                break
    return varied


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


class RouteMatrix(BaseModel):
    distances: list[list[float | None]]
    durations: list[list[float | None]]
    source: SourceReference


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


async def _wiki_qualified_location(name: str, qualifier: str) -> GeoLocation | None:
    """Resolve a named city or region only when Wikidata confirms its country."""
    data = await _get_json(
        "https://en.wikipedia.org/w/api.php",
        {"action": "query", "titles": f"{name}|{qualifier}", "redirects": 1,
         "prop": "coordinates|pageprops|info", "inprop": "url", "format": "json", "formatversion": 2},
    )
    pages = data.get("query", {}).get("pages", [])
    place = next((p for p in pages if _normal(p.get("title", "")) == _normal(name)), None)
    country = next((p for p in pages if _normal(p.get("title", "")) == _normal(qualifier)), None)
    if not place or not country or not place.get("coordinates"):
        return None
    place_id = place.get("pageprops", {}).get("wikibase_item")
    country_id = country.get("pageprops", {}).get("wikibase_item")
    if not place_id or not country_id:
        return None
    entities = await _get_json(
        "https://www.wikidata.org/w/api.php",
        {"action": "wbgetentities", "ids": f"{place_id}|{country_id}",
         "props": "claims", "format": "json"},
    )
    place_claims = entities.get("entities", {}).get(place_id, {}).get("claims", {})
    countries = {claim.get("mainsnak", {}).get("datavalue", {}).get("value", {}).get("id")
                 for claim in place_claims.get("P17", [])}
    if country_id not in countries:
        return None
    country_claims = entities.get("entities", {}).get(country_id, {}).get("claims", {})
    iso = next((claim.get("mainsnak", {}).get("datavalue", {}).get("value")
                for claim in country_claims.get("P297", [])), None)
    coordinate = next((c for c in place["coordinates"] if c.get("globe", "earth") == "earth"), None)
    if not coordinate:
        return None
    return GeoLocation(
        id=f"wikidata:{place_id}", name=place["title"], country=country["title"],
        country_code=iso, latitude=coordinate["lat"], longitude=coordinate["lon"],
        feature_code="WIKIDATA", source=SourceReference(
            label="Wikipedia coordinates and Wikidata country", url=place.get("fullurl"),
            provenance="verified_live"),
    )


async def geocode_city(query: str) -> GeoLocation:
    value = " ".join(query.strip().split())
    if len(value) < 2 or len(value) > 100:
        raise HTTPException(status_code=422, detail="Location must be 2–100 characters")
    parts = [part.strip() for part in value.split(",")]
    if len(parts) > 3 or any(len(part) < 2 for part in parts):
        raise HTTPException(status_code=422, detail="Use a place and optional country or region")
    name = parts[0]
    region, qualifier = (parts[1], parts[2]) if len(parts) == 3 else (None, parts[1] if len(parts) == 2 else None)
    if qualifier:
        try:
            location = await _wiki_qualified_location(name, qualifier)
            if location and (not region or _normal(region) in {_normal(location.name), _normal(location.admin1 or "")}):
                return location
        except HTTPException:
            pass  # A failed public source cannot authorize a low-confidence city match.
    data = await _get_json(
        "https://geocoding-api.open-meteo.com/v1/search",
        {"name": name, "count": 20, "language": "en", "format": "json"},
    )
    results = data.get("results") or []
    matches = [item for item in results if _normal(item.get("name", "")) == _normal(name)
               and (not qualifier or (
                   _normal(qualifier) == _normal(item.get("country", "")) if region else
                   _normal(qualifier) in {_normal(item.get("country", "")), _normal(item.get("admin1", ""))}
               ))
               and (not region or _normal(region) == _normal(item.get("admin1", "")))]
    if not matches:
        raise HTTPException(status_code=422, detail="Location was not verified. Add its country or region and retry.")
    identities = {(item.get("id") or (item.get("latitude"), item.get("longitude")),
                   item.get("country_code"), item.get("admin1")) for item in matches}
    if len(identities) > 1 or (qualifier and len(matches) == 1
                               and _normal(qualifier) == _normal(matches[0].get("country", ""))
                               and matches[0].get("feature_code") not in {"PPLC", "PPLA", "PPLA2"}):
        suggestions = [f"{item['name']}, {item.get('admin1') or item.get('country')}"
                       for item in matches[:4]]
        raise HTTPException(status_code=422, detail="Location is ambiguous. Try a more specific place: " + "; ".join(suggestions))
    item = matches[0]
    return GeoLocation(
        id=f"geonames:{item['id']}" if item.get("id") else None,
        name=item["name"], country=item.get("country"),
        country_code=item.get("country_code"), admin1=item.get("admin1"),
        feature_code=item.get("feature_code"),
        latitude=item["latitude"], longitude=item["longitude"],
        timezone=item.get("timezone"), source=SourceReference(
            label="Open-Meteo Geocoding API", url="https://open-meteo.com/en/docs/geocoding-api",
            provenance="verified_live"),
    )


async def forecast(query: str, start: date, end: date, location: GeoLocation | None = None) -> WeatherResult:
    if end < start or (end - start).days > 30:
        raise HTTPException(
            status_code=422, detail="Weather date range must be valid and no longer than 31 days"
        )
    location = location or await geocode_city(query)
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


async def driving_distance_matrix(request: RouteRequest) -> RouteMatrix:
    """Fetch provider road distances/durations for a bounded stop set."""
    coordinates = ";".join(f"{lon},{lat}" for lat, lon in request.coordinates)
    data = await _get_json(
        f"https://router.project-osrm.org/table/v1/driving/{coordinates}",
        {"annotations": "distance,duration"},
    )
    if data.get("code") != "Ok" or len(data.get("distances", [])) != len(request.coordinates):
        raise HTTPException(status_code=502, detail="Routing provider could not compare these stops")
    return RouteMatrix(
        distances=[[round(value / 1000, 3) if value is not None else None for value in row]
                   for row in data["distances"]],
        durations=[[round(value / 60, 1) if value is not None else None for value in row]
                   for row in data.get("durations", [])],
        source=SourceReference(label="OSRM public driving distance matrix",
                               url="https://project-osrm.org/docs/v5.24.0/api/#table-service",
                               provenance="verified_live"),
    )
