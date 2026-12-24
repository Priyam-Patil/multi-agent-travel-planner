import React from 'react';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import LocationInput from './LocationInput';

describe('location suggestions', () => {
  afterEach(() => vi.unstubAllGlobals());

  it('normalizes whitespace, supports mixed case and selects canonical provider labels by keyboard', async () => {
    const fetchMock = vi.fn().mockResolvedValue({
      ok: true,
      json: async () => [{ id: 'osm:R:123', name: 'Goa', admin1: 'Goa', country: 'India', country_code: 'IN', latitude: 15.3, longitude: 74.08, source: { label: 'OpenStreetMap via Photon', provenance: 'verified_live' } }],
    });
    vi.stubGlobal('fetch', fetchMock);
    const onChange = vi.fn();
    render(<LocationInput label="Going to" name="destination" placeholder="Destination" value="  gOa  " onChange={onChange} />);

    await waitFor(() => expect(fetchMock).toHaveBeenCalledTimes(1));
    expect(fetchMock.mock.calls[0][0]).toContain('query=gOa');
    const input = screen.getByRole('combobox', { name: /going to/i });
    fireEvent.keyDown(input, { key: 'ArrowDown' });
    fireEvent.keyDown(input, { key: 'Enter' });
    expect(onChange).toHaveBeenCalledWith('Goa, Goa, India', expect.objectContaining({latitude:15.3,longitude:74.08}));
  });

  it('shows empty states for provider results without fabricating a location', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue({ ok: true, json: async () => [] }));
    render(<LocationInput label="Leaving from" name="origin" placeholder="Origin" value="Xyzq" onChange={() => undefined} />);
    expect(await screen.findByText('No matching locations found.')).toBeTruthy();
    expect(screen.queryByRole('option')).toBeNull();
  });
});
