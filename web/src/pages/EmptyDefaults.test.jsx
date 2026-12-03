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

const BASE = { 'GET /cities': [200, CITIES], 'GET /hotspots/': [200, []], 'GET /itineraries/': [200, []] };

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
    expect((await screen.findByRole('searchbox')).value).toBe('');
  });

  it('runs a search when a category chip is tapped', async () => {
    const urls = api({ ...BASE, 'GET /hotspots/recommend': [200, [{ google_place_id: 'ChIJreal01', name: 'Real Cafe', types: 'cafe' }]] });
    renderAt('/discover');

    fireEvent.click(await screen.findByRole('button', { name: 'Coffee' }));

    expect(await screen.findByRole('heading', { name: 'Real Cafe' })).toBeTruthy();
    expect(screen.getByRole('searchbox').value).toBe('Coffee');
    expect(urls.some((u) => u.includes('/hotspots/recommend?query=Coffee&city=cape-town'))).toBe(true);
  });

  it('starts the Plan form with no budget, no interests and the button off until a budget is picked', async () => {
    api(BASE);
    renderAt('/plan');

    const button = await screen.findByRole('button', { name: /plan my day/i });
    expect(button.disabled).toBe(true);
    expect(screen.getByText('Pick a budget to plan your day.')).toBeTruthy();
    expect(screen.getByLabelText('What are you into?').value).toBe('');
    expect(screen.getAllByRole('radio').filter((r) => r.getAttribute('aria-checked') === 'true')
      .map((r) => r.getAttribute('aria-label') || r.textContent)).toEqual(['1 day']);

    fireEvent.click(screen.getByRole('radio', { name: /moderate/i }));
    expect(button.disabled).toBe(false);
  });
});
