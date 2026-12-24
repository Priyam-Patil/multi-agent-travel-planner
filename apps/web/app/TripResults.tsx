'use client';

import dynamic from 'next/dynamic';
import { useRef, useState } from 'react';
import { AlertCircle, CalendarDays, Check, Download, MapPin, Users, Wallet } from 'lucide-react';
import { jsPDF } from 'jspdf';
import autoTable from 'jspdf-autotable';

const DailyMap = dynamic(() => import('./DailyMap'), { ssr: false, loading: () => <div className="map-loading">Loading map…</div> });

type Money = { amount: number | null; currency: string; provenance?: string };
type Source = { label: string; url?: string | null };
type Budget = {
  transportation: Money; accommodation: Money; food: Money; activities: Money;
  local_transport: Money; contingency: Money; total: Money; remaining: Money;
  shortfall?: Money; per_traveler?: Money; daily_estimate?: Money;
  utilization_percent?: number | null; over_budget: boolean | null; alternatives: string[];
  pricing_complete?: boolean; unpriced_items?: string[];
  exchange_rate?: number | null; exchange_rate_date?: string | null;
  known_subtotal?: Money;
  allocations?: { category: string; amount: number; per_traveler: number; currency: string; share_percent: number; basis: string }[];
  allocation_total?: number | null;
};
type Place = { id?: string | null; name: string; latitude: number; longitude: number; description: string; category?: string; source: Source };
type Day = { day: number; date: string; title: string; activities: {
  title: string; description: string; attraction_id?: string | null;
  start_time?: string | null; duration_minutes?: number; source?: Source;
}[]; meals?: string[]; notes?: string[]; route_optimization?: { method: string; original_distance_km: number; optimized_distance_km: number; original_duration_minutes: number; optimized_duration_minutes: number; source: Source } | null };
type Option = { title: string; description: string; cost: Money; resource_url?: string | null; resource_label?: string | null };
type Weather = { days: { date: string; min_c: number | null; max_c: number | null; precipitation_probability: number | null; condition: string }[] };
type RoadRoute = { geometry: [number, number][]; distance_km: number; duration_minutes: number; legs_km: number[]; legs_minutes: number[]; source?: Source };
export type PlanData = {
  mode: string; summary: string; agents: { name: string; status: string; detail: string; provenance: string }[];
  itinerary: Day[]; budget: Budget; warnings: { code?: string; message: string; severity: string }[];
  attractions: Place[]; transportation_options: Option[]; accommodation_options: Option[];
  discovered_stays?: { id: string; name: string; category: string; latitude: number; longitude: number; nearest_plan_place?: string | null; distance_to_plan_km?: number | null; source: { url?: string | null } }[];
  packing_checklist: string[]; sources?: Source[];
  origin_location?: Place | null; destination_location?: Place | null; weather?: Weather | null;
};
export type TripInput = { origin: string; destination: string; start: string; end: string; budget: number; currency: string; travelers: number; transportation?: string };
export type StyleOption = { style: string; budget: Budget };

function money(value: number | null | undefined, currency: string) {
  if (value == null) return 'Price unavailable';
  return new Intl.NumberFormat(currency === 'INR' ? 'en-IN' : 'en-US', {
    style: 'currency', currency, minimumFractionDigits: 0, maximumFractionDigits: 2,
  }).format(value);
}
const mapsUrl = (lat: number, lon: number) => `https://www.google.com/maps/search/?api=1&query=${lat},${lon}`;
const routeUrl = (places: Place[], mode: 'driving' | 'transit' = 'driving') => {
  if (places.length < 2) return '';
  const origin = `${places[0].latitude},${places[0].longitude}`;
  const destination = `${places.at(-1)!.latitude},${places.at(-1)!.longitude}`;
  const waypoints = places.slice(1, -1).slice(0, 9).map(p => `${p.latitude},${p.longitude}`).join('|');
  return `https://www.google.com/maps/dir/?api=1&origin=${encodeURIComponent(origin)}&destination=${encodeURIComponent(destination)}${waypoints ? `&waypoints=${encodeURIComponent(waypoints)}` : ''}&travelmode=${mode}`;
};
async function getRoadRoute(places: Place[]): Promise<RoadRoute | null> {
  if (places.length < 2) return null;
  try {
    const response = await fetch(`${process.env.NEXT_PUBLIC_API_URL || 'http://localhost:8000'}/api/providers/route`, {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ coordinates: places.map(p => [p.latitude, p.longitude]) }),
      signal: AbortSignal.timeout(8000),
    });
    if (!response.ok) return null;
    const route = await response.json() as RoadRoute;
    return route.geometry.length >= 2 ? route : null;
  } catch { return null; }
}
const safeFilename = (value: string) => value.normalize('NFKD').replace(/[^\w.-]+/g, '-').replace(/-+/g, '-').replace(/^-|-$/g, '').slice(0, 150);
const pdfMoney = (value: number | null | undefined, currency: string) => value == null ? 'Unavailable' : `${currency} ${new Intl.NumberFormat(currency === 'INR' ? 'en-IN' : 'en-US', { minimumFractionDigits: 0, maximumFractionDigits: 2 }).format(value)}`;

export function buildTripPdf(result: PlanData, trip: TripInput, routes: { overview?: RoadRoute | null; returning?: RoadRoute | null; daily?: Record<number, RoadRoute | null> } = {}) {
  const doc = new jsPDF({ unit: 'mm', format: 'a4', compress: true });
  const left = 15, right = 195;
  const navy: [number, number, number] = [18, 48, 71];
  const teal: [number, number, number] = [15, 118, 110];
  const blue: [number, number, number] = [2, 132, 199];
  let y = 18;
  const pageRoom = (height = 12) => { if (y + height > 274) { doc.addPage(); y = 18; } };
  const heading = (text: string, level = 1) => {
    pageRoom(level === 1 ? 18 : 12);
    doc.setTextColor(...(level === 1 ? navy : teal));
    doc.setFont('helvetica', 'bold'); doc.setFontSize(level === 1 ? 16 : 11);
    doc.text(text, left, y); y += level === 1 ? 9 : 6;
  };
  const paragraph = (text: string, size = 9, color: [number, number, number] = navy) => {
    doc.setFont('helvetica', 'normal'); doc.setFontSize(size); doc.setTextColor(...color);
    const lines = doc.splitTextToSize(text || 'Unavailable', right - left);
    pageRoom(lines.length * 4.5 + 3); doc.text(lines, left, y); y += lines.length * 4.5 + 3;
  };
  const table = (head: string[], body: string[][]) => {
    autoTable(doc, { startY: y, head: [head], body, margin: { left, right: 15, bottom: 18 },
      styles: { font: 'helvetica', fontSize: 8, cellPadding: 2.5, textColor: navy, overflow: 'linebreak' },
      headStyles: { fillColor: [232, 243, 241], textColor: navy, fontStyle: 'bold' },
      alternateRowStyles: { fillColor: [250, 252, 250] }, rowPageBreak: 'avoid',
    });
    y = (doc as jsPDF & { lastAutoTable?: { finalY: number } }).lastAutoTable?.finalY ? (doc as jsPDF & { lastAutoTable: { finalY: number } }).lastAutoTable.finalY + 7 : y + 8;
  };
  const link = (label: string, url: string) => {
    try { if (!['https:', 'http:'].includes(new URL(url).protocol)) return; } catch { return; }
    pageRoom(8); doc.setFont('helvetica', 'normal'); doc.setFontSize(8); doc.setTextColor(...blue);
    const lines = doc.splitTextToSize(label, right - left);
    doc.text(lines, left, y);
    lines.forEach((line: string, i: number) => doc.link(left, y - 3.2 + i * 4, Math.max(8, Math.min(right - left, doc.getTextWidth(line))), 4, { url }));
    y += lines.length * 4 + 2;
  };
  const routeDiagram = (places: Place[], title: string, route?: RoadRoute | null) => {
    pageRoom(55);
    heading(title, 2);
    const geometry = route?.geometry || [];
    if (!places.length && geometry.length < 2) { paragraph('Coordinate diagram unavailable: validated coordinates were not provided.', 8); return; }
    const x0 = left + 5, x1 = right - 5, top = y + 5, bottom = y + 33;
    const longs = [...places.map(p => p.longitude), ...geometry.map(p => p[1])], lats = [...places.map(p => p.latitude), ...geometry.map(p => p[0])];
    const minLon = Math.min(...longs), maxLon = Math.max(...longs), minLat = Math.min(...lats), maxLat = Math.max(...lats);
    const project = (lat: number, lon: number) => [x0 + (maxLon === minLon ? .5 : (lon - minLon) / (maxLon - minLon)) * (x1 - x0), bottom - (maxLat === minLat ? .5 : (lat - minLat) / (maxLat - minLat)) * (bottom - top)] as const;
    const pts = places.map(p => project(p.latitude, p.longitude));
    doc.setDrawColor(...blue); doc.setLineWidth(1.1);
    const line = geometry.length >= 2 ? geometry.map(([lat, lon]) => project(lat, lon)) : pts;
    for (let i = 1; i < line.length; i++) doc.line(line[i - 1][0], line[i - 1][1], line[i][0], line[i][1]);
    pts.forEach(([x, py], i) => { doc.setFillColor(...teal); doc.circle(x, py, 3.3, 'F'); doc.setTextColor(255,255,255); doc.setFont('helvetica','bold'); doc.setFontSize(7); doc.text(String(i + 1), x, py + 1, { align: 'center' }); });
    y = bottom + 6;
    paragraph(route ? `OSRM public driving geometry · ${route.distance_km} km · ${Math.round(route.duration_minutes)} min estimated driving. Not a bus, train, flight or walking schedule.` : 'Coordinate-based ordered stops · not a road route; driving geometry unavailable.', 7, [73, 102, 117]);
    places.forEach((place, i) => link(`${i + 1}. ${place.name} · ${place.latitude.toFixed(5)}, ${place.longitude.toFixed(5)}`, mapsUrl(place.latitude, place.longitude)));
  };
  const placeFor = (activity: Day['activities'][number]) => result.attractions.find(p => p.id && p.id === activity.attraction_id);

  doc.setFillColor(255, 247, 237); doc.rect(0, 0, 210, 49, 'F');
  doc.setTextColor(...teal); doc.setFont('helvetica', 'bold'); doc.setFontSize(9); doc.text('TRIPMIND AI  ·  COASTAL ADVENTURE', left, y); y += 10;
  doc.setTextColor(...navy); doc.setFontSize(22); doc.text(doc.splitTextToSize(`${trip.origin} to ${trip.destination}`, right - left), left, y); y += 12;
  paragraph(`${trip.start} to ${trip.end} · ${result.itinerary.length} days · ${Math.max(0, result.itinerary.length - 1)} nights · ${trip.travelers} traveller${trip.travelers === 1 ? '' : 's'} · Budget ${pdfMoney(trip.budget, trip.currency)}`, 10, navy);
  paragraph(result.summary, 9); y += 2;

  heading('Journey overview');
  const journey = [result.origin_location, result.destination_location].filter((p): p is Place => !!p);
  routeDiagram(journey, 'Origin to destination route diagram', routes.overview);
  if (journey.length === 2) {
    if (routes.overview) paragraph(`Outbound driving estimate: ${routes.overview.distance_km} km, about ${Math.round(routes.overview.duration_minutes)} minutes. No bus/rail timetable, fare or traffic guarantee is implied.${trip.transportation && trip.transportation !== 'car' ? ` This is only a driving reference for the selected ${trip.transportation} preference.` : ''}`, 8);
    const transitMode = trip.transportation === 'bus' || trip.transportation === 'train';
    link(transitMode ? 'Open public transit directions in Google Maps · services vary' : 'Open driving route in Google Maps', routeUrl(journey, transitMode ? 'transit' : 'driving'));
    const reverseJourney = [journey[1], journey[0]];
    routeDiagram(reverseJourney, 'Return route diagram', routes.returning);
    if (routes.returning) paragraph(`Return driving estimate: ${routes.returning.distance_km} km · about ${Math.round(routes.returning.duration_minutes)} minutes. Driving reference only; no service schedule or fare is implied.`, 8);
    link(transitMode ? 'Open return public transit directions in Google Maps · services vary' : 'Open return driving route in Google Maps', routeUrl(reverseJourney, transitMode ? 'transit' : 'driving'));
    if (routes.overview || routes.returning) link('OSRM routing service attribution', 'https://project-osrm.org/docs/v5.24.0/api/');
  }
  heading('Transportation');
  if (result.transportation_options.length) table(['Option', 'Estimate', 'Details'], result.transportation_options.map(o => [o.title, pdfMoney(o.cost.amount, o.cost.currency), `${o.description}${o.resource_url ? `\n${o.resource_url}` : ''}`])); else paragraph('Transportation recommendations unavailable.');
  result.transportation_options.forEach(o => { if (o.resource_url) link(o.resource_label || `${o.title} details`, o.resource_url); });
  heading('Accommodation');
  if (result.accommodation_options.length) table(['Option', 'Estimate', 'Details'], result.accommodation_options.map(o => [o.title, pdfMoney(o.cost.amount, o.cost.currency), `${o.description}${o.resource_url ? `\n${o.resource_url}` : ''}`])); else paragraph('Accommodation recommendations unavailable.');
  result.accommodation_options.forEach(o => { if (o.resource_url) link(o.resource_label || `${o.title} details`, o.resource_url); });
  result.discovered_stays?.forEach(stay => { paragraph(`${stay.name} · ${stay.category.replace('_', ' ')} · price and availability unverified${stay.nearest_plan_place && stay.distance_to_plan_km != null ? ` · ${stay.distance_to_plan_km} km straight-line from ${stay.nearest_plan_place}` : ''}`, 8); link('Open mapped location', mapsUrl(stay.latitude, stay.longitude)); if (stay.source.url) link('OpenStreetMap listing', stay.source.url); });
  heading('Attractions and local places');
  result.attractions.forEach(place => { paragraph(`${place.name}${place.category ? ` · ${place.category}` : ''}: ${place.description}`, 8); link(`Navigate to ${place.name}`, mapsUrl(place.latitude, place.longitude)); if (place.source.url) link(`${place.source.label} source`, place.source.url); });

  heading('Budget breakdown');
  const b = result.budget;
  const hasPricedExpense = [b.transportation, b.accommodation, b.food, b.activities, b.local_transport].some(item => item.amount !== null && item.provenance !== 'inapplicable');
  paragraph(result.budget.pricing_complete ? 'Complete estimate; applicable planning reserve included.' : `${hasPricedExpense ? 'Partial user-entered subtotal only.' : 'No expenses priced yet.'} Affordability is unconfirmed; unknown expenses are not zero.`, 8, [73,102,117]);
  table(['Category', 'Amount', 'Provenance'], [
    ['Transportation', pdfMoney(b.transportation.amount,b.transportation.currency), b.transportation.provenance || 'Unavailable'],
    ['Accommodation', pdfMoney(b.accommodation.amount,b.accommodation.currency), b.accommodation.provenance || 'Unavailable'],
    ['Food', pdfMoney(b.food.amount,b.food.currency), b.food.provenance || 'Unavailable'],
    ['Activities', pdfMoney(b.activities.amount,b.activities.currency), b.activities.provenance || 'Unavailable'],
    ['Local transportation', pdfMoney(b.local_transport.amount,b.local_transport.currency), b.local_transport.provenance || 'Unavailable'],
    ['Contingency', pdfMoney(b.contingency.amount,b.contingency.currency), b.contingency.provenance || 'Planning reserve'],
    [hasPricedExpense ? 'User-entered known subtotal' : 'Expenses priced', hasPricedExpense ? pdfMoney(b.known_subtotal?.amount,b.known_subtotal?.currency || b.total.currency) : 'No expenses priced yet', hasPricedExpense ? 'User-entered quotes' : 'Unknown is not zero'],
    ['Estimated total', pdfMoney(b.pricing_complete ? b.total.amount : null,b.total.currency), b.pricing_complete ? 'Complete estimate' : 'Unavailable · incomplete'],
  ]);
  if (b.allocations?.length) {
    heading('Recommended budget allocation', 2);
    paragraph('Spending targets split from your budget; they are not market prices or proof of affordability.', 8, [73,102,117]);
    table(['Target', 'Total', 'Per traveller', 'Share'], b.allocations.map(a => [a.category.replaceAll('_', ' '), pdfMoney(a.amount, a.currency), pdfMoney(a.per_traveler, a.currency), `${a.share_percent}%`]));
  }
  paragraph(`Unpriced items: ${b.unpriced_items?.join(', ') || 'None reported'}. ${b.over_budget === null ? 'Affordability unconfirmed.' : b.over_budget ? `Estimated shortfall: ${pdfMoney(b.shortfall?.amount,b.total.currency)}.` : `Estimated remaining: ${pdfMoney(b.remaining.amount,b.total.currency)}.`}`, 8);
  heading('Budget Rescue suggestions', 2); (b.alternatives.length ? b.alternatives : ['No suggestions supplied.']).forEach(x => paragraph(`• ${x}`, 8));

  result.itinerary.forEach(day => {
    doc.addPage(); y = 18; heading(`Day ${day.day} · ${day.date}`); heading(day.title, 2);
    const stops = day.activities.map(placeFor).filter((p): p is Place => !!p);
    routeDiagram(stops, 'Daily ordered route diagram', routes.daily?.[day.day]);
    if (day.route_optimization) {
      const optimization = day.route_optimization;
      paragraph(`Flexible stop order compared using OSRM driving distances. Original order: ${optimization.original_distance_km} km / ${Math.round(optimization.original_duration_minutes)} min; selected order: ${optimization.optimized_distance_km} km / ${Math.round(optimization.optimized_duration_minutes)} min. These are modelled driving estimates, not a timetable.`, 8);
      if (optimization.source.url) link(optimization.source.label, optimization.source.url);
    }
    if (stops.length >= 2) {
      const dayRoute = routes.daily?.[day.day];
      if (dayRoute) paragraph(`Ordered OSRM driving legs: ${dayRoute.distance_km} km total · ${Math.round(dayRoute.duration_minutes)} minutes estimated driving.`, 8);
      link(`Open Day ${day.day} ordered driving route in Google Maps`, routeUrl(stops));
    }
    table(['Time', 'Activity', 'Duration', 'Details'], day.activities.map(a => {
      const place = placeFor(a);
      return [a.start_time ? `Suggested local ${a.start_time}` : 'Flexible · timing unconfirmed', a.title, a.duration_minutes ? `${a.duration_minutes} min` : 'Unavailable', `${a.description}${place ? `\n${place.name} · ${place.latitude.toFixed(5)}, ${place.longitude.toFixed(5)}` : ''}${a.source?.label ? `\n${a.source.label}` : '\nAI suggestion · details unverified'}`];
    }));
    day.activities.map(placeFor).filter((p): p is Place => !!p).forEach(p => link(`Navigate to ${p.name}`, mapsUrl(p.latitude,p.longitude)));
    if (day.meals?.length) { heading('Food recommendations · AI suggestions', 2); paragraph('Cuisine ideas are not restaurant listings; venue, opening hours, prices and availability are unverified.', 7, [73,102,117]); day.meals.forEach(item => paragraph(`• ${item}`, 8)); }
    if (day.notes?.length) { heading('Practical notes', 2); day.notes.forEach(item => paragraph(`• ${item}`, 8)); }
  });
  doc.addPage(); y = 18; heading('Weather');
  if (result.weather?.days.length) table(['Date','Conditions','Low / high','Rain chance'], result.weather.days.map(d => [d.date,d.condition,`${d.min_c ?? 'Unavailable'}°C / ${d.max_c ?? 'Unavailable'}°C`,d.precipitation_probability == null ? 'Unavailable' : `${d.precipitation_probability}%`])); else paragraph('Forecast unavailable for these dates.');
  heading('Packing checklist'); (result.packing_checklist.length ? result.packing_checklist : ['Checklist unavailable.']).forEach(x => paragraph(`• ${x}`, 8));
  heading('Travel tips and planning notes'); (result.warnings.length ? result.warnings.map(w=>w.message) : ['AI itinerary details are suggestions. Reconfirm current opening hours, availability and booking terms.']).forEach(x => paragraph(`• ${x}`, 8));
  heading('Source references'); (result.sources||[]).filter(s=>s.url).forEach(s=>link(s.label,s.url!));
  paragraph('This report uses the displayed plan. Export did not request new AI output. Provider information and freshness may change.', 8, [73,102,117]);

  const pages = doc.getNumberOfPages();
  for (let page = 1; page <= pages; page++) {
    doc.setPage(page); doc.setDrawColor(200,220,218); doc.line(left, 282, right, 282);
    doc.setTextColor(...navy); doc.setFont('helvetica','normal'); doc.setFontSize(8);
    doc.text('TripMind AI | Developed by Priyam', left, 288);
    doc.text(`Page ${page} of ${pages}`, right, 288, { align: 'right' });
  }
  return doc;
}

function PlaceCard({ place }: { place: Place }) {
  return <article><MapPin size={18}/><strong>{place.name}</strong>
    {place.category && <p>{place.category}</p>}
    {place.description && <details><summary>Details</summary><p>{place.description}</p></details>}
    {place.source.url && <a href={place.source.url} target="_blank" rel="noopener noreferrer">{place.source.label} source</a>}
  </article>;
}

export default function TripResults({ result, trip, comparison, compareBusy, budgetBusy, replanBusy, busy, replanText, setReplanText, recalculateBudget, recalculateBudgetWithQuotes, compareStyles, applyStyle, replanDay }: {
  result: PlanData; trip: TripInput; comparison: StyleOption[] | null;
  compareBusy: boolean; budgetBusy: boolean; replanBusy: number | null; busy: boolean;
  replanText: Record<number, string>; setReplanText: (value: Record<number, string>) => void;
  recalculateBudget: (amount: number) => void; recalculateBudgetWithQuotes: (amount: number, quotes: Record<string,string>) => Promise<boolean>; compareStyles: () => void; applyStyle: (style: string) => void; replanDay: (day: number) => void;
}) {
  const [budgetInput, setBudgetInput] = useState(String(trip.budget));
  const [quotes, setQuotes] = useState<Record<string, string>>({});
  const [pdfBusy, setPdfBusy] = useState(false);
  const [pdfError, setPdfError] = useState('');
  const pdfSubmitting = useRef(false);
  async function downloadPdf() {
    if (pdfSubmitting.current) return;
    pdfSubmitting.current = true;
    setPdfBusy(true); setPdfError('');
    try {
      const journey = [result.origin_location, result.destination_location].filter((p): p is Place => !!p);
      const overview = await getRoadRoute(journey);
      const returning = journey.length === 2 ? await getRoadRoute([journey[1], journey[0]]) : null;
      const days = result.itinerary.map(day => day.activities.flatMap(activity => {
        const place = activity.attraction_id && result.attractions.find(item => item.id === activity.attraction_id);
        return place ? [place] : [];
      }));
      const daily: Record<number, RoadRoute | null> = {};
      let cursor = 0;
      const workers = Array.from({ length: Math.min(3, days.length) }, async () => {
        while (cursor < days.length) {
          const index = cursor++;
          daily[result.itinerary[index].day] = await getRoadRoute(days[index]);
        }
      });
      await Promise.all(workers);
      const pdf = buildTripPdf(result, trip, { overview, returning, daily });
      const filename = safeFilename(`TripMind-AI-${trip.origin}-to-${trip.destination}-${trip.start}`) || 'TripMind-AI-Trip-Plan';
      pdf.save(`${filename}.pdf`);
    } catch (error) {
      setPdfError(error instanceof Error ? error.message : 'PDF report could not be prepared.');
    } finally {
      pdfSubmitting.current = false;
      setPdfBusy(false);
    }
  }
  const b = result.budget;
  const hasPricedExpense = [b.transportation, b.accommodation, b.food, b.activities, b.local_transport].some(item => item.amount !== null && item.provenance !== 'inapplicable');
  const pricedTotal = b.pricing_complete ? b.total.amount : null;
  const currency = b.total.currency;
  const days = result.itinerary.length;
  const nights = Math.max(0, days - 1);
  const parts = [
    ['Transport', b.transportation.amount], ['Stay', b.accommodation.amount],
    ['Food', b.food.amount], ['Activities', b.activities.amount],
    ['Local travel', b.local_transport.amount], ['Contingency', b.contingency.amount],
  ] as const;
  const uniqueSources = [...new Map((result.sources || []).filter(source => source.url).map(source => [source.url, source])).values()];
  return <div className="result-dashboard" aria-label="Travel plan">
    <div className="result-heading"><span className="plan-pill">AI SUGGESTED PLAN</span><h3>{trip.origin} → {trip.destination}</h3><p>{trip.start} to {trip.end} · {days} day{days === 1 ? '' : 's'}, {nights} night{nights === 1 ? '' : 's'} · {trip.travelers} traveller{trip.travelers === 1 ? '' : 's'}</p><p className="result-caption">Review sourced places and suggestions before making reservations.</p><button type="button" className="pdf-download" disabled={pdfBusy} onClick={downloadPdf}><Download size={18}/>{pdfBusy?'Preparing PDF…':'Download Trip Plan (PDF)'}</button>{pdfError&&<p role="alert" className="pdf-error">{pdfError}</p>}</div>
    <div className="overview-grid">
      <div><Wallet size={19}/><small>Trip budget</small><strong>{money(trip.budget, trip.currency)}</strong></div>
      <div><AlertCircle size={19}/><small>{pricedTotal == null ? 'Trip cost' : 'Supported expenses'}</small><strong>{money(pricedTotal, currency)}</strong></div>
      <div className={b.over_budget ? 'over' : ''}><Wallet size={19}/><small>{pricedTotal == null ? 'Affordability' : (b.over_budget ? 'Estimated shortfall' : 'Allowance left')}</small><strong>{pricedTotal == null ? 'Unconfirmed' : money(b.over_budget ? b.shortfall?.amount : b.remaining.amount, currency)}</strong></div>
      <div><CalendarDays size={19}/><small>Duration</small><strong>{days} days · {nights} nights</strong></div>
      <div><Users size={19}/><small>Travellers</small><strong>{trip.travelers}</strong></div>
    </div>
    <section className="dashboard-section">
      <div className="dashboard-section-head"><h4>Budget outlook</h4><span>{pricedTotal == null ? 'Incomplete · prices unavailable' : `${b.utilization_percent?.toFixed(0) ?? Math.round(pricedTotal / trip.budget * 100)}% of budget`}</span></div>
      <p className="estimate-notice">{pricedTotal == null ? `${hasPricedExpense ? `Known quoted subtotal: ${money(b.known_subtotal?.amount, currency)}. ` : 'No expenses priced yet. '}Unallocated budget: ${money(b.remaining.amount, currency)}. ${b.contingency.amount == null ? '' : `Partial planning reserve on known quotes: ${money(b.contingency.amount, currency)}. `}Unknown: ${b.unpriced_items?.join(', ') || 'none'}. These figures do not confirm affordability.` : 'Costs use the expense quotes you entered and a style-based contingency.'}</p>
      {!!b.allocations?.length && <div className="allocation-panel"><h5>Suggested spending targets <small>not market prices</small></h5><p>These targets divide your entered budget using trip length, traveller count, transport, stay preference and trip style. Check actual prices before booking.</p><div className="budget-bars">{b.allocations.map(a=><div key={a.category}><span>{a.category.replaceAll('_',' ')}</span><div className="budget-track"><i style={{width:`${a.share_percent}%`}}/></div><b>{money(a.amount,a.currency)} <small>· {money(a.per_traveler,a.currency)}/traveller</small></b></div>)}</div><small>Total targets {money(b.allocation_total,currency)} · equals the budget; affordability remains unconfirmed until expenses are priced.</small></div>}
      {pricedTotal != null && <><div className="budget-bars" aria-label="Supported expense breakdown">{parts.map(([label, amount]) => <div key={label}><span>{label}</span><div className="budget-track"><i style={{ width: `${amount == null || pricedTotal === 0 ? 0 : Math.min(100, amount / pricedTotal * 100)}%` }}/></div><b>{money(amount, currency)}</b></div>)}</div><div className="budget-meta"><span>Per traveller <b>{money(b.per_traveler?.amount, currency)}</b></span><span>Average daily food, activities & local travel <b>{money(b.daily_estimate?.amount, currency)}</b></span></div></>}
      {b.exchange_rate_date && <small className="fx-note">FX reference {b.exchange_rate_date} · {b.exchange_rate?.toPrecision(4)} per base unit via Frankfurter</small>}
      <details className="quote-editor"><summary>Refine with expense quotes</summary><p>Optional trip totals in {currency}. Blank means unknown; zero is a quote for a free expense.</p><div className="quote-grid">{(['transportation','accommodation','food','activities','local_transport'] as const).map((category)=><label key={category}>{category.replace('_',' ')}<input type="number" min="0" max="1000000" step="0.01" value={quotes[category] ?? ''} onChange={e=>setQuotes({...quotes,[category]:e.target.value})} placeholder="Unknown"/></label>)}</div><div className="quote-actions"><button type="button" className="secondary" disabled={budgetBusy} onClick={()=>recalculateBudgetWithQuotes(Number(budgetInput),quotes)}>{budgetBusy?'Updating…':'Update budget'}</button><button type="button" className="secondary" disabled={budgetBusy} onClick={async()=>{if(await recalculateBudgetWithQuotes(Number(budgetInput),{}))setQuotes({});}}>{budgetBusy?'Updating…':'Clear all quotes'}</button></div></details>
      <form className="replan-control" onSubmit={e => { e.preventDefault(); recalculateBudget(Number(budgetInput)); }}><label>Trip budget ({currency}) <input type="number" min="1" max="1000000" step="0.01" required value={budgetInput} onChange={e => setBudgetInput(e.target.value)}/></label><button type="submit" className="secondary" disabled={budgetBusy}>{budgetBusy ? 'Recalculating…' : 'Recalculate budget'}</button></form>
    </section>
    <section className="dashboard-section"><h4>Day by day</h4><div className="day-list">{result.itinerary.map(day => <article key={day.day}><span>DAY {day.day} · {day.date}</span><h4>{day.title}</h4>{day.route_optimization && <p className="route-optimization-note">OSRM driving estimate: flexible stops reordered from {day.route_optimization.original_distance_km} km to {day.route_optimization.optimized_distance_km} km. Suggested times were recalculated; actual route may vary.</p>}<div className="activity-list">{day.activities.map((activity, index) => <div key={`${activity.title}-${index}`}><time>{activity.start_time ? `Suggested ${activity.start_time.slice(0, 5)}` : 'Flexible · arrival/departure timing unconfirmed'}</time><div><strong>{activity.title}</strong><p>{activity.description}</p>{activity.duration_minutes && <small>About {activity.duration_minutes} min</small>}{(() => { const place = result.attractions.find(p => p.id && p.id === activity.attraction_id); return place?.source.url ? <a className="activity-source" href={place.source.url} target="_blank" rel="noopener noreferrer">Sourced place · {place.source.label}; activity details are AI suggestions</a> : <small>AI suggestion · place details unverified</small>; })()}</div></div>)}</div>{day.meals?.length ? <p className="day-meals"><b>AI cuisine ideas (venues, hours and prices unverified):</b> {day.meals.join(' · ')}</p> : null}{day.notes?.length ? <details><summary>Practical notes</summary><ul>{day.notes.map((note, i) => <li key={i}>{note}</li>)}</ul></details> : null}<div className="replan-control"><input aria-label={`Change request for day ${day.day}`} value={replanText[day.day] || ''} onChange={e => setReplanText({ ...replanText, [day.day]: e.target.value })} placeholder="Change this day, e.g. more indoor activities"/><button type="button" className="secondary" disabled={replanBusy === day.day || busy} onClick={() => replanDay(day.day)}>{replanBusy === day.day ? 'Regenerating…' : 'Regenerate day'}</button></div></article>)}</div></section>
    <DailyMap origin={trip.origin} destination={trip.destination} startDate={trip.start} endDate={trip.end} attractions={result.attractions} itinerary={result.itinerary} originLocation={result.origin_location} destinationLocation={result.destination_location} weatherData={result.weather} transportation={trip.transportation}/>
    <div className="result-columns"><section className="dashboard-section"><h4>Getting there</h4>{result.transportation_options.map(option => <div className="option-card" key={option.title}><strong>{option.title}</strong><p>{option.description}</p><b>{money(option.cost.amount, option.cost.currency)}</b>{option.resource_url && <a href={option.resource_url} target="_blank" rel="noopener noreferrer">{option.resource_label || 'Compare routes'}</a>}</div>)}</section><section className="dashboard-section"><h4>Where to stay</h4>{result.accommodation_options.map(option => <div className="option-card" key={option.title}><strong>{option.title}</strong><p>{option.description}</p><b>{money(option.cost.amount, option.cost.currency)}</b>{option.resource_url && <a href={option.resource_url} target="_blank" rel="noopener noreferrer">{option.resource_label || 'Search stays'}</a>}</div>)}</section></div>
    {!!result.discovered_stays?.length && <section className="dashboard-section"><h4>Mapped stays nearby</h4><p>OpenStreetMap properties ranked by stay type and distance to linked itinerary places. Rates, room capacity and availability are unknown.</p><div className="attraction-list">{result.discovered_stays.slice(0, 6).map(stay => <article key={stay.id}><strong>{stay.name}</strong><p>{stay.category.replace('_', ' ')}{stay.nearest_plan_place && stay.distance_to_plan_km != null ? ` · ${stay.distance_to_plan_km} km straight-line from ${stay.nearest_plan_place}` : ''}</p><a href={mapsUrl(stay.latitude, stay.longitude)} target="_blank" rel="noopener noreferrer">Open mapped location</a>{stay.source.url && <a href={stay.source.url} target="_blank" rel="noopener noreferrer">OpenStreetMap listing</a>}</article>)}</div></section>}
    {result.attractions.length > 0 && <section className="dashboard-section">
      <h4>Places near {result.destination_location?.name || trip.destination}</h4>
      <div className="attraction-list">{result.attractions.slice(0, 6).map(place =>
        <PlaceCard key={place.id || place.name} place={place}/>
      )}</div>
      {result.attractions.length > 6 && <details className="more-places"><summary>More nearby places ({result.attractions.length - 6})</summary>
        <div className="attraction-list">{result.attractions.slice(6).map(place =>
          <PlaceCard key={place.id || place.name} place={place}/>
        )}</div>
      </details>}
    </section>}
    <section className="dashboard-section"><h4>Adjust your plan</h4>{b.alternatives.length > 0 && <ul className="saving-list">{b.alternatives.map(item => <li key={item}>{item}</li>)}</ul>}<button type="button" className="secondary" disabled={compareBusy} onClick={compareStyles}>{compareBusy ? 'Comparing…' : 'Compare travel styles'}</button>{comparison && <div className="style-options">{comparison.map(option => <article key={option.style}><h4>{option.style}</h4><p>Transport {money(option.budget.transportation.amount, option.budget.total.currency)}</p><p>Stay {money(option.budget.accommodation.amount, option.budget.total.currency)}</p><p>Activities {money(option.budget.activities.amount, option.budget.total.currency)}</p><strong>{option.budget.pricing_complete ? `Total ${money(option.budget.total.amount, option.budget.total.currency)}` : "Budget incomplete · prices unavailable"}</strong>{option.budget.pricing_complete && <p>{option.budget.over_budget ? `Shortfall ${money(option.budget.shortfall?.amount, option.budget.total.currency)}` : `Remaining ${money(option.budget.remaining.amount, option.budget.total.currency)}`}</p>}<button type="button" className="secondary" disabled={busy} onClick={() => applyStyle(option.style)}>Apply this style</button></article>)}</div>}</section>
    <div className="result-columns"><section className="dashboard-section"><h4>Packing starters</h4><ul>{result.packing_checklist.map(item => <li key={item}>{item}</li>)}</ul></section><section className="dashboard-section"><h4>Planning checks</h4><div className="agent-summary">{result.agents.map(agent => <span key={agent.name} data-status={agent.status} title={agent.detail}>{agent.status === 'complete' ? <Check size={14}/> : <AlertCircle size={14}/>}<b>{agent.name}</b>: {agent.status}</span>)}</div>{result.warnings.filter(w => w.severity !== 'info' && w.code !== 'ESTIMATE_ASSUMPTIONS').map(w => <p className="warning" key={w.message}>{w.message}</p>)}</section></div>
    {!!result.sources?.some(source => source.url) && <section className="dashboard-section">
      <h4>Source references</h4><ul className="source-list">{uniqueSources.map((source, i) =>
        <li key={i}><a href={source.url || undefined} target="_blank" rel="noopener noreferrer">{source.label}</a></li>
      )}</ul>
    </section>}
  </div>;
}
