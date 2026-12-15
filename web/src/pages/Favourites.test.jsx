// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen } from '@testing-library/react';
import { MemoryRouter } from 'react-router';
import App from '../App';
import { resetCities } from '../lib/cities';

// Favorites keep only IDs (#30): names come from our catalogue, or the details endpoint.

const SIGNED_IN = { token: 'account.payload.sig', username: 'thandi' };
const CITIES = [{ slug: 'cape-town', name: 'Cape Town', province: 'Western Cape', country_code: 'ZA', currency: 'ZAR', status: 'beta' }];
const CATALOGUE_FAV = { id: 1, place_id: 7, google_place_id: 'ChIJtruth0000001', city: 'cape-town', name: 'Truth Coffee Roasting',
  address: 'City Bowl, Cape Town', types: 'coffee_shop', visited: false, unmatched: false, created_at: '2026-12-15T10:00:00' };
const UNMATCHED_FAV = { id: 2, place_id: null, google_place_id: 'ChIJelsewhere001', city: null, name: null,
  types: '', visited: false, unmatched: true, created_at: '2026-12-14T10:00:00' };

function fakeApi(routes) {
  const calls = [];
  vi.stubGlobal('fetch', vi.fn(async (url, init = {}) => {
    const u = new URL(url);
    const key = `${init.method || 'GET'} ${u.pathname.replace('/api/v1', '')}`;
    calls.push({ key, search: u.search, body: init.body ? JSON.parse(init.body) : undefined });
    const [status, body] = routes[key] || [404, { detail: 'Not found' }];
    return new Response(status === 204 ? null : JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } });
  }));
  return calls;
}

const BASE = {
  'GET /cities': [200, CITIES],
  'GET /itineraries/': [200, []],
  'GET /me/favourites': [200, [CATALOGUE_FAV, UNMATCHED_FAV]],
  'GET /places': [200, [{ google_place_id: 'ChIJelsewhere001', name: 'Somewhere Bistro', address: '1 Long St', source: 'google' }]],
  'DELETE /me/favourites/7': [204, null],
};

beforeEach(() => {
  window.scrollTo = vi.fn();
  localStorage.clear();
  resetCities();
});

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

describe('Favorites', () => {
  it('shows catalogue names, and fills in an unmatched place from the details endpoint', async () => {
    const calls = fakeApi(BASE);
    render(<MemoryRouter initialEntries={['/favorites']}><App initialSession={SIGNED_IN} /></MemoryRouter>);

    expect(await screen.findByRole('heading', { name: 'Truth Coffee Roasting' })).toBeTruthy();
    expect(await screen.findByRole('heading', { name: 'Somewhere Bistro' })).toBeTruthy();
    expect(calls.find((c) => c.key === 'GET /places').search).toBe('?ids=ChIJelsewhere001'); // only the one we lack
  });

  it('removes a place by its catalogue id', async () => {
    const calls = fakeApi(BASE);
    render(<MemoryRouter initialEntries={['/favorites']}><App initialSession={SIGNED_IN} /></MemoryRouter>);

    fireEvent.click(await screen.findByRole('button', { name: 'In Favorites. Remove Truth Coffee Roasting from Favorites' }));

    await vi.waitFor(() => expect(screen.queryByRole('heading', { name: 'Truth Coffee Roasting' })).toBeNull());
    expect(calls.map((c) => c.key)).toContain('DELETE /me/favourites/7');
  });

  it('hearts a Discover result by its catalogue id', async () => {
    const calls = fakeApi({
      ...BASE,
      'GET /me/favourites': [200, []],
      'GET /discover': [200, [{ place_id: 9, google_place_id: null, name: 'Bootlegger Coffee', address: 'Sea Point, Cape Town', types: 'cafe', maps_url: 'https://www.google.com/maps/search/?api=1&query=Bootlegger' }]],
      'POST /me/favourites': [201, { ...CATALOGUE_FAV, id: 3, place_id: 9, google_place_id: null, name: 'Bootlegger Coffee' }],
    });
    render(<MemoryRouter initialEntries={['/discover']}><App initialSession={SIGNED_IN} /></MemoryRouter>);
    fireEvent.change(await screen.findByRole('searchbox'), { target: { value: 'coffee' } });
    fireEvent.submit(screen.getByRole('search'));

    fireEvent.click(await screen.findByRole('button', { name: 'Add Bootlegger Coffee to Favorites' }));

    expect(await screen.findByRole('button', { name: 'In Favorites. Remove Bootlegger Coffee from Favorites' })).toBeTruthy();
    expect(calls.find((c) => c.key === 'POST /me/favourites').body).toEqual({ place_id: 9, google_place_id: null });
  });
});
