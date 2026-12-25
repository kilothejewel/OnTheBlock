// The chat page's state (#103): one chat per city, kept across refreshes.
import { useCallback, useEffect, useRef, useState } from 'react';
import { ApiError } from '../lib/api';
import { createChat, getChat, revertPlan, sendMessage, wakeApi } from './chatApi';
import type { ChatDetail, ChatEvent, Chip, MessageIn, PlanDoneEvent, Stop, StoredPlan } from './types';

export interface Source {
  label: string;
  url?: string | null;
  at?: string; // when we heard it, for "Google, checked 14:02"
}

export interface Action {
  kind: 'website' | 'call' | 'maps' | 'ask_else' | 'retry' | 'plan';
  label: string;
  url?: string | null;
}

export interface Line {
  id: string;
  role: 'user' | 'assistant';
  text: string;
  kind?: 'answer' | 'fallback' | 'error';
  place?: string | null;
  sources?: Source[];
  actions?: Action[];
  level?: number;
}

/** Shown when nothing has come back for a few seconds: on the free host that's almost always a cold start. */
export const WAKING = 'Waking up the server. The first plan after a quiet spell can take up to a minute…';
const WAKING_AFTER_MS = 4000;

const clock = () => new Date().toLocaleTimeString('en-ZA', { hour: '2-digit', minute: '2-digit', hour12: false });

/** A stored message as a Line: answers and fallbacks keep their sources and buttons (#171). */
export function lineFromMessage(m: { id: number; role: 'user' | 'assistant'; content: string; kind?: string; meta?: Record<string, unknown> | null }): Line {
  const meta = (m.meta ?? {}) as { sources?: Source[]; actions?: Action[]; level?: number; place?: string };
  const kind = m.kind === 'answer' || m.kind === 'fallback' ? m.kind : undefined;
  return { id: `m${m.id}`, role: m.role, text: m.content, kind, place: meta.place, sources: meta.sources, actions: meta.actions, level: meta.level };
}

export interface ChatError {
  code: string;
  message: string;
  retryable: boolean;
}

export type Plan = Omit<PlanDoneEvent, 'type'> & { restored?: boolean };

interface Options {
  city: string;
  getToken: () => Promise<string>;
  onAccountRequired?: () => void;
}

const KEY = (city: string) => `otb_chat_${city}`;

function remembered(city: string): string {
  try {
    return localStorage.getItem(KEY(city)) || '';
  } catch {
    return '';
  }
}

function remember(city: string, id: string) {
  try {
    if (id) localStorage.setItem(KEY(city), id);
    else localStorage.removeItem(KEY(city));
  } catch {
    // storage unavailable: the chat lasts for this tab only
  }
}

/** Make this the chat the Plan tab opens for its city: "Continue this chat" from History (#174). */
export function continueChat(city: string, id: string) {
  remember(city, id);
}

let lineCounter = 0;
const nextId = () => `l${(lineCounter += 1)}`;

/** What a tapped chip or review button sends back. */
export function chipMessage(chip: Chip): MessageIn {
  const payload = chip.payload as Record<string, unknown>;
  if (typeof payload.action === 'string') return { action: payload as MessageIn['action'] };
  return { chip: payload as MessageIn['chip'] };
}

/** A stored Plan version as Stops to show after a refresh: our own fields only (#29 adds names and photos). */
export function storedStops(data: StoredPlan): Stop[] {
  return data.stops.map((s, i) => ({
    index: i + 1,
    slot_kind: s.slot_kind,
    start_time: s.start_time,
    end_time: s.end_time ?? s.start_time,
    name: s.title,
    title: s.title,
    why: s.description ?? '',
    cost_min: s.cost_min ?? null,
    cost_max: s.cost_max ?? null,
    cost_basis: s.cost_basis ?? 'unknown',
    badges: s.badges ?? [],
    maps_url: s.google_place_id
      ? `https://www.google.com/maps/search/?api=1&query=${encodeURIComponent(s.title)}&query_place_id=${s.google_place_id}`
      : null,
    travel_to_next: s.travel_to_next
      ? { ...s.travel_to_next, mode: s.travel_to_next.mode === 'car' ? 'drive' : s.travel_to_next.mode }
      : null,
  })) as Stop[];
}

export function useChat({ city, getToken, onAccountRequired }: Options) {
  const [chat, setChat] = useState<ChatDetail | null>(null);
  const [lines, setLines] = useState<Line[]>([]);
  const [status, setStatus] = useState<string | null>(null);
  const [brief, setBrief] = useState<Record<string, unknown>>({ city });
  const [chips, setChips] = useState<Chip[]>([]);
  const [stops, setStops] = useState<Stop[]>([]);
  const [plan, setPlan] = useState<Plan | null>(null);
  const [error, setError] = useState<ChatError | null>(null);
  const [busy, setBusy] = useState(false);
  const [demo, setDemo] = useState(false);
  const [restoring, setRestoring] = useState(() => Boolean(remembered(city)));
  const [change, setChange] = useState<{ summary: string; previousVersionId: string } | null>(null);
  const lastBody = useRef<MessageIn | null>(null);
  const freshPlan = useRef(false);
  const abort = useRef<AbortController | null>(null);
  const accountRequired = useRef(onAccountRequired);
  accountRequired.current = onAccountRequired;

  const load = useCallback((detail: ChatDetail) => {
    setChat(detail);
    setBrief(detail.brief ?? { city });
    setLines((detail.messages ?? []).map(lineFromMessage));
    const latest = [...(detail.plan_versions ?? [])].sort((a, b) => a.created_at.localeCompare(b.created_at)).pop();
    if (latest) {
      setStops(storedStops(latest.data));
      setPlan({
        plan_version_id: latest.id, title: latest.data.intro ?? '', total_min: latest.data.total_min ?? null,
        total_max: latest.data.total_max ?? null, currency: '', notes: latest.data.notes ?? [], restored: true,
      });
    } else {
      setStops([]);
      setPlan(null);
    }
  }, [city]);

  // Resume this city's chat after a refresh (#24), if there is one.
  useEffect(() => {
    let cancelled = false;
    setChat(null);
    setLines([]);
    setStops([]);
    setPlan(null);
    setChips([]);
    setError(null);
    setBrief({ city });
    const id = remembered(city);
    setRestoring(Boolean(id));
    if (!id) return undefined;
    (async () => {
      try {
        const detail = await getChat(await getToken(), id);
        if (!cancelled) load(detail);
      } catch {
        remember(city, ''); // gone or someone else's: start fresh on the next message
      }
      if (!cancelled) setRestoring(false);
    })();
    return () => {
      cancelled = true;
    };
  }, [city, getToken, load]);

  useEffect(() => {
    wakeApi();
  }, []);

  const heard = useRef(false);

  const onEvent = useCallback((event: ChatEvent) => {
    heard.current = true;
    setDemo(Boolean(event.demo));
    switch (event.type) {
      case 'status':
        setStatus(event.text);
        break;
      case 'brief':
        setBrief(event.brief);
        break;
      case 'message':
        setLines((ls) => [...ls, { id: nextId(), role: 'assistant', text: event.text }]);
        setChips(event.chips ?? []);
        if (event.account_required) accountRequired.current?.();
        break;
      case 'plan.stop':
        if (freshPlan.current) {
          freshPlan.current = false;
          setPlan(null);
          setStops([event.stop]);
        } else {
          setStops((ss) => [...ss, event.stop]);
        }
        break;
      case 'plan.change':
        setChange({ summary: event.summary, previousVersionId: event.previous_version_id });
        break;
      case 'plan.done': {
        const { type: _type, ...rest } = event;
        void _type;
        setPlan(rest);
        setStatus(null);
        break;
      }
      case 'answer': {
        const at = clock();
        setLines((ls) => [...ls, {
          id: nextId(), role: 'assistant', text: event.text, kind: 'answer', place: event.place,
          sources: (event.sources ?? []).map((s) => ({ ...s, at })),
          actions: (event.links ?? []).map((l) => ({ kind: l.url.startsWith('tel:') ? 'call' : l.label === 'Google Maps' ? 'maps' : 'website', label: l.label, url: l.url })),
        }]);
        break;
      }
      case 'fallback': {
        const at = clock();
        setLines((ls) => [...ls, {
          id: nextId(), role: 'assistant', text: event.text, kind: 'fallback', place: event.place, level: event.level,
          sources: (event.sources ?? []).map((s) => ({ ...s, at })), actions: (event.actions ?? []) as Action[],
        }]);
        break;
      }
      case 'error':
        setError({ code: event.code, message: event.message, retryable: event.retryable ?? false });
        setLines((ls) => [...ls, { id: nextId(), role: 'assistant', text: event.message, kind: 'error' }]);
        break;
      default:
        break;
    }
  }, []);

  const send = useCallback(async (body: MessageIn, shown: string) => {
    if (busy) return;
    lastBody.current = body;
    setBusy(true);
    setError(null);
    setChips([]);
    setStatus(null);
    setChange(null);
    freshPlan.current = true;
    setLines((ls) => [...ls, { id: nextId(), role: 'user', text: shown }]);
    heard.current = false;
    const waking = setTimeout(() => {
      if (!heard.current) setStatus(WAKING);
    }, WAKING_AFTER_MS);
    abort.current?.abort();
    const controller = new AbortController();
    abort.current = controller;
    try {
      const token = await getToken();
      let id = chat?.id || remembered(city);
      if (!id) {
        const created = await createChat(token, city);
        id = created.id;
        remember(city, id);
        setChat(created);
      }
      try {
        await sendMessage(token, id, body, onEvent, controller.signal);
      } catch (err) {
        if (err instanceof ApiError && err.status === 404) {
          // The chat is gone (or was a guest's before signing in elsewhere): start a new one.
          const created = await createChat(token, city);
          remember(city, created.id);
          setChat(created);
          await sendMessage(token, created.id, body, onEvent, controller.signal);
        } else {
          throw err;
        }
      }
    } catch (err) {
      if ((err as Error).name === 'AbortError') return;
      const e = err as ApiError;
      const message = e.message || "Couldn't send that. Please try again.";
      setError({ code: e.code || 'network', message, retryable: e.retryable || e.status === 0 || e.status >= 500 });
      setLines((ls) => [...ls, { id: nextId(), role: 'assistant', text: message, kind: 'error' }]);
      if (e.status === 0) {
        // The connection dropped: the server may have finished anyway, so reload what it kept.
        const id = remembered(city);
        if (id) getChat(await getToken(), id).then(load).catch(() => undefined);
      }
    } finally {
      clearTimeout(waking);
      if (abort.current === controller) abort.current = null;
      setStatus(null);
      setBusy(false);
    }
  }, [busy, chat, city, getToken, load, onEvent]);

  const retry = useCallback(() => {
    if (lastBody.current) {
      const body = lastBody.current;
      setLines((ls) => ls.filter((l) => l.kind !== 'error'));
      void send(body, 'Try again');
    }
  }, [send]);

  /** Undo the last change: the previous Plan version comes back, and the page reloads the chat. */
  const undo = useCallback(async () => {
    if (!change || busy || !chat) return;
    setBusy(true);
    try {
      const token = await getToken();
      await revertPlan(token, chat.id, change.previousVersionId);
      setChange(null);
      load(await getChat(token, chat.id));
    } catch (err) {
      const e = err as ApiError;
      setError({ code: e.code || 'undo', message: e.message || "Couldn't undo that. Please try again.", retryable: false });
    } finally {
      setBusy(false);
    }
  }, [busy, change, chat, getToken, load]);

  const startOver = useCallback(() => {
    abort.current?.abort();
    remember(city, '');
    setChat(null);
    setLines([]);
    setStops([]);
    setPlan(null);
    setChips([]);
    setError(null);
    setBrief({ city });
    setChange(null);
  }, [city]);

  useEffect(() => () => abort.current?.abort(), []);

  return { chat, lines, status, brief, chips, stops, plan, error, busy, demo, restoring, change, send, retry, undo, startOver };
}
