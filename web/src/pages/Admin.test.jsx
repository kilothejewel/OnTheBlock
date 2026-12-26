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

  it('lists reported items and hides one, closing its reports', async () => {
    const QUEUE = [{
      target_type: 'place', target_id: '7', label: 'Truth Coffee Roasting', hidden: false, exists: true, open_reports: 2,
      reasons: { wrong_info: 2 }, latest: '2026-12-26T01:00:00',
      reports: [
        { id: 2, reporter_id: 5, reporter: 'ann', reason: 'wrong_info', details: 'Closed for renovations', created_at: '2026-12-26T01:00:00' },
        { id: 1, reporter_id: null, reporter: null, reason: 'wrong_info', details: null, created_at: '2026-12-25T09:00:00' },
      ],
    }];
    const calls = fakeApi({
      ...BASE, 'GET /auth/me': me('moderator'),
      'GET /admin/reports': [200, QUEUE],
      'POST /admin/reports/resolve': [200, { target_type: 'place', target_id: '7', action: 'hide', reports_closed: 2 }],
    });
    open('/admin/moderation');

    const item = (await screen.findByRole('link', { name: 'Truth Coffee Roasting' })).closest('li');
    expect(within(item).getByText('Closed for renovations')).toBeTruthy();
    expect(within(item).getByText('Deleted account')).toBeTruthy();
    expect(within(item).queryByRole('button', { name: 'Delete' })).toBeNull(); // places are hidden, never deleted
    fireEvent.click(within(item).getByRole('button', { name: 'Hide' }));

    expect(await screen.findByText('Hidden. 2 reports closed.')).toBeTruthy();
    expect(screen.queryByRole('link', { name: 'Truth Coffee Roasting' })).toBeNull();
    expect(calls.find((c) => c.key === 'POST /admin/reports/resolve').body).toEqual({ target_type: 'place', target_id: '7', action: 'hide' });
    expect(calls.find((c) => c.key === 'GET /admin/reports').search).toBe('?status=open');
  });

  it('bans a reporter with a reason', async () => {
    const QUEUE = [{
      target_type: 'place', target_id: '7', label: 'Truth Coffee Roasting', hidden: false, exists: true, open_reports: 1,
      reasons: { spam: 1 }, latest: '2026-12-26T01:00:00',
      reports: [{ id: 2, reporter_id: 5, reporter: 'ann', reason: 'spam', details: 'buy followers', created_at: '2026-12-26T01:00:00' }],
    }];
    const calls = fakeApi({
      ...BASE, 'GET /auth/me': me('moderator'), 'GET /admin/reports': [200, QUEUE],
      'POST /admin/users/5/ban': [200, { id: 5, username: 'ann', warnings: 0, banned: true, ban_reason: 'Spam reports', banned_at: '2026-12-26T02:00:00' }],
    });
    open('/admin/moderation');

    fireEvent.click(await screen.findByRole('button', { name: 'Warn or ban ann' }));
    fireEvent.change(screen.getByLabelText('Reason for ann'), { target: { value: 'Spam reports' } });
    fireEvent.click(screen.getByRole('button', { name: 'Ban' }));

    expect(await screen.findByText('ann is banned')).toBeTruthy();
    expect(calls.find((c) => c.key === 'POST /admin/users/5/ban').body).toEqual({ reason: 'Spam reports' });
  });

  it('answers an unanswered question as a note on its place', async () => {
    const calls = fakeApi({
      ...BASE, 'GET /auth/me': me('moderator'),
      'GET /admin/questions': [200, [
        { id: 3, city: 'cape-town', place_id: 7, place_name: 'Truth Coffee Roasting', question: 'Is it kid friendly?', reason: 'no_evidence', status: 'open', created_at: '2026-12-26T01:00:00' },
        { id: 4, city: 'cape-town', place_id: null, place_name: 'Somewhere', question: 'Any wifi?', reason: 'no_evidence', status: 'open', created_at: '2026-12-26T02:00:00' },
      ]],
      'POST /admin/questions/3/note': [200, { id: 1, place_id: 7, text: 'Yes, there is a kids corner.', created_at: '2026-12-26T03:00:00' }],
    });
    open('/admin/questions');

    const item = (await screen.findByText('“Is it kid friendly?”')).closest('li');
    const other = screen.getByText('“Any wifi?”').closest('li');
    expect(within(other).queryByRole('button', { name: 'Save note' })).toBeNull(); // no place to put a note on
    fireEvent.change(within(item).getByLabelText('Answer as a note on Truth Coffee Roasting'), { target: { value: 'Yes, there is a kids corner.' } });
    fireEvent.click(within(item).getByRole('button', { name: 'Save note' }));

    expect(await screen.findByText('Note saved. Chat will use it from now on.')).toBeTruthy();
    expect(screen.queryByText('“Is it kid friendly?”')).toBeNull();
    expect(calls.find((c) => c.key === 'POST /admin/questions/3/note').body).toEqual({ text: 'Yes, there is a kids corner.' });
    expect(calls.find((c) => c.key === 'GET /admin/questions').search).toBe('?status=open');
  });

  it('lists thumbs-down feedback and filters it by place', async () => {
    const ROW = { id: 9, city: 'cape-town', plan_version_id: 'p1', stop: 1, stop_title: 'Coffee at Truth', place_id: 7,
      place_name: 'Truth Coffee Roasting', rating: 'down', reasons: ['unsafe'], note: 'Dark street', trace_id: 't1', updated_at: '2026-12-26T01:00:00' };
    const calls = fakeApi({ ...BASE, 'GET /auth/me': me('moderator'), 'GET /admin/feedback': [200, [ROW]] });
    open('/admin/feedback');

    const item = (await screen.findByText('“Dark street”')).closest('li');
    expect(within(item).getByText('Felt unsafe')).toBeTruthy();
    expect(within(item).getByText('Trace t1')).toBeTruthy();
    fireEvent.click(within(item).getByRole('button', { name: 'Truth Coffee Roasting' }));

    expect(await screen.findByText(/Only Truth Coffee Roasting/)).toBeTruthy();
    const searches = calls.filter((c) => c.key === 'GET /admin/feedback').map((c) => c.search);
    expect(searches[0]).toBe('?rating=down');
    expect(searches.at(-1)).toBe('?rating=down&place_id=7');
  });
});
