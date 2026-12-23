'use client';
import { useEffect, useMemo, useState } from 'react';
import { CircleMarker, MapContainer, Polyline, Popup, TileLayer, useMap } from 'react-leaflet';
import 'leaflet/dist/leaflet.css';

type Place = { id?: string | null; name: string; latitude: number; longitude: number; description?: string; source?: { url: string | null } };
type Day = { day: number; activities: { title: string; attraction_id?: string | null }[] };
type Route = { geometry: [number, number][]; distance_km: number; duration_minutes: number; legs_km: number[]; legs_minutes: number[] };
type Weather = { days: { date: string; min_c: number | null; max_c: number | null; precipitation_probability: number | null; condition: string }[] };
const api = process.env.NEXT_PUBLIC_API_URL || 'http://localhost:8000';
const coords = (place: Place): [number, number] => [place.latitude, place.longitude];
function km(a: Place, b: Place) {
  const rad = Math.PI / 180;
  const dLat = (b.latitude - a.latitude) * rad, dLon = (b.longitude - a.longitude) * rad;
  const v = Math.sin(dLat / 2) ** 2 + Math.cos(a.latitude * rad) * Math.cos(b.latitude * rad) * Math.sin(dLon / 2) ** 2;
  return 12742 * Math.asin(Math.sqrt(v));
}
function orderPlaces(places: Place[]) {
  if (!places.length) return [];
  const remaining = [...places], ordered = [remaining.shift()!];
  while (remaining.length) {
    const last = ordered[ordered.length - 1];
    remaining.sort((a, b) => km(last, a) - km(last, b));
    ordered.push(remaining.shift()!);
  }
  return ordered;
}
function Fit({ points }: { points: [number, number][] }) {
  const map = useMap();
  useEffect(() => { if (points.length > 1) map.fitBounds(points, { padding: [30, 30] }); else if (points[0]) map.setView(points[0], 11); }, [map, points]);
  return null;
}
export default function DailyMap({ origin, destination, startDate, endDate, attractions = [], itinerary = [] }: { origin: string; destination: string; startDate: string; endDate: string; attractions?: Place[]; itinerary?: Day[] }) {
  const [places, setPlaces] = useState<Place[]>([]);
  const [route, setRoute] = useState<Route | null>(null);
  const [weather, setWeather] = useState<Weather | null>(null);
  const [selectedDay, setSelectedDay] = useState(0);
  const [status, setStatus] = useState('Finding locations…');
  const dayPlaces = useMemo(() => {
    if (!selectedDay) return [];
    const ids = new Set(itinerary.find(day => day.day === selectedDay)?.activities.map(a => a.attraction_id).filter(Boolean));
    return orderPlaces(attractions.filter(a => a.id && ids.has(a.id)));
  }, [selectedDay, itinerary, attractions]);
  useEffect(() => {
    const controller = new AbortController();
    (async () => {
      try {
        const found = await Promise.all([origin, destination].map(async query => {
          const response = await fetch(`${api}/api/providers/geocode?query=${encodeURIComponent(query)}`, { signal: controller.signal });
          if (!response.ok) throw Error('Location lookup unavailable');
          return response.json() as Promise<Place>;
        }));
        setPlaces(found);
      } catch { if (!controller.signal.aborted) setStatus('Location lookup unavailable'); }
      try {
        const response = await fetch(`${api}/api/providers/weather?destination=${encodeURIComponent(destination)}&start_date=${startDate}&end_date=${endDate}`, { signal: controller.signal });
        if (response.ok) setWeather(await response.json() as Weather);
      } catch { /* Forecast availability is displayed below. */ }
    })();
    return () => controller.abort();
  }, [origin, destination, startDate, endDate]);
  const routePlaces = selectedDay ? dayPlaces : places;
  const routeKey = routePlaces.map(p => `${p.latitude},${p.longitude}`).join(';');
  useEffect(() => {
    const controller = new AbortController();
    (async () => {
      setRoute(null);
      if (routePlaces.length < 2) { setStatus(selectedDay ? 'Fewer than two sourced places on this day.' : 'Route locations unavailable.'); return; }
      setStatus('Calculating road route…');
      try {
        const response = await fetch(`${api}/api/providers/route`, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ coordinates: routePlaces.map(coords) }), signal: controller.signal });
        if (!response.ok) throw Error();
        setRoute(await response.json() as Route);
        setStatus('Road route from OSRM');
      } catch { if (!controller.signal.aborted) setStatus('Road route unavailable. Straight-line estimates shown below.'); }
    })();
    return () => controller.abort();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [routeKey, selectedDay]);
  const shown = selectedDay ? dayPlaces : attractions;
  const points = route?.geometry.length ? route.geometry : [...routePlaces.map(coords), ...shown.map(coords)];
  return <section className="map-section" aria-label="Trip route map">
    <div className="map-head"><div><h4>Routes & local places</h4><p>{status}</p></div>{route && <strong>{route.distance_km.toLocaleString()} km · {Math.round(route.duration_minutes)} min driving</strong>}</div>
    <div className="map-days"><button type="button" aria-pressed={!selectedDay} onClick={() => setSelectedDay(0)}>Trip overview</button>{itinerary.map(day => <button type="button" key={day.day} aria-pressed={selectedDay === day.day} onClick={() => setSelectedDay(day.day)}>Day {day.day}</button>)}</div>
    {selectedDay > 0 && !dayPlaces.length && <p className="map-note">This day has no activities linked to sourced coordinates.</p>}
    <div className="map-frame"><MapContainer center={points[0] || [20, 0]} zoom={3} scrollWheelZoom={false} aria-label="Interactive trip map"><TileLayer attribution='&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap contributors</a>' url="https://tile.openstreetmap.org/{z}/{x}/{y}.png"/><Fit points={points}/>{routePlaces.map((p, i) => <CircleMarker key={`route-${i}`} center={coords(p)} radius={8} pathOptions={{ color: '#076c72', fillColor: '#b1e1d4', fillOpacity: 1 }}><Popup>{p.name}</Popup></CircleMarker>)}{shown.map(p => <CircleMarker key={p.id || p.name} center={coords(p)} radius={6} pathOptions={{ color: '#e29e6d', fillColor: '#e29e6d', fillOpacity: 1 }}><Popup><strong>{p.name}</strong><p>{p.description}</p>{p.source?.url && <a href={p.source.url} target="_blank" rel="noreferrer">Source</a>}</Popup></CircleMarker>)}{route?.geometry.length ? <Polyline positions={route.geometry} pathOptions={{ color: '#077c88', weight: 4 }} /> : null}</MapContainer></div>
    {selectedDay > 0 && dayPlaces.length > 1 && <ol className="route-legs">{dayPlaces.slice(1).map((place, i) => <li key={place.id || place.name}>{dayPlaces[i].name} → {place.name}: {route?.legs_km[i] != null ? `${route.legs_km[i]} km road · ${Math.round(route.legs_minutes[i])} min driving` : `${km(dayPlaces[i], place).toFixed(1)} km straight-line estimate`}</li>)}</ol>}
    <small className="map-attribution">OpenStreetMap tiles · OSRM road routes when available. Route order groups linked places by proximity.</small>
    <div className="weather-summary"><strong>Weather outlook</strong>{weather?.days.length ? weather.days.map(day => <span key={day.date}>{day.date}: {day.min_c}–{day.max_c}°C, {day.condition}{day.precipitation_probability != null ? ` · ${day.precipitation_probability}% rain chance` : ''}</span>) : <span>Forecast unavailable for these dates or provider currently unavailable.</span>}<small>Forecast: <a href="https://open-meteo.com/" target="_blank" rel="noreferrer">Open-Meteo</a></small></div>
  </section>;
}
