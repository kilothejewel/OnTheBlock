// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen, within } from '@testing-library/react';
import { MemoryRouter } from 'react-router';
import App from '../App';
import { resetCities } from '../lib/cities';

// History (#174): past chats for guests and accounts, opened read-only, and Continue this chat.

const SIGNED_IN = { token: 'account.payload.sig', username: 'thandi' };
const SIGNED_OUT = { token: '', username: '' };
const GUEST = 'guest.payload.sig';
const CITIES = [{ slug: 'cape-town', name: 'Cape Town', province: 'Western Cape', country_code: 'ZA', currency: 'ZAR', status: 'beta' }];
const PLAN = { id: 'pv-1', date: '2026-12-05', mode: 'day', party_size: 2, budget_amount: 1000, budget_basis: 'per_person',
  interests: ['nature', 'food'], stops: 3, cover_place_id: null, cover_kind: 'activity',
  stop_titles: ['Kirstenbosch', 'Lunch at the Gardens', 'Sea Point walk'], total_min: 600, total_max: 800, created_at: '2026-12-04T10:00:00' };
const CHAT = { id: 'chat-1', city: 'cape-town', state: 'reviewing', title: 'A day out with nature and food',
  created_at: '2026-12-04T09:00:00', updated_at: '2026-12-04T10:00:00', plan: PLAN };
const DETAIL = {
  id: 'chat-1', city: 'cape-town', state: 'reviewing', created_at: '2026-12-04T09:00:00', updated_at: '2026-12-04T10:00:00',
  brief: { city: 'cape-town', date: '2026-12-05', mode: 'day', budget_amount: 1000, budget_basis: 'per_person' },
  messages: [{ id: 1, role: 'user', content: 'A day out with nature and food', kind: 'text', created_at: '2026-12-04T09:00:00' }],
  plan_versions: [{ id: 'pv-1', brief_version: 3, created_at: '2026-12-04T10:00:00', data: {
    intro: 'Gardens, lunch and a sea walk', total_min: 600, total_max: 800, notes: [],
    stops: [
      { slot_id: 's1', slot_kind: 'activity', start_time: '09:00', end_time: '11:30', title: 'Kirstenbosch', description: 'Fynbos and views.', cost_min: 110, cost_max: 110, badges: [] },
      { slot_id: 's2', slot_kind: 'lunch', start_time: '12:00', end_time: '13:30', title: 'Lunch at the Gardens', description: '', cost_min: null, cost_max: null, badges: [] },
    ],
  } }],
};

function fakeApi(routes) {
  const calls = [];
  vi.stubGlobal('fetch', vi.fn(async (url, init = {}) => {
    const u = new URL(url);
    const key = `${init.method || 'GET'} ${u.pathname.replace('/api/v1', '')}`;
    calls.push({ key, search: u.search, auth: (init.headers?.Authorization || '').replace('Bearer ', '') });
    let answer = routes[key] || [404, { detail: 'Not found' }];
    if (typeof answer === 'function') answer = answer(calls.at(-1));
    const [status, body] = answer;
    return new Response(status === 204 ? null : JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } });
  }));
  return calls;
}

const BASE = { 'GET /cities': [200, CITIES], 'GET /me/favourites': [200, []], 'GET /itineraries/': [200, []] };

function renderAt(path, session) {
  render(<MemoryRouter initialEntries={[path]}><App initialSession={session} /></MemoryRouter>);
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

describe('History', () => {
  it("lists a guest's chats with the 30-day banner, which offers an account", async () => {
    localStorage.setItem('otb_guest_token', GUEST);
    const calls = fakeApi({ ...BASE, 'GET /chats': [200, { items: [CHAT], next_cursor: null, expires_at: '2027-01-03T10:00:00' }] });
    renderAt('/history', SIGNED_OUT);

    const card = (await screen.findByRole('link', { name: 'A day out with nature and food' })).closest('article');
    expect(within(card).getByText('R1,000 pp')).toBeTruthy();
    expect(within(card).getByText('3 stops')).toBeTruthy();
    expect(within(card).getByText('R600–R800')).toBeTruthy();
    expect(within(card).getByText('Kirstenbosch → Lunch at the Gardens → Sea Point walk')).toBeTruthy();
    expect(calls.find((c) => c.key === 'GET /chats').auth).toBe(GUEST);

    expect(screen.getByText(/Guest history is kept for 30 days/)).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: 'Create an account to keep it.' }));
    expect(await screen.findByRole('dialog')).toBeTruthy();
  });

  it("shows an account's chats and saved Plans, without the banner, and pages older chats", async () => {
    const older = { ...CHAT, id: 'chat-0', title: 'Coffee crawl', plan: null };
    const calls = fakeApi({
      ...BASE,
      'GET /itineraries/': [200, [{ id: 7, title: 'Saved Saturday', destination: 'Cape Town', budget: '$$', duration_days: 1, city: 'cape-town', currency: 'ZAR', items: [], created_at: '2026-12-01T10:00:00' }]],
      'GET /chats': ({ search }) => (search.includes('cursor=')
        ? [200, { items: [older], next_cursor: null, expires_at: null }]
        : [200, { items: [CHAT], next_cursor: 'abc', expires_at: null }]),
    });
    renderAt('/history', SIGNED_IN);

    expect(await screen.findByRole('link', { name: 'A day out with nature and food' })).toBeTruthy();
    expect(await screen.findByRole('button', { name: 'Saved Saturday' })).toBeTruthy();
    expect(screen.queryByText(/Guest history/)).toBeNull();

    fireEvent.click(screen.getByRole('button', { name: 'Show older chats' }));
    expect(await screen.findByRole('link', { name: 'Coffee crawl' })).toBeTruthy();
    expect(screen.getByText('No plan yet')).toBeTruthy();
    expect(calls.filter((c) => c.key === 'GET /chats').map((c) => c.search)).toEqual(['?limit=20', '?limit=20&cursor=abc']);
    expect(screen.queryByRole('button', { name: 'Show older chats' })).toBeNull();
  });

  it('opens a chat read-only, and Continue this chat reopens it in the Plan tab', async () => {
    fakeApi({ ...BASE, 'GET /chats/chat-1': [200, DETAIL], 'POST /chats': [201, DETAIL] });
    renderAt('/history/chat/chat-1', SIGNED_IN);

    expect(await screen.findByRole('heading', { name: 'Gardens, lunch and a sea walk' })).toBeTruthy();
    expect(screen.getByRole('heading', { name: 'Kirstenbosch' })).toBeTruthy();
    expect(screen.getByText('Price not confirmed')).toBeTruthy();

    fireEvent.click(screen.getByRole('button', { name: 'Continue this chat' }));

    expect(localStorage.getItem('otb_chat_cape-town')).toBe('chat-1');
    expect(await screen.findByPlaceholderText(/Type a message|Working on it|Ask/)).toBeTruthy(); // the Plan tab
  });

  it("says so when a chat isn't yours", async () => {
    fakeApi({ ...BASE, 'GET /chats/nope': [404, { detail: 'Chat not found' }] });
    renderAt('/history/chat/nope', SIGNED_IN);
    expect(await screen.findByRole('heading', { name: 'Chat not found' })).toBeTruthy();
  });
});
