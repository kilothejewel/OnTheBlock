// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen, within } from '@testing-library/react';
import { MemoryRouter } from 'react-router';
import App from '../App';
import { resetCities } from '../lib/cities';
import { SOFT_PROMPT_AFTER, shouldShowSoftPrompt, snoozeSoftPrompt, softPromptSnoozed } from '../lib/accountPrompt';

// No login wall (#126): visitors plan as guests, and the sign-in sheet opens
// only when they want to keep something, or once after a few uses.

const ACCOUNT = 'account.payload.sig';
const GUEST = 'guest.payload.sig';
const SIGNED_OUT = { token: '', username: '' };
const CITIES = [{ slug: 'cape-town', name: 'Cape Town', province: 'Western Cape', country_code: 'ZA', currency: 'ZAR', status: 'beta' }];
const PLAN = {
  title: 'A day out in Cape Town', destination: 'Cape Town', budget: '$$', duration_days: 1, city: 'cape-town', currency: 'ZAR',
  items: [{ day: 1, time: '09:00 AM', activity: 'Breakfast', location: 'Test Bistro', estimated_cost: 120, verified: false }],
};

// A fake API: "METHOD /path" -> [status, body] or a function of the request.
function fakeApi(routes) {
  const calls = [];
  vi.stubGlobal('fetch', vi.fn(async (url, init = {}) => {
    const key = `${init.method || 'GET'} ${new URL(url).pathname.replace('/api/v1', '')}`;
    const auth = (init.headers?.Authorization || '').replace('Bearer ', '');
    calls.push({ key, auth, body: init.body ? JSON.parse(init.body) : undefined });
    let answer = routes[key] || [404, { detail: 'Not found' }];
    if (typeof answer === 'function') answer = answer({ auth, calls });
    const [status, body] = answer;
    return new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } });
  }));
  return calls;
}

const BASE = {
  'GET /cities': [200, CITIES],
  'GET /hotspots/': [200, []],
  'GET /itineraries/': [200, []],
  'POST /auth/guest': [201, { access_token: GUEST, token_type: 'bearer', is_guest: true }],
  'POST /auth/register': [201, { access_token: ACCOUNT, token_type: 'bearer' }],
  'GET /auth/me': [200, { id: 1, username: 'thandi', email: 't@example.com' }],
};

function renderAt(path) {
  render(<MemoryRouter initialEntries={[path]}><App initialSession={SIGNED_OUT} /></MemoryRouter>);
}

async function planADay() {
  fireEvent.click(await screen.findByRole('radio', { name: /moderate/i }));
  fireEvent.click(screen.getByRole('button', { name: /plan my day/i }));
}

function signUp(dialog) {
  fireEvent.change(within(dialog).getByLabelText('Email'), { target: { value: 't@example.com' } });
  fireEvent.change(within(dialog).getByLabelText('Username'), { target: { value: 'thandi' } });
  fireEvent.change(within(dialog).getByLabelText('Password'), { target: { value: 'supersecret123' } });
  const submit = within(dialog).getAllByRole('button', { name: /create account/i }).find((b) => b.type === 'submit');
  fireEvent.click(submit);
}

beforeEach(() => {
  window.scrollTo = vi.fn();
  localStorage.clear();
  sessionStorage.clear();
  resetCities();
});

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

describe('planning without an account', () => {
  it('starts a guest session on the first Plan and plans with it', async () => {
    const calls = fakeApi({ ...BASE, 'POST /itineraries/generate': [200, PLAN] });
    renderAt('/plan');

    await planADay();

    expect(await screen.findByRole('heading', { name: PLAN.title })).toBeTruthy();
    const generate = calls.find((c) => c.key === 'POST /itineraries/generate');
    expect(generate.auth).toBe(GUEST);
    expect(screen.queryByRole('dialog')).toBeNull();
    expect(localStorage.getItem('otb_guest_token')).toBe(GUEST); // a refresh keeps the guest
  });

  it('a guest\'s 2nd Plan today asks for an account, then plans without another tap', async () => {
    const calls = fakeApi({
      ...BASE,
      'POST /itineraries/generate': ({ auth }) => (auth === ACCOUNT ? [200, PLAN] : [401, { code: 'account_required', message: 'Create a free account to save this.' }]),
    });
    renderAt('/plan');
    await planADay();

    const dialog = await screen.findByRole('dialog');
    expect(within(dialog).getByText('Create a free account for more Plans today.')).toBeTruthy();
    signUp(dialog);

    expect(await screen.findByRole('heading', { name: PLAN.title })).toBeTruthy();
    const register = calls.find((c) => c.key === 'POST /auth/register');
    expect(register.auth).toBe(GUEST); // so the API keeps the guest's chats
  });
});

describe('the sign-up sheet', () => {
  it('opens with the reason and closes leaving the page as it was', async () => {
    fakeApi({ ...BASE, 'POST /itineraries/generate': [200, PLAN] });
    renderAt('/plan');
    await planADay();
    await screen.findByRole('heading', { name: PLAN.title });

    fireEvent.click(screen.getAllByRole('button', { name: /save to history/i })[0]);
    const dialog = await screen.findByRole('dialog');
    expect(within(dialog).getByText('Create a free account to save this plan to History.')).toBeTruthy();
    expect(within(dialog).getByRole('radio', { name: 'Create account' }).getAttribute('aria-checked')).toBe('true');

    fireEvent.click(within(dialog).getByRole('button', { name: 'Not now' }));

    expect(screen.queryByRole('dialog')).toBeNull();
    expect(screen.getByRole('heading', { name: PLAN.title })).toBeTruthy(); // the Plan is still there
  });

  it('saves the Plan to History after sign-up without tapping Save again', async () => {
    const calls = fakeApi({
      ...BASE,
      'POST /itineraries/generate': [200, PLAN],
      'POST /itineraries/': ({ auth }) => (auth === ACCOUNT ? [201, { id: 9, user_id: 1, created_at: '2026-12-03T10:00:00', ...PLAN }] : [401, { code: 'account_required' }]),
      'GET /itineraries/9': [200, { id: 9, user_id: 1, created_at: '2026-12-03T10:00:00', ...PLAN }],
    });
    renderAt('/plan');
    await planADay();
    await screen.findByRole('heading', { name: PLAN.title });

    fireEvent.click(screen.getAllByRole('button', { name: /save to history/i })[0]);
    signUp(await screen.findByRole('dialog'));

    await vi.waitFor(() => expect(calls.some((c) => c.key === 'POST /itineraries/' && c.auth === ACCOUNT)).toBe(true));
    expect(await screen.findByText('Saved to History.')).toBeTruthy();
    expect(localStorage.getItem('otb_guest_token')).toBeNull(); // the guest became the account
  });
});

describe('the soft prompt', () => {
  it('shows once after the 3rd Plan, with Continue as guest, which hides it for 7 days', async () => {
    fakeApi({ ...BASE, 'POST /itineraries/generate': [200, PLAN] });
    renderAt('/plan');

    for (let i = 1; i <= SOFT_PROMPT_AFTER; i += 1) {
      await planADay();
      await screen.findByRole('heading', { name: PLAN.title });
      if (i < SOFT_PROMPT_AFTER) {
        expect(screen.queryByRole('dialog')).toBeNull();
        fireEvent.click(screen.getAllByRole('button', { name: 'Change city or budget' })[0]);
      }
    }

    const dialog = await screen.findByRole('dialog');
    expect(within(dialog).getByText('Enjoying the block?')).toBeTruthy();
    fireEvent.click(within(dialog).getByRole('button', { name: 'Continue as guest' }));

    expect(screen.queryByRole('dialog')).toBeNull();
    expect(softPromptSnoozed()).toBe(true);
  });

  it('follows its rules', () => {
    const base = { count: 3, signedIn: false, snoozed: false, shownThisVisit: false };
    expect(shouldShowSoftPrompt(base)).toBe(true);
    expect(shouldShowSoftPrompt({ ...base, count: 2 })).toBe(false);
    expect(shouldShowSoftPrompt({ ...base, signedIn: true })).toBe(false);
    expect(shouldShowSoftPrompt({ ...base, snoozed: true })).toBe(false);
    expect(shouldShowSoftPrompt({ ...base, shownThisVisit: true })).toBe(false);

    const now = Date.UTC(2026, 11, 3);
    snoozeSoftPrompt(now);
    expect(softPromptSnoozed(now + 6 * 24 * 3600 * 1000)).toBe(true);
    expect(softPromptSnoozed(now + 8 * 24 * 3600 * 1000)).toBe(false);
  });
});
