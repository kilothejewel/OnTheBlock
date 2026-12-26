// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen } from '@testing-library/react';
import { MemoryRouter } from 'react-router';
import App from '../App';
import { resetCities } from '../lib/cities';

// A first visit shows nothing the user didn't type: no "trendy cafes", no
// pre-picked budget, no preset interests (redesign quick fix, 2 Dec 2026).

const SESSION = { token: 'header.payload.signature', username: 'sam' };
const CITIES = [{ slug: 'cape-town', name: 'Cape Town', province: 'Western Cape', country_code: 'ZA', currency: 'ZAR', status: 'beta' }];

function api(routes) {
  const urls = [];
  vi.stubGlobal('fetch', vi.fn(async (url, init = {}) => {
    urls.push(String(url));
    const key = `${init.method || 'GET'} ${new URL(url).pathname.replace('/api/v1', '')}`;
    const [status, body] = routes[key] || [404, { detail: 'Not found' }];
    return new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } });
  }));
  return urls;
}

function renderAt(path) {
  render(<MemoryRouter initialEntries={[path]}><App initialSession={SESSION} /></MemoryRouter>);
}

const BASE = { 'GET /cities': [200, CITIES], 'GET /me/favourites': [200, []], 'GET /itineraries/': [200, []] };

beforeEach(() => {
  window.scrollTo = vi.fn();
  localStorage.clear();
  resetCities();
});

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

describe('a first visit', () => {
  it('starts Discover with an empty search box', async () => {
    api(BASE);
    renderAt('/discover');
    fireEvent.click(await screen.findByRole('button', { name: 'Search places' }));
    expect(screen.getByRole('searchbox').value).toBe('');
  });

  it('runs a search behind the magnifying glass', async () => {
    const urls = api({ ...BASE, 'GET /discover': [200, [{ google_place_id: 'ChIJreal01', name: 'Real Cafe', types: 'cafe' }]] });
    renderAt('/discover');

    fireEvent.click(await screen.findByRole('button', { name: 'Search places' }));
    fireEvent.change(screen.getByRole('searchbox'), { target: { value: 'Coffee' } });
    fireEvent.submit(screen.getByRole('search'));

    expect(await screen.findByRole('heading', { name: 'Real Cafe' })).toBeTruthy();
    expect(urls.some((u) => u.includes('/discover?q=Coffee&city=cape-town'))).toBe(true);
  });
});

const tile = (n, extra = {}) => ({
  place_id: n, google_place_id: null, name: `Place ${n}`, address: 'Sea Point, Cape Town', area: 'sea-point',
  category: 'coffee', types: 'cafe', interests: ['coffee'], featured: false, cover_url: null,
  maps_url: `https://www.google.com/maps/search/?api=1&query=Place${n}`, demo: false, ...extra,
});
const page = (tiles, next = null) => [200, { tiles, next_cursor: next, categories: [], demo: false }];

describe('the Discover feed (#191)', () => {
  it('shows the city as tiles, with a tall tile for a featured place', async () => {
    api({ ...BASE, 'GET /cities/cape-town/feed': page([tile(1, { featured: true }), tile(2)]) });
    renderAt('/discover');

    const featured = await screen.findByRole('button', { name: /Place 1/ });
    expect(featured.closest('li').className).toContain('feed-tile--tall');
    expect(screen.getByRole('button', { name: /Place 2/ }).closest('li').className).not.toContain('feed-tile--tall');
  });

  it('narrows to a category chip', async () => {
    const urls = api({ ...BASE, 'GET /cities/cape-town/feed': page([tile(1)]) });
    renderAt('/discover');
    await screen.findByRole('button', { name: /Place 1/ });

    fireEvent.click(screen.getByRole('button', { name: 'Coffee' }));

    await vi.waitFor(() => expect(urls.some((u) => u.endsWith('/cities/cape-town/feed?category=coffee'))).toBe(true));
    expect(screen.getByRole('button', { name: 'Coffee' }).getAttribute('aria-pressed')).toBe('true');
  });

  it('loads the next page with the cursor', async () => {
    const urls = [];
    vi.stubGlobal('fetch', vi.fn(async (url, init = {}) => {
      urls.push(String(url));
      const u = new URL(url);
      const key = `${init.method || 'GET'} ${u.pathname.replace('/api/v1', '')}`;
      let [status, body] = BASE[key] || [404, { detail: 'Not found' }];
      if (key === 'GET /cities/cape-town/feed') [status, body] = u.searchParams.get('cursor') === 'c2' ? page([tile(3)]) : page([tile(1), tile(2)], 'c2');
      return new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } });
    }));
    renderAt('/discover');

    fireEvent.click(await screen.findByRole('button', { name: 'Show more' }));

    expect(await screen.findByRole('button', { name: /Place 3/ })).toBeTruthy();
    expect(screen.getByRole('button', { name: /Place 1/ })).toBeTruthy(); // kept, not replaced
    expect(urls.some((u) => u.endsWith('/feed?cursor=c2'))).toBe(true);
    expect(screen.queryByRole('button', { name: 'Show more' })).toBeNull(); // the end
  });

  it('opens a tile as the place card, without a Google photo', async () => {
    const urls = api({ ...BASE, 'GET /cities/cape-town/feed': page([tile(1)]) });
    renderAt('/discover');

    fireEvent.click(await screen.findByRole('button', { name: /Place 1/ }));

    const sheet = screen.getByRole('dialog', { name: 'Place 1' });
    expect(sheet.querySelector('a[href*="query=Place1"]')).toBeTruthy();
    expect(urls.some((u) => u.includes('/photo'))).toBe(false);
    fireEvent.click(screen.getByRole('button', { name: 'Close' }));
    expect(screen.queryByRole('dialog')).toBeNull();
  });
});
