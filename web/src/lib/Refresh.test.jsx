// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { act, cleanup, fireEvent, render, screen } from '@testing-library/react';
import { MemoryRouter } from 'react-router';
import App from '../App';
import { resetCities } from './cities';
import { loadStoredSession } from './session';

// Short access tokens and rotating refresh tokens (#50): the web refreshes
// silently, signs out only when the refresh is refused, and follows other tabs.

const CITIES = [{ slug: 'cape-town', name: 'Cape Town', province: 'Western Cape', country_code: 'ZA', currency: 'ZAR', status: 'beta' }];
const FAV = { id: 1, place_id: 7, google_place_id: null, city: 'cape-town', name: 'Truth Coffee Roasting', types: '', visited: false, unmatched: false, created_at: '2026-12-15T10:00:00' };

// A JWT the client can read the expiry of (it never checks the signature).
function jwt(name, secondsLeft) {
  const enc = (o) => btoa(JSON.stringify(o)).replace(/=+$/, '').replace(/\+/g, '-').replace(/\//g, '_');
  return `${enc({ alg: 'HS256' })}.${enc({ sub: name, exp: Math.floor(Date.now() / 1000) + secondsLeft })}.sig`;
}

const OLD = jwt('old', -10); // already expired
const NEW = jwt('new', 900);

function fakeApi(routes) {
  const calls = [];
  vi.stubGlobal('fetch', vi.fn(async (url, init = {}) => {
    const key = `${init.method || 'GET'} ${new URL(url).pathname.replace('/api/v1', '')}`;
    const auth = (init.headers?.Authorization || '').replace('Bearer ', '');
    calls.push({ key, auth, body: init.body ? JSON.parse(init.body) : undefined });
    let answer = routes[key] || [404, { detail: 'Not found' }];
    if (typeof answer === 'function') answer = answer({ auth, calls });
    if (answer === 'offline') throw new TypeError('Failed to fetch');
    const [status, body] = answer;
    return new Response(status === 204 ? null : JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } });
  }));
  return calls;
}

// Favorites answer only to the new token, as the API would after a refresh.
const favs = ({ auth }) => (auth === NEW ? [200, [FAV]] : [401, { detail: 'Could not validate credentials' }]);
const BASE = { 'GET /cities': [200, CITIES], 'GET /itineraries/': ({ auth }) => (auth === NEW ? [200, []] : [401, { detail: 'nope' }]), 'GET /me/favourites': favs };

function signedInWith(token, refresh = 'refresh-1') {
  localStorage.setItem('otb_token', token);
  localStorage.setItem('otb_username', 'thandi');
  localStorage.setItem('otb_refresh_token', refresh);
}

function renderApp(path = '/favorites') {
  render(<MemoryRouter initialEntries={[path]}><App initialSession={loadStoredSession()} /></MemoryRouter>);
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

describe('refreshing the session', () => {
  it('refreshes an expired access token before asking, once, and keeps the new pair', async () => {
    signedInWith(OLD);
    const calls = fakeApi({ ...BASE, 'POST /auth/refresh': [200, { access_token: NEW, refresh_token: 'refresh-2', token_type: 'bearer', expires_in: 900 }] });
    renderApp();

    expect(await screen.findByRole('heading', { name: 'Truth Coffee Roasting' })).toBeTruthy();
    const refreshes = calls.filter((c) => c.key === 'POST /auth/refresh');
    expect(refreshes).toHaveLength(1); // the two library requests shared one refresh
    expect(refreshes[0].body).toEqual({ refresh_token: 'refresh-1' });
    expect(calls.filter((c) => c.key === 'GET /me/favourites').map((c) => c.auth)).toEqual([NEW]);
    expect(localStorage.getItem('otb_token')).toBe(NEW);
    expect(localStorage.getItem('otb_refresh_token')).toBe('refresh-2');
    expect(screen.getByRole('button', { name: 'Account: thandi' })).toBeTruthy();
  });

  it('refreshes and retries once when the API refuses a token that looked fine', async () => {
    const looksFine = jwt('revoked', 600);
    signedInWith(looksFine);
    const calls = fakeApi({ ...BASE, 'POST /auth/refresh': [200, { access_token: NEW, refresh_token: 'refresh-2' }] });
    renderApp();

    expect(await screen.findByRole('heading', { name: 'Truth Coffee Roasting' })).toBeTruthy();
    expect(calls.filter((c) => c.key === 'GET /me/favourites').map((c) => c.auth)).toEqual([looksFine, NEW]);
  });

  it('signs out when the refresh is refused', async () => {
    signedInWith(OLD);
    fakeApi({ ...BASE, 'POST /auth/refresh': [401, { detail: 'Session expired, please sign in again' }] });
    renderApp('/discover');

    expect(await screen.findByText('Your session has expired. Please sign in again.')).toBeTruthy();
    expect(screen.queryByRole('button', { name: 'Account: thandi' })).toBeNull();
    expect(localStorage.getItem('otb_token')).toBeNull();
    expect(localStorage.getItem('otb_refresh_token')).toBeNull();
  });

  it('stays signed in when the refresh fails with a network error', async () => {
    signedInWith(OLD);
    const calls = fakeApi({ ...BASE, 'POST /auth/refresh': 'offline' });
    renderApp('/discover');

    await vi.waitFor(() => expect(calls.some((c) => c.key === 'POST /auth/refresh')).toBe(true));
    await act(async () => { await new Promise((r) => setTimeout(r, 50)); });
    expect(screen.getByRole('button', { name: 'Account: thandi' })).toBeTruthy();
    expect(localStorage.getItem('otb_refresh_token')).toBe('refresh-1');
  });

  it('uses the pair another tab already refreshed instead of refreshing again', async () => {
    signedInWith(OLD);
    const calls = fakeApi({ ...BASE, 'POST /auth/refresh': [401, { detail: 'Session expired, please sign in again' }] });
    // The other tab rotated the token while this one was loading.
    localStorage.setItem('otb_token', NEW);
    localStorage.setItem('otb_refresh_token', 'refresh-2');
    render(<MemoryRouter initialEntries={['/favorites']}><App initialSession={{ token: OLD, username: 'thandi' }} /></MemoryRouter>);

    expect(await screen.findByRole('heading', { name: 'Truth Coffee Roasting' })).toBeTruthy();
    expect(calls.some((c) => c.key === 'POST /auth/refresh')).toBe(false);
  });

  it('signs out when another tab signs out', async () => {
    signedInWith(NEW);
    fakeApi(BASE);
    renderApp('/discover');
    await screen.findByRole('button', { name: 'Account: thandi' });

    localStorage.clear();
    act(() => { window.dispatchEvent(new StorageEvent('storage', { key: 'otb_token', newValue: null })); });

    await vi.waitFor(() => expect(screen.queryByRole('button', { name: 'Account: thandi' })).toBeNull());
  });

  it('logs the refresh family out on the server when signing out', async () => {
    signedInWith(NEW);
    const calls = fakeApi({ ...BASE, 'POST /auth/logout': [204, null] });
    renderApp('/discover');

    fireEvent.click(await screen.findByRole('button', { name: 'Account: thandi' }));
    fireEvent.click(screen.getByRole('menuitem', { name: /log out/i }));

    await vi.waitFor(() => expect(calls.find((c) => c.key === 'POST /auth/logout')?.body).toEqual({ refresh_token: 'refresh-1' }));
    expect(localStorage.getItem('otb_refresh_token')).toBeNull();
  });
});
