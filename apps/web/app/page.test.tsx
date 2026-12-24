import React from 'react';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import Home from './page';

describe('TripMind planner', () => {
  afterEach(() => vi.unstubAllGlobals());
  it('renders the accessible trip form and optional preferences', () => {
    render(React.createElement(Home));
    expect(screen.getByRole('heading', { name: /build your trip/i })).toBeTruthy();
    expect(screen.getByRole('button', { name: /build my trip/i })).toBeTruthy();
    expect(screen.getByLabelText(/leaving from/i)).toBeTruthy();
    expect(screen.getByRole('group', { name: /travel pace/i })).toBeTruthy();
    expect(screen.getByRole('group', { name: /trip style/i })).toBeTruthy();
    expect(screen.getByRole('link', { name: /tripmind ai/i }).getAttribute('href')).toBe('/');
    expect(screen.getByText('TripMind AI | Developed by Priyam')).toBeTruthy();
    const route = document.querySelector('.hero-route');
    expect(route?.getAttribute('aria-hidden')).toBe('true');
    expect(route?.querySelector('animateMotion')?.getAttribute('dur')).toBe('12s');
    expect(route?.querySelector('mpath')?.getAttribute('href')).toBe('#hero-route-path');
    expect(route?.querySelector('animateMotion')?.getAttribute('keyPoints')).toBe('0;1;0');
    expect(route?.querySelector('.road-surface')?.getAttribute('d')).toBe(route?.querySelector('#hero-route-path')?.getAttribute('d'));
  });

  it('defaults new forms to Indian Rupees and offers supported currency choices', () => {
    render(React.createElement(Home));
    const currencies = [...document.querySelectorAll('select[name=currency]')] as HTMLSelectElement[];
    expect(currencies.length).toBeGreaterThan(0);
    expect(currencies.every(currency => currency.value === 'INR')).toBe(true);
    expect(screen.getAllByRole('option', { name: 'INR (₹)' })).toHaveLength(currencies.length);
    expect([...currencies[0].options].map(option => option.value)).toEqual(['INR', 'USD', 'EUR', 'GBP', 'CAD', 'AUD', 'JPY']);
  });

  it('shows a validation message for an incomplete trip', () => {
    const { container } = render(React.createElement(Home));
    fireEvent.submit(container.querySelector('form')!);
    expect(screen.getByRole('alert').textContent).toContain('Enter a starting city');
  });

  it('sets date minimums and corrects an invalid return date after departure changes', () => {
    render(React.createElement(Home));
    const departure = document.querySelector('input[name=start]') as HTMLInputElement;
    const returning = document.querySelector('input[name=end]') as HTMLInputElement;
    const local = new Date();
    local.setMinutes(local.getMinutes() - local.getTimezoneOffset());
    const future = (days: number) => {
      const value = new Date(local);
      value.setDate(value.getDate() + days);
      return value.toISOString().slice(0, 10);
    };
    expect(departure.min).toBe(local.toISOString().slice(0, 10));
    fireEvent.change(departure, { target: { value: future(7) } });
    expect(returning.min).toBe(future(7));
    expect(returning.value).toBe(future(7));
    fireEvent.change(returning, { target: { value: future(7) } });
    expect(returning.value).toBe(future(7));
    fireEvent.change(returning, { target: { value: future(11) } });
    fireEvent.change(departure, { target: { value: future(12) } });
    expect(returning.value).toBe(future(12));
  });

  it('submits omitted optional needs as empty strings', async () => {
    const send = vi.fn().mockResolvedValue({
      ok: false, status: 503, json: async () => ({ detail: 'Test provider unavailable' }),
    });
    vi.stubGlobal('fetch', send);
    const { container } = render(React.createElement(Home));
    const future = new Date();
    future.setDate(future.getDate() + 7);
    const when = `${future.getFullYear()}-${String(future.getMonth() + 1).padStart(2, '0')}-${String(future.getDate()).padStart(2, '0')}`;
    fireEvent.change(container.querySelector('input[name=origin]')!, { target: { value: 'Mumbai, India' } });
    fireEvent.change(container.querySelector('input[name=destination]')!, { target: { value: 'Goa, India' } });
    fireEvent.change(container.querySelector('input[name=start]')!, { target: { value: when } });
    fireEvent.change(container.querySelector('input[name=end]')!, { target: { value: when } });
    fireEvent.change(container.querySelector('input[name=budget]')!, { target: { value: '15000' } });
    const currency = container.querySelector('select[name=currency]')!;
    fireEvent.change(currency, { target: { value: 'EUR' } });
    fireEvent.change(container.querySelector('input[name=destination]')!, { target: { value: 'Lisbon, Portugal' } });
    expect((currency as HTMLSelectElement).value).toBe('EUR');
    fireEvent.click(container.querySelector('input[name="pace"][value="active"]')!);
    fireEvent.submit(container.querySelector('form')!);
    await waitFor(() => expect(send).toHaveBeenCalled());
    const request = JSON.parse(send.mock.calls[0][1].body);
    expect(request.dietary_requirements).toBe('');
    expect(request.accessibility_requirements).toBe('');
    expect(request.pace).toBe('active');
    expect(request.style).toBe('balanced');
    expect(request.currency).toBe('EUR');
  });

  it('keeps dietary and accessibility fields out of the visible form', () => {
    render(React.createElement(Home));
    expect(document.querySelector('input[name=dietary]')).toBeNull();
    expect(document.querySelector('input[name=accessibility]')).toBeNull();
  });
});
