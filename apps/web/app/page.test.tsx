import React from 'react';
import { fireEvent, render, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import Home from './page';

describe('TripMind planner', () => {
  it('renders the accessible trip form and optional preferences', () => {
    render(React.createElement(Home));
    expect(screen.getByRole('heading', { name: /build your trip/i })).toBeTruthy();
    expect(screen.getByRole('button', { name: /build my trip/i })).toBeTruthy();
    expect(screen.getByLabelText(/leaving from/i)).toBeTruthy();
    expect(screen.getByLabelText(/travel pace/i)).toBeTruthy();
    expect(screen.getByRole('link', { name: /tripmind ai/i }).getAttribute('href')).toBe('/');
    expect(screen.getByText('TripMind AI | Developed by Priyam')).toBeTruthy();
  });

  it('shows a validation message for an incomplete trip', () => {
    const { container } = render(React.createElement(Home));
    fireEvent.submit(container.querySelector('form')!);
    expect(screen.getByRole('alert').textContent).toContain('Enter a starting city');
  });
});
