import { describe, expect, it } from 'vitest';
import { orderedDayPlaces } from './mapOrder';

describe('daily map stops', () => {
  it('keeps marker and route waypoint order aligned with linked itinerary activities', () => {
    const places = [{ id: 'b', name: 'Beach' }, { id: 'm', name: 'Museum' }];
    const activities = [
      { attraction_id: 'm' }, { attraction_id: null },
      { attraction_id: 'b' }, { attraction_id: 'm' },
    ];
    expect(orderedDayPlaces(activities, places).map(place => place.id)).toEqual(['m', 'b', 'm']);
  });
});
