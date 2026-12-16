// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen, within } from '@testing-library/react';
import { MemoryRouter } from 'react-router';
import App from '../App';
import { resetCities } from '../lib/cities';

// The admin portal (#177): staff see it, everyone else gets the not-found page.

const SIGNED_IN = { token: 'account.payload.sig', username: 'cam' };
const CITIES = [{ slug: 'cape-town', name: 'Cape Town', province: 'Western Cape', country_code: 'ZA', currency: 'ZAR', status: 'beta' }];
const STATS = {
  plans: { today: 4, month: 37, cap: { day: '2026-12-15', used: 4, cap: 200 } },
  errors: { today: 1, week: 3 },
  llm: { window_days: 7, runs: 20, fell_back: 3, fallback_rate: 0.15 },
  users: { accounts: 12, new_today: 2, new_week: 5, guests_active_today: 9, guests_new_today: 6 },
  quota: [{ resource: 'google.details_enterprise', period: 'month', starts: '2026-12-01', pool: 'default', used: 120, limit: 900 }],
};
const STATUS = { plans: STATS.plans.cap, quota: [], breakers: { google: { state: 'closed', recent_failures: 0, open_for_seconds: null } } };

function fakeApi(routes) {
  const calls = [];
  vi.stubGlobal('fetch', vi.fn(async (url, init = {}) => {
    const u = new URL(url);
    const key = `${init.method || 'GET'} ${u.pathname.replace('/api/v1', '')}`;
    calls.push({ key, search: u.search, body: init.body ? JSON.parse(init.body) : undefined });
    let answer = routes[key] || [404, { detail: 'Not found' }];
    if (typeof answer === 'function') answer = answer(calls.at(-1));
    const [status, body] = answer;
    return new Response(status === 204 ? null : JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } });
  }));
  return calls;
}

const me = (role) => [200, { id: 1, username: 'cam', email: 'cam@example.com', is_guest: false, role, created_at: '2026-12-01T00:00:00' }];
const BASE = { 'GET /cities': [200, CITIES], 'GET /itineraries/': [200, []], 'GET /me/favourites': [200, []] };

function open(path, session = SIGNED_IN) {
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

describe('Admin portal', () => {
  it('shows a normal user the not-found page', async () => {
    const calls = fakeApi({ ...BASE, 'GET /auth/me': me('user') });
    open('/admin');
    expect(await screen.findByRole('heading', { name: 'Page not found' })).toBeTruthy();
    expect(calls.some((c) => c.key.startsWith('GET /admin'))).toBe(false);
  });

  it('shows a signed-out visitor the not-found page without asking the server', async () => {
    const calls = fakeApi(BASE);
    open('/admin', {});
    expect(await screen.findByRole('heading', { name: 'Page not found' })).toBeTruthy();
    expect(calls.some((c) => c.key === 'GET /auth/me')).toBe(false);
  });

  it('shows a moderator the dashboard, without the admin-only sections', async () => {
    fakeApi({ ...BASE, 'GET /auth/me': me('moderator'), 'GET /admin/stats': [200, STATS], 'GET /admin/status': [200, STATUS] });
    open('/admin');
    expect(await screen.findByRole('heading', { name: 'Dashboard' })).toBeTruthy();
    expect(await screen.findByText('37')).toBeTruthy();
    expect(screen.getByText('15%')).toBeTruthy();
    expect(screen.getByText('google.details_enterprise')).toBeTruthy();
    const nav = screen.getByRole('navigation', { name: 'Admin' });
    expect(within(nav).getByRole('link', { name: 'City requests' })).toBeTruthy();
    expect(within(nav).queryByRole('link', { name: 'Users' })).toBeNull();
  });

  it('lets an admin change a role', async () => {
    const calls = fakeApi({
      ...BASE,
      'GET /auth/me': me('admin'),
      'GET /admin/users': [200, [
        { id: 1, username: 'cam', email: 'cam@example.com', role: 'admin', created_at: '2026-12-01T00:00:00' },
        { id: 2, username: 'thandi', email: 'thandi@example.com', role: 'user', created_at: '2026-12-02T00:00:00' },
      ]],
      'PATCH /admin/users/2/role': [200, { id: 2, username: 'thandi', email: 'thandi@example.com', role: 'moderator', created_at: '2026-12-02T00:00:00' }],
    });
    open('/admin/users');
    const select = await screen.findByRole('combobox', { name: 'Role for thandi' });
    expect(screen.queryByRole('combobox', { name: 'Role for cam' })).toBeNull(); // not your own
    fireEvent.change(select, { target: { value: 'moderator' } });
    expect(await screen.findByText('thandi is now moderator')).toBeTruthy();
    expect(calls.find((c) => c.key === 'PATCH /admin/users/2/role').body).toEqual({ role: 'moderator' });
  });

  it('gives an unknown section the not-found page', async () => {
    fakeApi({ ...BASE, 'GET /auth/me': me('admin') });
    open('/admin/nope');
    expect(await screen.findByRole('heading', { name: 'Page not found' })).toBeTruthy();
  });
});
