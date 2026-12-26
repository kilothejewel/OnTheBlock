import { useEffect, useState } from 'react';
import type { Feedback } from './types';

type Api = (path: string, init?: { method?: string; body?: unknown }) => Promise<unknown>;

// Your feedback on one Plan version (#109), keyed by Stop number (0 = the whole Plan).
export function useFeedback(api: Api, planVersionId: string | undefined) {
  const [byStop, setByStop] = useState<Record<number, Feedback>>({});
  const [loadedFor, setLoadedFor] = useState<string | undefined>();

  useEffect(() => {
    if (!planVersionId) return undefined;
    let live = true;
    api(`/feedback?plan_version_id=${encodeURIComponent(planVersionId)}`)
      .then((rows) => {
        if (!live) return;
        setByStop(Object.fromEntries((rows as Feedback[]).map((f) => [f.stop ?? 0, f])));
        setLoadedFor(planVersionId);
      })
      .catch(() => { if (live) { setByStop({}); setLoadedFor(planVersionId); } });
    return () => { live = false; };
  }, [api, planVersionId]);

  const current = loadedFor === planVersionId ? byStop : {};

  async function give(stop: number, rating: 'up' | 'down', reasons: string[] = [], note = ''): Promise<Feedback> {
    const saved = (await api('/feedback', {
      method: 'POST',
      body: { plan_version_id: planVersionId, stop: stop || null, rating, reasons, note: note.trim() || null },
    })) as Feedback;
    setByStop((m) => ({ ...m, [stop]: saved }));
    return saved;
  }

  async function withdraw(stop: number): Promise<void> {
    const q = `plan_version_id=${encodeURIComponent(planVersionId ?? '')}${stop ? `&stop=${stop}` : ''}`;
    await api(`/feedback?${q}`, { method: 'DELETE' });
    setByStop((m) => {
      const next = { ...m };
      delete next[stop];
      return next;
    });
  }

  return { byStop: current, give, withdraw };
}
