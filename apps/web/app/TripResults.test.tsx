import React from 'react';
import { render, screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import { readFileSync, unlinkSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import TripResults, { buildTripPdf, type PlanData, type TripInput } from './TripResults';

vi.mock('next/dynamic', () => ({ default: () => () => <div>Map fixture</div> }));

const unavailable = { amount: null, currency: 'INR', provenance: 'unavailable' };
const trip: TripInput = {
  origin: 'Mumbai, India', destination: 'Goa, India', start: '2027-01-01',
  end: '2027-01-02', budget: 15000, currency: 'INR', travelers: 1,
};
const result: PlanData = {
  mode: 'gemini', summary: 'Goa', agents: [
    { name: 'Budget optimization', status: 'unavailable', detail: 'No prices', provenance: 'unavailable' },
  ], itinerary: [], warnings: [], attractions: [],
  budget: {
    transportation: unavailable, accommodation: unavailable, food: unavailable,
    activities: unavailable, local_transport: unavailable, contingency: unavailable,
    total: unavailable, remaining: unavailable, over_budget: null,
    pricing_complete: false, unpriced_items: ['Transport fares'], alternatives: [],
  },
  transportation_options: [{ title: 'Fare unavailable', description: 'No quote', cost: unavailable }],
  accommodation_options: [{ title: 'Rate unavailable', description: 'No quote', cost: unavailable }],
  packing_checklist: [],
};

describe('Trip results with incomplete prices', () => {
  it('generates a valid PDF with coordinate links and unknown costs preserved', () => {
    const place = { id: 'beach', name: 'Palolem Beach', latitude: 15.0100, longitude: 74.0232, description: 'Coastal area', source: { label: 'OSM', url: 'https://www.openstreetmap.org/' } };
    const data = { ...result, origin_location: { id: 'origin', name: 'Mumbai', latitude: 19.076, longitude: 72.8777, description: '', source: { label: 'Photon' } }, destination_location: { id: 'destination', name: 'Goa', latitude: 15.2993, longitude: 74.124, description: '', source: { label: 'Photon' } }, attractions: [place], itinerary: [{ day: 1, date: '2027-01-01', title: 'Coastal day', activities: [{ title: 'Visit Palolem', description: 'Enjoy the shoreline', attraction_id: 'beach', start_time: '09:00', duration_minutes: 90 }], meals: ['Local cuisine'], route_optimization: { method: 'osrm_driving_matrix', original_distance_km: 18, optimized_distance_km: 12, original_duration_minutes: 40, optimized_duration_minutes: 29, source: { label: 'OSRM public driving distance matrix', url: 'https://project-osrm.org/docs/v5.24.0/api/#table-service' } } }] };
    const pdf = buildTripPdf(data, { ...trip, transportation: 'bus' }, {
      overview: { geometry: [[19.076,72.8777],[17.2,73.1],[15.2993,74.124]], distance_km: 590, duration_minutes: 780, legs_km: [590], legs_minutes: [780] },
      returning: { geometry: [[15.2993,74.124],[17.2,73.1],[19.076,72.8777]], distance_km: 590, duration_minutes: 780, legs_km: [590], legs_minutes: [780] },
      daily: { 1: { geometry: [[15.01,74.0232],[15.04,74.05]], distance_km: 5.2, duration_minutes: 14, legs_km: [5.2], legs_minutes: [14] } },
    });
    const bytes = pdf.output('arraybuffer');
    expect(new TextDecoder().decode(bytes.slice(0, 5))).toBe('%PDF-');
    expect(bytes.byteLength).toBeGreaterThan(1500);
    expect(pdf.getNumberOfPages()).toBeGreaterThan(2);
    expect(new TextDecoder().decode(bytes)).toContain('https://www.google.com/maps/search/?api=1&query=15.01,74.0232');
    expect(new TextDecoder().decode(bytes)).toContain('https://www.google.com/maps/dir/?api=1&origin=19.076%2C72.8777&destination=15.2993%2C74.124&travelmode=transit');
    const pdfText = (pdf as unknown as { internal: { pages: string[][] } }).internal.pages.flat().join('\n');
    expect(pdfText).toContain('Flexible stop order compared using OSRM driving distances.');
    expect(pdfText).toContain('Original order: 18 km');
    expect(pdfText).toContain('selected order: 12 km');
    expect(pdfText).toContain('TripMind AI | Developed by Priyam');
    const verifyPath = process.env.PDF_VERIFY_OUT;
    const path = verifyPath || join(tmpdir(), `tripmind-export-${Date.now()}.pdf`);
    try {
      writeFileSync(path, new Uint8Array(bytes));
      expect(new TextDecoder().decode(readFileSync(path).subarray(0, 5))).toBe('%PDF-');
    } finally { if (!verifyPath) unlinkSync(path); }
  });

  it('never formats unknown costs as free or shows an affordability chart', () => {
    render(<TripResults result={result} trip={trip} comparison={null} compareBusy={false}
      budgetBusy={false} replanBusy={null} busy={false} replanText={{}}
      setReplanText={vi.fn()} recalculateBudget={vi.fn()} recalculateBudgetWithQuotes={vi.fn()} compareStyles={vi.fn()}
      applyStyle={vi.fn()} replanDay={vi.fn()}/>);
    expect(screen.getAllByText('Price unavailable').length).toBeGreaterThan(1);
    expect(screen.getAllByText('Unconfirmed').length).toBeGreaterThan(0);
    expect(screen.getByText('₹15,000')).toBeTruthy();
    expect(screen.queryByLabelText('Supported expense breakdown')).toBeNull();
    expect(screen.getAllByText('Budget optimization').some(node => node.parentElement?.textContent?.includes('unavailable'))).toBe(true);
    expect(screen.queryByText('₹0')).toBeNull();
  });
});
