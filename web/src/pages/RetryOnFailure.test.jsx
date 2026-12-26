// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen } from '@testing-library/react';
import { MemoryRouter } from 'react-router';
import App from '../App';
import { resetCities } from '../lib/cities';

const SESSION = { token: 'header.payload.signature', username: 'sam' };
const CITIES = [{ slug: 'cape-town', name: 'Cape Town', province: 'Western Cape', country_code: 'ZA', currency: 'ZAR', status: 'beta' }];
const UNAVAILABLE = {
  code: 'places_unavailable', retryable: true,
  message: "We couldn't find places in Cape Town for your Plan right now. Please try again in a moment.",
};
const CHAT = { id: 'chat-1', city: 'cape-town', state: 'collecting', brief: { city: 'cape-town' }, messages: [], plan_versions: [],
  created_at: '2026-12-03T08:00:00', updated_at: '2026-12-03T08:00:00' };
const stream = (...events) => events.map((e) => `event: ${e.type}\ndata: ${JSON.stringify({ demo: false, ...e })}\n\n`).join('');
const PLAN = stream(
  { type: 'plan.stop', stop: { index: 1, slot_kind: 'activity', start_time: '09:00', end_time: '12:00', name: 'Real Bistro', area: 'Gardens',
    maps_url: 'https://www.google.com/maps/search/?api=1&query=Real+Bistro', title: 'Real Bistro', why: 'Good breakfast.', tip: null,
    cost_min: 100, cost_max: 120, cost_basis: 'category_band', badges: [], sources: [], travel_to_next: null } },
  { type: 'plan.done', plan_version_id: 'pv-1', title: 'A day out in Cape Town', total_min: 100, total_max: 120, currency: 'ZAR', notes: [] },
);

// Answers per "METHOD /path"; a list is used up in order.
function api(routes) {
  const calls = [];
  vi.stubGlobal('fetch', vi.fn(async (url, init = {}) => {
    const key = `${init.method || 'GET'} ${new URL(url).pathname.replace('/api/v1', '')}`;
    calls.push(key);
    const route = routes[key];
    const [status, body] = Array.isArray(route?.[0]) ? route.shift() : route || [404, { detail: 'Not found' }];
    if (typeof body === 'string') return new Response(body, { status, headers: { 'Content-Type': 'text/event-stream' } });
    return new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } });
  }));
  return calls;
}

function renderAt(path) {
  render(<MemoryRouter initialEntries={[path]}><App initialSession={SESSION} /></MemoryRouter>);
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

const BASE = { 'GET /cities': [200, CITIES], 'GET /me/favourites': [200, []], 'GET /itineraries/': [200, []], 'POST /chats': [201, CHAT] };
const MESSAGES = 'POST /chats/chat-1/messages';

async function askForAPlan() {
  const box = await screen.findByPlaceholderText('Type a message');
  fireEvent.change(box, { target: { value: 'A R500 day with good food' } });
  fireEvent.submit(box.closest('form'));
}

describe('a failure that can be retried', () => {
  it('shows the message and a Retry button for a Plan, and Retry tries again', async () => {
    const calls = api({ ...BASE, [MESSAGES]: [[200, stream({ type: 'error', ...UNAVAILABLE })], [200, PLAN]] });
    renderAt('/plan');

    await askForAPlan();
    expect(await screen.findByText(UNAVAILABLE.message)).toBeTruthy();
    expect(screen.queryByText(/demo/i)).toBeNull(); // never a silent Demo Plan instead (ADR 0003)

    fireEvent.click(screen.getAllByRole('button', { name: /try again/i })[0]);
    expect(await screen.findByRole('heading', { name: 'Real Bistro' })).toBeTruthy();
    expect(calls.filter((c) => c === MESSAGES)).toHaveLength(2);
  });

  it('shows the message and a Retry button for a Discover search', async () => {
    const message = "Couldn't reach Google Places right now. Please try again.";
    api({
      ...BASE,
      'GET /discover': [[503, { code: 'places_unavailable', retryable: true, message, detail: message }],
        [200, [{ google_place_id: 'ChIJreal01', name: 'Real Cafe', types: 'cafe' }]]],
    });
    renderAt('/discover');

    fireEvent.click(await screen.findByRole('button', { name: 'Search places' }));
    fireEvent.change(screen.getByRole('searchbox'), { target: { value: 'cafes' } });
    fireEvent.submit(screen.getByRole('search'));
    expect((await screen.findByRole('alert')).textContent).toContain(message);

    fireEvent.click(screen.getByRole('button', { name: 'Retry' }));
    expect(await screen.findByRole('heading', { name: 'Real Cafe' })).toBeTruthy();
  });

  it('offers Retry when the server cannot be reached at all', async () => {
    vi.stubGlobal('fetch', vi.fn(async (url, init = {}) => {
      if (String(url).endsWith('/messages')) throw new TypeError('Failed to fetch');
      const path = new URL(url).pathname.replace('/api/v1', '');
      const [status, body] = BASE[`${init.method || 'GET'} ${path}`] || [404, {}];
      return new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } });
    }));
    renderAt('/plan');
    await askForAPlan();
    expect((await screen.findAllByText(/couldn't reach the server/i)).length).toBeGreaterThan(0);
    expect(screen.getAllByRole('button', { name: /try again/i }).length).toBeGreaterThan(0);
  });
});
