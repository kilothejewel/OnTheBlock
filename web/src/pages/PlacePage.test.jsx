// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen } from '@testing-library/react';
import { MemoryRouter } from 'react-router';
import App from '../App';
import { resetCities } from '../lib/cities';

// A place's own page (#186): our fields at once, hours and rating only on a tap.

const SIGNED_IN = { token: 'account.payload.sig', username: 'thandi' };
const CITIES = [{ slug: 'cape-town', name: 'Cape Town', province: 'Western Cape', country_code: 'ZA', currency: 'ZAR', status: 'beta' }];
const GARDEN = {
  key: '7', place_id: 7, google_place_id: 'ChIJkirsten00001', name: 'Kirstenbosch National Botanical Garden', city: 'cape-town',
  city_name: 'Cape Town', area: 'kirstenbosch', area_name: 'Kirstenbosch', address: 'Kirstenbosch, Cape Town', category: 'outdoors',
  types: ['botanical_garden'], interests: ['nature'], price_min: 110, price_max: 110, price_basis: 'fee_table', currency: 'ZAR',
  why_go: null, why_go_credit: null, cover_url: null, website: 'https://www.sanbi.org', featured: false, demo: false,
  maps_url: 'https://www.google.com/maps/search/?api=1&query=Kirstenbosch',
};
const LIVE = {
  confirmed: true, reason: null, open_now: true, hours: ['Monday: 8:00 AM – 7:00 PM'], rating: 4.8, user_rating_count: 51234,
  phone: '021 799 8783', website: 'https://www.sanbi.org', maps_url: 'https://maps.google.com/?cid=1',
};

function fakeApi(routes) {
  const calls = [];
  vi.stubGlobal('fetch', vi.fn(async (url, init = {}) => {
    const key = `${init.method || 'GET'} ${new URL(url).pathname.replace('/api/v1', '')}`;
    calls.push(key);
    const [status, body] = routes[key] || [404, { detail: 'Not found' }];
    return new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } });
  }));
  return calls;
}

const BASE = { 'GET /cities': [200, CITIES], 'GET /me/favourites': [200, []], 'GET /itineraries/': [200, []], 'GET /places/7': [200, GARDEN] };

function renderAt(path) {
  render(<MemoryRouter initialEntries={[path]}><App initialSession={SIGNED_IN} /></MemoryRouter>);
}

beforeEach(() => {
  window.scrollTo = vi.fn();
  localStorage.clear();
  resetCities();
});

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

describe('a place page', () => {
  it('shows the place, its Area and our price, drawn when it has no photo', async () => {
    const calls = fakeApi(BASE);
    renderAt('/places/7');

    expect(await screen.findByRole('heading', { level: 1, name: 'Kirstenbosch National Botanical Garden' })).toBeTruthy();
    expect(screen.getByText('Kirstenbosch, Cape Town')).toBeTruthy();
    expect(screen.getByText('R110 per person')).toBeTruthy();
    expect(screen.getByText('From the entry fee.')).toBeTruthy();
    expect(document.querySelector('.place-page__cover .place-art')).toBeTruthy();
    expect(calls.some((c) => c.endsWith('/live'))).toBe(false); // no live check until asked
    expect(screen.queryByText('Google Maps')).toBeNull();
  });

  it('checks hours and rating only when tapped, with the Google credit', async () => {
    const calls = fakeApi({ ...BASE, 'GET /places/7/live': [200, LIVE] });
    renderAt('/places/7');

    fireEvent.click(await screen.findByRole('button', { name: "Check today's hours and rating" }));

    expect(await screen.findByText('Open now')).toBeTruthy();
    expect(screen.getByText('Monday: 8:00 AM – 7:00 PM')).toBeTruthy();
    expect(screen.getByText('Google Maps')).toBeTruthy();
    expect(calls.filter((c) => c === 'GET /places/7/live')).toHaveLength(1);
  });

  it('says why when the live check could not run', async () => {
    fakeApi({ ...BASE, 'GET /places/7/live': [200, { confirmed: false, reason: 'no_key', hours: [] }] });
    renderAt('/places/7');

    fireEvent.click(await screen.findByRole('button', { name: "Check today's hours and rating" }));

    expect(await screen.findByText(/appear when Google Places is connected/)).toBeTruthy();
  });

  it('adds the place to a plan through the chat', async () => {
    fakeApi(BASE);
    renderAt('/places/7');
    const link = await screen.findByRole('link', { name: 'Add to a plan' });
    expect(link.getAttribute('href')).toBe('/plan?add=Kirstenbosch%20National%20Botanical%20Garden');
  });

  it('shows a clear message for a place that is not there', async () => {
    fakeApi(BASE);
    renderAt('/places/404');
    expect(await screen.findByText('Place not found')).toBeTruthy();
  });

  it('says when there is no price yet, rather than guessing', async () => {
    fakeApi({ ...BASE, 'GET /places/7': [200, { ...GARDEN, price_min: null, price_max: null, price_basis: null }] });
    renderAt('/places/7');
    expect(await screen.findByText("We don't have a price for this place yet.")).toBeTruthy();
  });
});
