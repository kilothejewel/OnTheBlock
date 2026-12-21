// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen, within } from '@testing-library/react';
import { MemoryRouter } from 'react-router';
import App from '../App';
import { resetCities } from '../lib/cities';

// The chat planner page (#103) against a fake API that streams events.

const GUEST = 'guest.payload.sig';
const ACCOUNT = 'account.payload.sig';
const SIGNED_OUT = { token: '', username: '' };
const CITIES = [{ slug: 'cape-town', name: 'Cape Town', province: 'Western Cape', country_code: 'ZA', currency: 'ZAR', status: 'launched' }];
const CHAT = { id: 'chat-1', city: 'cape-town', state: 'collecting', brief: { city: 'cape-town' }, messages: [], plan_versions: [],
  created_at: '2026-12-03T08:00:00', updated_at: '2026-12-03T08:00:00' };

const STOP = (index, name, extra = {}) => ({
  index, slot_kind: 'activity', start_time: index === 1 ? '09:00' : '13:00', end_time: '12:00', name, area: 'Newlands',
  maps_url: `https://www.google.com/maps/search/?api=1&query=${name}`, title: name, why: `Why ${name}.`, tip: null,
  cost_min: index === 1 ? 0 : 200, cost_max: index === 1 ? 0 : 300, cost_basis: 'category_band', badges: [], sources: [],
  travel_to_next: index === 1 ? { mode: 'e_hailing', minutes: 18, cost_min: 60, cost_max: 90 } : null, ...extra,
});

function sse(events) {
  return events.map((e) => `event: ${e.type}\ndata: ${JSON.stringify({ demo: false, ...e })}\n\n`).join(': keep-alive\n\n');
}

const PLAN_STREAM = sse([
  { type: 'brief', brief: { city: 'cape-town', budget_amount: 1000, interests: [{ interest: 'nature', weight: 1 }], mode: 'day' }, missing: null },
  { type: 'status', text: 'Finding nature spots in Cape Town…' },
  { type: 'plan.stop', stop: STOP(1, 'Kirstenbosch') },
  { type: 'plan.stop', stop: STOP(2, 'Kloof Street House') },
  { type: 'plan.done', plan_version_id: 'pv-1', title: 'A green day in Cape Town', total_min: 260, total_max: 390, currency: 'ZAR', notes: [] },
  { type: 'message', text: 'Happy with this plan, or want to change something?', chips: [
    { label: 'Looks good', payload: { action: 'looks_good' } }, { label: 'Make it cheaper', payload: { action: 'cheaper' } }] },
]);

function fakeApi(routes) {
  const calls = [];
  vi.stubGlobal('fetch', vi.fn(async (url, init = {}) => {
    const key = `${init.method || 'GET'} ${new URL(url).pathname.replace('/api/v1', '')}`;
    const auth = (init.headers?.Authorization || '').replace('Bearer ', '');
    const body = init.body ? JSON.parse(init.body) : undefined;
    calls.push({ key, auth, body });
    let answer = routes[key] || [404, { detail: 'Not found' }];
    if (typeof answer === 'function') answer = answer({ auth, body, calls });
    const [status, payload, type = 'application/json'] = answer;
    return new Response(typeof payload === 'string' ? payload : JSON.stringify(payload), { status, headers: { 'Content-Type': type } });
  }));
  return calls;
}

const BASE = {
  'GET /cities': [200, CITIES],
  'GET /me/favourites': [200, []],
  'GET /itineraries/': [200, []],
  'POST /auth/guest': [201, { access_token: GUEST, token_type: 'bearer', is_guest: true }],
  'POST /auth/register': [201, { access_token: ACCOUNT, token_type: 'bearer' }],
  'POST /chats': [201, CHAT],
};

function renderAt(path) {
  render(<MemoryRouter initialEntries={[path]}><App initialSession={SIGNED_OUT} /></MemoryRouter>);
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

describe('the chat planner', () => {
  it('plans without an account: a guest session, a new chat, and the Plan streams in with its total', async () => {
    const calls = fakeApi({ ...BASE, 'POST /chats/chat-1/messages': [200, PLAN_STREAM, 'text/event-stream'] });
    renderAt('/plan/cape-town');

    fireEvent.click(await screen.findByRole('button', { name: 'R500 day of beaches and coffee' }));

    expect(await screen.findByRole('heading', { name: 'Kirstenbosch' })).toBeTruthy();
    expect(screen.getByRole('heading', { name: 'Kloof Street House' })).toBeTruthy();
    expect(screen.getByText('≈R260–R390 of R1,000 per person')).toBeTruthy();
    // the UI's total is the API's total (#104), split into places and transport
    expect(screen.getByText('Places R300')).toBeTruthy();
    expect(screen.getByText('Transport R90')).toBeTruthy();
    expect(screen.getByText('R610 left')).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: 'R200–R300' }));
    expect(screen.getByText("Per person, based on what this kind of place usually costs.")).toBeTruthy();
    expect(screen.getByText(/E-hailing · 18 min · R60–R90/)).toBeTruthy();
    expect(screen.getByText('Happy with this plan, or want to change something?')).toBeTruthy();
    expect(screen.getAllByText('Google Maps').length).toBeGreaterThan(0);

    const keys = calls.map((c) => c.key);
    expect(keys).toContain('POST /auth/guest');
    expect(keys.indexOf('POST /chats')).toBeLessThan(keys.indexOf('POST /chats/chat-1/messages'));
    const sent = calls.find((c) => c.key === 'POST /chats/chat-1/messages');
    expect(sent.auth).toBe(GUEST);
    expect(sent.body).toEqual({ content: 'R500 day of beaches and coffee' });
  });

  it('says transport is not confirmed, and the headroom is an upper bound, when prices are missing', async () => {
    const unpriced = { mode: 'e_hailing', minutes: 21, cost_min: null, cost_max: null };
    fakeApi({ ...BASE, 'POST /chats/chat-1/messages': [200, sse([
      { type: 'brief', brief: { city: 'cape-town', budget_amount: 600, mode: 'day' }, missing: null },
      { type: 'plan.stop', stop: STOP(1, 'Kirstenbosch', { cost_min: 110, cost_max: 110, travel_to_next: unpriced }) },
      { type: 'plan.stop', stop: STOP(2, 'La Colombe', { cost_min: null, cost_max: null }) },
      { type: 'plan.done', plan_version_id: 'pv-1', title: 'A day', total_min: 110, total_max: 110, currency: 'ZAR', notes: [] },
    ]), 'text/event-stream'] });
    renderAt('/plan/cape-town');
    fireEvent.click(await screen.findByRole('button', { name: 'R500 day of beaches and coffee' }));
    expect(await screen.findByText('Transport not confirmed')).toBeTruthy();
    expect(screen.getByText('Up to R490 left')).toBeTruthy();
  });

  it('shows badges in sentence case, and leaves "not confirmed" off a Demo Plan', async () => {
    const badges = ['not confirmed', 'hours not confirmed', 'price not confirmed'];
    const stream = (demo) => sse([
      { type: 'plan.stop', stop: STOP(1, 'Kirstenbosch', { badges }), demo },
      { type: 'plan.done', plan_version_id: 'pv-1', title: 'A green day', total_min: 0, total_max: 0, currency: 'ZAR', notes: [], demo },
    ]);
    fakeApi({ ...BASE, 'POST /chats/chat-1/messages': [200, stream(false), 'text/event-stream'] });
    renderAt('/plan/cape-town');
    fireEvent.click(await screen.findByRole('button', { name: 'R500 day of beaches and coffee' }));
    expect(await screen.findByText('Not confirmed')).toBeTruthy();
    expect(screen.getByText('Hours not confirmed')).toBeTruthy();
    cleanup();

    fakeApi({ ...BASE, 'POST /chats/chat-1/messages': [200, stream(true), 'text/event-stream'] });
    renderAt('/plan/cape-town');
    fireEvent.click(await screen.findByRole('button', { name: 'R500 day of beaches and coffee' }));
    expect(await screen.findByText('Demo: sample places, not checked live.')).toBeTruthy();
    expect(screen.queryByText('Not confirmed')).toBeNull();
    expect(screen.getByText('Hours not confirmed')).toBeTruthy();
  });

  it('turns the app dark for a Night out, and back to the day look for a new plan', async () => {
    const night = PLAN_STREAM.replace('"mode":"day"', '"mode":"night"');
    fakeApi({ ...BASE, 'POST /chats/chat-1/messages': [200, night, 'text/event-stream'] });
    renderAt('/plan/cape-town');
    const starter = await screen.findByRole('button', { name: 'R500 day of beaches and coffee' });
    expect(document.documentElement.dataset.theme).toBeUndefined();

    fireEvent.click(starter);
    await vi.waitFor(() => expect(document.documentElement.dataset.theme).toBe('dark'));

    fireEvent.click(await screen.findByRole('button', { name: 'New plan' }));
    await vi.waitFor(() => expect(document.documentElement.dataset.theme).toBeUndefined());
  });

  it('keeps the look someone picked, whatever the Plan', async () => {
    fakeApi({ ...BASE, 'POST /chats/chat-1/messages': [200, PLAN_STREAM, 'text/event-stream'] });
    renderAt('/plan/cape-town');
    fireEvent.click(await screen.findByRole('button', { name: /^Look: automatic/ }));
    fireEvent.click(screen.getByRole('button', { name: /^Look: day/ }));
    expect(document.documentElement.dataset.theme).toBe('dark');

    fireEvent.click(screen.getByRole('button', { name: 'R500 day of beaches and coffee' }));
    expect(await screen.findByRole('heading', { name: 'Kirstenbosch' })).toBeTruthy();
    expect(document.documentElement.dataset.theme).toBe('dark');
  });

  it('takes you to the message box when Send is pressed with nothing typed', async () => {
    const calls = fakeApi(BASE);
    renderAt('/plan/cape-town');
    const box = await screen.findByLabelText('Message');
    fireEvent.click(screen.getByRole('button', { name: 'Send' }));
    expect(document.activeElement).toBe(box);
    expect(calls.map((c) => c.key)).not.toContain('POST /chats');
  });

  it('sends chips back as structured messages and picks several interests at once', async () => {
    const ask = sse([{ type: 'message', text: 'What are you into?', chips: [
      { label: 'Nature', payload: { field: 'interests', value: ['nature'] } },
      { label: 'Food', payload: { field: 'interests', value: ['food'] } },
      { label: 'Clubbing', payload: { field: 'interests', value: ['clubbing'] } }] }]);
    const calls = fakeApi({ ...BASE, 'POST /chats/chat-1/messages': ({ calls: c }) => [200, c.filter((x) => x.key.endsWith('/messages')).length === 1 ? ask : sse([]), 'text/event-stream'] });
    renderAt('/plan/cape-town');

    fireEvent.change(await screen.findByLabelText('Message'), { target: { value: 'hi' } });
    fireEvent.click(screen.getByRole('button', { name: 'Send' }));
    fireEvent.click(await screen.findByRole('button', { name: 'Nature' }));
    fireEvent.click(screen.getByRole('button', { name: 'Clubbing' }));
    fireEvent.click(screen.getByRole('button', { name: 'Done' }));

    await vi.waitFor(() => expect(calls.filter((c) => c.key.endsWith('/messages'))).toHaveLength(2));
    expect(calls.filter((c) => c.key.endsWith('/messages'))[1].body).toEqual({ chip: { field: 'interests', value: ['nature', 'clubbing'] } });
  });

  it('shows an error with a retry button, and retrying sends the same message again', async () => {
    let attempts = 0;
    fakeApi({ ...BASE, 'POST /chats/chat-1/messages': () => {
      attempts += 1;
      return attempts === 1
        ? [200, sse([{ type: 'error', code: 'server_error', message: 'Something went wrong on our side. Please try again.', retryable: true }]), 'text/event-stream']
        : [200, PLAN_STREAM, 'text/event-stream'];
    } });
    renderAt('/plan/cape-town');

    fireEvent.click(await screen.findByRole('button', { name: 'R500 day of beaches and coffee' }));
    fireEvent.click(await screen.findByRole('button', { name: /try again/i }));

    expect(await screen.findByRole('heading', { name: 'Kirstenbosch' })).toBeTruthy();
    expect(attempts).toBe(2);
  });

  it('restores the chat and its latest Plan after a refresh', async () => {
    localStorage.setItem('otb_chat_cape-town', 'chat-1');
    localStorage.setItem('otb_guest_token', GUEST);
    fakeApi({ ...BASE, 'GET /chats/chat-1': [200, { ...CHAT, state: 'reviewing',
      messages: [{ id: 1, role: 'user', content: 'Nature day, R1000', created_at: '2026-12-03T08:00:00' },
        { id: 2, role: 'assistant', content: 'Happy with this plan, or want to change something?', created_at: '2026-12-03T08:01:00' }],
      plan_versions: [{ id: 'pv-1', brief_version: 3, created_at: '2026-12-03T08:01:00', trace_id: null, data: {
        intro: 'A green day in Cape Town', total_min: 0, total_max: 0, notes: [],
        stops: [{ slot_id: 's1', slot_kind: 'activity', day: 1, start_time: '09:00', end_time: '12:00', title: 'Kirstenbosch',
          description: 'Gardens on the mountain.', cost_min: 0, cost_max: 0, cost_basis: 'fee_table', badges: [], google_place_id: 'ChIJk' }] } }] }] });
    renderAt('/plan/cape-town');

    expect(await screen.findByText('Nature day, R1000')).toBeTruthy();
    expect(await screen.findByRole('heading', { name: 'Kirstenbosch' })).toBeTruthy();
    expect(screen.getByText('Gardens on the mountain.')).toBeTruthy();
  });

  it('saving as a guest opens the sign-up sheet, then saves with the new account', async () => {
    const calls = fakeApi({ ...BASE, 'POST /chats/chat-1/messages': ({ body }) => (body.action
      ? [200, sse([{ type: 'message', text: 'Saved to History. Ask me anything about these places.', chips: [] }]), 'text/event-stream']
      : [200, PLAN_STREAM, 'text/event-stream']),
    'POST /itineraries/': [200, { id: 7, title: 'A green day in Cape Town', destination: 'Cape Town', budget: 'R1,000 pp',
      duration_days: 1, city: 'cape-town', currency: 'ZAR', items: [], user_id: 1, created_at: '2026-12-03T08:00:00' }] });
    renderAt('/plan/cape-town');

    fireEvent.click(await screen.findByRole('button', { name: 'R500 day of beaches and coffee' }));
    fireEvent.click(await screen.findByRole('button', { name: 'Save to History' }));

    const dialog = await screen.findByRole('dialog');
    fireEvent.change(within(dialog).getByLabelText('Email'), { target: { value: 't@example.com' } });
    fireEvent.change(within(dialog).getByLabelText('Username'), { target: { value: 'thandi' } });
    fireEvent.change(within(dialog).getByLabelText('Password'), { target: { value: 'supersecret123' } });
    fireEvent.click(within(dialog).getAllByRole('button', { name: /create account/i }).find((b) => b.type === 'submit'));

    expect(await screen.findByText('Saved to History. Ask me anything about these places.')).toBeTruthy();
    const save = calls.filter((c) => c.key === 'POST /chats/chat-1/messages').pop();
    expect(save.body).toEqual({ action: { action: 'looks_good' } });
    expect(save.auth).toBe(ACCOUNT);
    // History gets the server's copy of the Plan, by its id: Stops are never sent (#101)
    await vi.waitFor(() => expect(calls.some((c) => c.key === 'POST /itineraries/')).toBe(true));
    const trip = calls.find((c) => c.key === 'POST /itineraries/');
    expect(trip.body).toEqual({ plan_version_id: 'pv-1' });
    expect(trip.auth).toBe(ACCOUNT);
  });

  it('shows what a change did, and Undo brings the previous Plan back', async () => {
    const changed = sse([
      { type: 'plan.change', summary: 'Swapped Kloof Street House for Mzoli\'s Place.', previous_version_id: 'pv-1' },
      { type: 'plan.stop', stop: STOP(1, 'Kirstenbosch') },
      { type: 'plan.stop', stop: STOP(2, "Mzoli's Place") },
      { type: 'plan.done', plan_version_id: 'pv-2', title: 'A green day in Cape Town', total_min: 160, total_max: 240, currency: 'ZAR', notes: [] },
      { type: 'message', text: 'Happy with this plan, or want to change something?', chips: [] },
    ]);
    const restored = { ...CHAT, state: 'reviewing', plan_versions: [{ id: 'pv-3', brief_version: 3, created_at: '2026-12-03T09:00:00', trace_id: null,
      data: { intro: 'A green day in Cape Town', total_min: 260, total_max: 390, notes: [], stops: [
        { slot_id: 's1', slot_kind: 'activity', day: 1, start_time: '09:00', end_time: '12:00', title: 'Kirstenbosch', description: 'Gardens.', badges: [] },
        { slot_id: 's2', slot_kind: 'lunch', day: 1, start_time: '13:00', end_time: '14:30', title: 'Kloof Street House', description: 'Lunch.', badges: [] }] } }] };
    const calls = fakeApi({ ...BASE,
      'POST /chats/chat-1/messages': ({ body }) => [200, body.action ? changed : PLAN_STREAM, 'text/event-stream'],
      'POST /chats/chat-1/revert': [201, { id: 'pv-3' }],
      'GET /chats/chat-1': [200, restored] });
    renderAt('/plan/cape-town');

    fireEvent.click(await screen.findByRole('button', { name: 'R500 day of beaches and coffee' }));
    fireEvent.click(await screen.findByRole('button', { name: 'Make it cheaper' }));
    expect(await screen.findByText("Swapped Kloof Street House for Mzoli's Place.")).toBeTruthy();
    expect(screen.getByRole('heading', { name: "Mzoli's Place" })).toBeTruthy();

    fireEvent.click(screen.getByRole('button', { name: /undo/i }));

    expect(await screen.findByRole('heading', { name: 'Kloof Street House' })).toBeTruthy();
    expect(calls.find((c) => c.key === 'POST /chats/chat-1/revert').body).toEqual({ version_id: 'pv-1' });
    expect(screen.queryByText("Swapped Kloof Street House for Mzoli's Place.")).toBeNull();
  });

  it('shows why a message was refused, with no retry, when a limit is reached (#116)', async () => {
    const text = "You've sent 40 messages today, the daily limit. You can send more after 02:00 tomorrow.";
    fakeApi({ ...BASE, 'POST /chats/chat-1/messages': [429, { code: 'daily_message_limit', message: text, retryable: false, detail: text }] });
    renderAt('/plan/cape-town');

    fireEvent.click(await screen.findByRole('button', { name: 'R500 day of beaches and coffee' }));

    expect(await screen.findByText(text)).toBeTruthy();
    expect(screen.queryByRole('button', { name: /try again/i })).toBeNull();
  });

  it('limits a message to 500 characters', async () => {
    fakeApi(BASE);
    renderAt('/plan/cape-town');
    expect((await screen.findByLabelText('Message')).getAttribute('maxlength')).toBe('500');
  });
});
