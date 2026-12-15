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
const CHAT = { id: 'chat-1', city: 'cape-town', state: 'collecting', brief: { city: 'cape-town' }, messages: [], plan_versions: [],
  created_at: '2026-12-03T08:00:00', updated_at: '2026-12-03T08:00:00' };
const STOP = { index: 1, slot_kind: 'activity', start_time: '09:00', end_time: '12:00', name: 'Test Bistro', area: 'Gardens',
  maps_url: 'https://www.google.com/maps/search/?api=1&query=Test+Bistro', title: 'Test Bistro', why: 'Good breakfast.', tip: null,
  cost_min: 100, cost_max: 120, cost_basis: 'category_band', badges: [], sources: [], travel_to_next: null };

function sse(events) {
  return events.map((e) => `event: ${e.type}\ndata: ${JSON.stringify({ demo: false, ...e })}\n\n`).join('');
}
const PLAN = [200, sse([
  { type: 'plan.stop', stop: STOP },
  { type: 'plan.done', plan_version_id: 'pv-1', title: 'A day out in Cape Town', total_min: 100, total_max: 120, currency: 'ZAR', notes: [] },
  { type: 'message', text: 'Happy with this plan, or want to change something?', chips: [{ label: 'Looks good', payload: { action: 'looks_good' } }] },
]), 'text/event-stream'];
const OUT_OF_PLANS = [200, sse([{ type: 'error', code: 'account_required', retryable: false,
  message: 'Guests can make a few Plans a day. Create a free account to keep planning.' }]), 'text/event-stream'];

// A fake API: "METHOD /path" -> [status, body] or a function of the request.
function fakeApi(routes) {
  const calls = [];
  vi.stubGlobal('fetch', vi.fn(async (url, init = {}) => {
    const key = `${init.method || 'GET'} ${new URL(url).pathname.replace('/api/v1', '')}`;
    const auth = (init.headers?.Authorization || '').replace('Bearer ', '');
    calls.push({ key, auth, body: init.body ? JSON.parse(init.body) : undefined });
    let answer = routes[key] || [404, { detail: 'Not found' }];
    if (typeof answer === 'function') answer = answer({ auth, calls });
    const [status, body, type = 'application/json'] = answer;
    return new Response(typeof body === 'string' ? body : JSON.stringify(body), { status, headers: { 'Content-Type': type } });
  }));
  return calls;
}

const BASE = {
  'GET /cities': [200, CITIES],
  'GET /me/favourites': [200, []],
  'GET /itineraries/': [200, []],
  'POST /auth/guest': [201, { access_token: GUEST, token_type: 'bearer', is_guest: true }],
  'POST /auth/register': [201, { access_token: ACCOUNT, token_type: 'bearer' }],
  'GET /auth/me': [200, { id: 1, username: 'thandi', email: 't@example.com' }],
  'POST /chats': [201, CHAT],
};
const MESSAGES = 'POST /chats/chat-1/messages';

function renderAt(path) {
  render(<MemoryRouter initialEntries={[path]}><App initialSession={SIGNED_OUT} /></MemoryRouter>);
}

async function planADay(text = 'A R500 day with good food') {
  const box = await screen.findByPlaceholderText('Type a message');
  await vi.waitFor(() => expect(box.disabled).toBe(false));
  fireEvent.change(box, { target: { value: text } });
  fireEvent.submit(box.closest('form'));
}
// Sign-up, then the retried message: allow for a loaded machine running every test file at once.
const planShown = () => screen.findByRole('heading', { name: 'Test Bistro' }, { timeout: 3000 });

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
    const calls = fakeApi({ ...BASE, [MESSAGES]: PLAN });
    renderAt('/plan');

    await planADay();

    expect(await planShown()).toBeTruthy();
    expect(calls.find((c) => c.key === MESSAGES).auth).toBe(GUEST);
    expect(screen.queryByRole('dialog')).toBeNull();
    expect(localStorage.getItem('otb_guest_token')).toBe(GUEST); // a refresh keeps the guest
  });

  it("a guest's last Plan of the day asks for an account, then plans without another tap", async () => {
    const calls = fakeApi({ ...BASE, [MESSAGES]: ({ auth }) => (auth === ACCOUNT ? PLAN : OUT_OF_PLANS) });
    renderAt('/plan');
    await planADay();

    const dialog = await screen.findByRole('dialog');
    expect(within(dialog).getByText('Create a free account for more Plans today.')).toBeTruthy();
    signUp(dialog);

    expect(await planShown()).toBeTruthy();
    expect(calls.find((c) => c.key === 'POST /auth/register').auth).toBe(GUEST); // so the API keeps the guest's chats
    const sent = calls.filter((c) => c.key === MESSAGES);
    expect(sent.map((c) => c.auth)).toEqual([GUEST, ACCOUNT]);
    expect(sent[1].body).toEqual(sent[0].body); // the same message, asked again
  });
});

describe('the sign-up sheet', () => {
  it('opens with the reason and closes leaving the page as it was', async () => {
    fakeApi({ ...BASE, [MESSAGES]: PLAN });
    renderAt('/plan');
    await planADay();
    await planShown();

    fireEvent.click(screen.getAllByRole('button', { name: /save to history/i })[0]);
    const dialog = await screen.findByRole('dialog');
    expect(within(dialog).getByRole('radio', { name: 'Create account' }).getAttribute('aria-checked')).toBe('true');

    fireEvent.click(within(dialog).getByRole('button', { name: 'Not now' }));

    expect(screen.queryByRole('dialog')).toBeNull();
    expect(screen.getByRole('heading', { name: 'Test Bistro' })).toBeTruthy(); // the Plan is still there
  });
});

describe('the soft prompt', () => {
  it('shows once after a few messages, with Continue as guest, which hides it for 7 days', async () => {
    fakeApi({ ...BASE, [MESSAGES]: PLAN });
    renderAt('/plan');

    for (let i = 1; i <= SOFT_PROMPT_AFTER; i += 1) {
      await planADay(`Plan number ${i}`);
      await screen.findAllByText(`Plan number ${i}`);
      if (i < SOFT_PROMPT_AFTER) {
        await vi.waitFor(() => expect(screen.getAllByText('Happy with this plan, or want to change something?').length).toBe(i));
        expect(screen.queryByRole('dialog')).toBeNull();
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
