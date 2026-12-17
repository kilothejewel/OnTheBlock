// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen, within } from '@testing-library/react';
import { MemoryRouter } from 'react-router';
import App from '../App';
import { resetCities } from '../lib/cities';

// Answers with source chips and the fallback ladder's buttons in the chat (#171).

const GUEST = 'guest.payload.sig';
const CITIES = [{ slug: 'cape-town', name: 'Cape Town', province: 'Western Cape', country_code: 'ZA', currency: 'ZAR', status: 'launched' }];
const CHAT = { id: 'chat-1', city: 'cape-town', state: 'reviewing', brief: { city: 'cape-town' }, messages: [], plan_versions: [],
  created_at: '2026-12-03T08:00:00', updated_at: '2026-12-03T08:00:00' };

const sse = (events) => events.map((e) => `event: ${e.type}\ndata: ${JSON.stringify({ demo: false, ...e })}\n\n`).join('');

const LEVELS = {
  1: { type: 'answer', text: 'It closes at 7:00 PM every day.', place: 'Kirstenbosch', answerable: true,
    sources: [{ label: 'Google Maps (today)', url: null }, { label: 'Your plan', url: null }], links: [] },
  2: { type: 'fallback', level: 2, text: "Here's what I know: you're there from 20:00. I couldn't confirm the prices, so check with them directly.",
    place: 'Tjing Tjing', sources: [{ label: 'Your plan', url: null }],
    actions: [{ kind: 'maps', label: 'Open in Maps', url: 'https://www.google.com/maps/search/?api=1&query=Tjing' }, { kind: 'ask_else', label: 'Ask something else' }] },
  3: { type: 'fallback', level: 3, text: "I don't have that for Kloof Street House, so I won't guess. You can check here:", place: 'Kloof Street House',
    actions: [{ kind: 'website', label: 'Website', url: 'https://kloofstreethouse.co.za' }, { kind: 'call', label: 'Call 021 423 4413', url: 'tel:0214234413' },
      { kind: 'maps', label: 'Open in Maps', url: 'https://www.google.com/maps/search/?api=1&query=Kloof' }, { kind: 'ask_else', label: 'Ask something else' }] },
  4: { type: 'fallback', level: 4, text: "I'm best at planning days and nights out. Want me to find you somewhere to go?", actions: [{ kind: 'plan', label: 'Plan something' }] },
  5: { type: 'fallback', level: 5, text: "If you're in danger, call SAPS on 10111, or 112 from a mobile phone.",
    actions: [{ kind: 'call', label: 'Call SAPS 10111', url: 'tel:10111' }, { kind: 'call', label: 'Call 112 from a mobile', url: 'tel:112' }] },
  6: { type: 'fallback', level: 6, text: "I'm a bit slow right now. I don't have that for Kloof Street House, so I won't guess.",
    actions: [{ kind: 'ask_else', label: 'Ask something else' }, { kind: 'retry', label: 'Retry' }] },
};

let calls;
function fakeApi(stream) {
  calls = [];
  vi.stubGlobal('fetch', vi.fn(async (url, init = {}) => {
    const key = `${init.method || 'GET'} ${new URL(url).pathname.replace('/api/v1', '')}`;
    calls.push({ key, body: init.body ? JSON.parse(init.body) : undefined });
    const routes = {
      'GET /cities': [200, CITIES], 'GET /me/favourites': [200, []], 'GET /itineraries/': [200, []],
      'POST /auth/guest': [201, { access_token: GUEST, token_type: 'bearer', is_guest: true }],
      'POST /chats': [201, CHAT],
      'POST /chats/chat-1/messages': [200, stream, 'text/event-stream'],
    };
    const [status, payload, type = 'application/json'] = routes[key] || [404, { detail: 'Not found' }];
    return new Response(typeof payload === 'string' ? payload : JSON.stringify(payload), { status, headers: { 'Content-Type': type } });
  }));
}

async function askAndSee(level) {
  fakeApi(sse([LEVELS[level]]));
  render(<MemoryRouter initialEntries={['/plan/cape-town']}><App initialSession={{ token: '', username: '' }} /></MemoryRouter>);
  fireEvent.change(await screen.findByLabelText('Message'), { target: { value: 'a question' } });
  fireEvent.click(screen.getByRole('button', { name: 'Send' }));
  return screen.findByText(LEVELS[level].text);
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

describe('answers and the fallback ladder', () => {
  it('level 1: an answer shows its source chips, with the time Google was checked', async () => {
    const text = await askAndSee(1);
    const chips = within(text.closest('.bubble')).getByRole('list', { name: 'Sources' });
    expect(within(chips).getByText(/^Google, checked \d\d:\d\d$/)).toBeTruthy();
    expect(within(chips).getByText('Your plan')).toBeTruthy();
  });

  it('level 2: partial shows what it rests on and a Maps link that opens in a new tab', async () => {
    const bubble = (await askAndSee(2)).closest('.bubble');
    const maps = within(bubble).getByRole('link', { name: 'Open in Maps (opens in a new tab)' });
    expect(maps.getAttribute('target')).toBe('_blank');
    expect(within(bubble).getByRole('list', { name: 'Sources' })).toBeTruthy();
  });

  it("level 3: can't say offers Website, Call, Open in Maps and Ask something else, all reachable by keyboard", async () => {
    const bubble = (await askAndSee(3)).closest('.bubble');
    const group = within(bubble).getByRole('group', { name: 'What you can do' });
    expect(within(group).getByRole('link', { name: 'Website (opens in a new tab)' }).getAttribute('href')).toBe('https://kloofstreethouse.co.za');
    expect(within(group).getByRole('link', { name: 'Call 021 423 4413' }).getAttribute('href')).toBe('tel:0214234413');
    expect(within(group).getByRole('link', { name: 'Open in Maps (opens in a new tab)' })).toBeTruthy();
    const askElse = within(group).getByRole('button', { name: 'Ask something else' });
    askElse.focus();
    expect(document.activeElement).toBe(askElse);
    fireEvent.click(askElse);
    expect(document.activeElement).toBe(screen.getByLabelText('Message'));
  });

  it('level 4: off-topic offers to plan something', async () => {
    const bubble = (await askAndSee(4)).closest('.bubble');
    expect(within(bubble).getByRole('button', { name: 'Plan something' })).toBeTruthy();
  });

  it('level 5: an emergency stands out and calls SAPS or 112', async () => {
    const bubble = (await askAndSee(5)).closest('.bubble');
    expect(bubble.className).toContain('bubble--urgent');
    expect(within(bubble).getByRole('link', { name: 'Call SAPS 10111' }).getAttribute('href')).toBe('tel:10111');
    expect(within(bubble).getByRole('link', { name: 'Call 112 from a mobile' }).getAttribute('href')).toBe('tel:112');
  });

  it('level 6: system trouble has a Retry button that sends the question again', async () => {
    const bubble = (await askAndSee(6)).closest('.bubble');
    fireEvent.click(within(bubble).getByRole('button', { name: 'Retry' }));
    await vi.waitFor(() => expect(calls.filter((c) => c.key === 'POST /chats/chat-1/messages')).toHaveLength(2));
    expect(calls.filter((c) => c.key === 'POST /chats/chat-1/messages')[1].body).toEqual({ content: 'a question' });
  });
});
