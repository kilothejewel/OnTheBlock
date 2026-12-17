// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen } from '@testing-library/react';
import { MemoryRouter } from 'react-router';
import App from '../App';
import { resetCities } from '../lib/cities';

// Deleting an account (#61): a public page that explains it, and the form for a signed-in account.

const SIGNED_IN = { token: 'account.payload.sig', username: 'thandi' };
const CITIES = [{ slug: 'cape-town', name: 'Cape Town', province: 'Western Cape', country_code: 'ZA', currency: 'ZAR', status: 'beta' }];

function fakeApi(routes) {
  const calls = [];
  vi.stubGlobal('fetch', vi.fn(async (url, init = {}) => {
    const key = `${init.method || 'GET'} ${new URL(url).pathname.replace('/api/v1', '')}`;
    calls.push({ key, body: init.body ? JSON.parse(init.body) : undefined });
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

describe('deleting an account', () => {
  it('is in the account menu', async () => {
    fakeApi(BASE);
    renderAt('/discover', SIGNED_IN);
    fireEvent.click(await screen.findByRole('button', { name: 'Account: thandi' }));
    fireEvent.click(screen.getByRole('menuitem', { name: /delete account/i }));
    expect(await screen.findByRole('heading', { level: 1, name: 'Delete your account' })).toBeTruthy();
  });

  it('explains what goes to visitors who are not signed in', async () => {
    fakeApi(BASE);
    renderAt('/account/delete', { token: '', username: '' });
    expect(await screen.findByRole('heading', { level: 1, name: 'Delete your account' })).toBeTruthy();
    expect(screen.getByText(/your chats and every Plan made in them/)).toBeTruthy();
    expect(screen.queryByLabelText('Password')).toBeNull();
  });

  it('asks for the password and a confirmation, then deletes and signs out', async () => {
    const calls = fakeApi({ ...BASE, 'DELETE /auth/me': [204, null] });
    renderAt('/account/delete', SIGNED_IN);

    const button = await screen.findByRole('button', { name: /delete my account/i });
    fireEvent.change(screen.getByLabelText('Password'), { target: { value: 'supersecret123' } });
    expect(button.disabled).toBe(true); // not until they tick the box
    fireEvent.click(screen.getByRole('checkbox'));
    fireEvent.click(button);

    expect(await screen.findByText('Your account and everything in it is deleted.')).toBeTruthy();
    expect(calls.find((c) => c.key === 'DELETE /auth/me').body).toEqual({ password: 'supersecret123' });
    expect(localStorage.getItem('otb_token')).toBeNull();
    expect(screen.queryByRole('button', { name: 'Account: thandi' })).toBeNull(); // signed out
  });

  it('says so when the password is wrong, and stays signed in', async () => {
    fakeApi({ ...BASE, 'DELETE /auth/me': [403, { detail: "That password isn't right." }] });
    renderAt('/account/delete', SIGNED_IN);

    fireEvent.change(await screen.findByLabelText('Password'), { target: { value: 'nope' } });
    fireEvent.click(screen.getByRole('checkbox'));
    fireEvent.click(screen.getByRole('button', { name: /delete my account/i }));

    expect((await screen.findByRole('alert')).textContent).toBe("That password isn't right.");
    expect(screen.getByRole('button', { name: 'Account: thandi' })).toBeTruthy();
  });
});
