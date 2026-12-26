import { useState } from 'react';
import { LoaderCircle, ThumbsDown, ThumbsUp } from 'lucide-react';
import type { Feedback as Saved } from './types';

// Thumbs up or down on a Stop or the whole Plan (#109). A thumbs down asks
// why; "unsafe" reaches the team straight away.
const REASONS: Array<[string, string]> = [
  ['closed', 'Closed'], ['too_expensive', 'Too expensive'], ['unsafe', 'Felt unsafe'],
  ['not_my_vibe', 'Not my vibe'], ['too_far', 'Too far'], ['other', 'Other'],
];

type Props = {
  label: string; // what is being rated, for screen readers: "Truth Coffee" or "this plan"
  saved?: Saved;
  onGive: (rating: 'up' | 'down', reasons?: string[], note?: string) => Promise<unknown>;
  onWithdraw: () => Promise<unknown>;
  whole?: boolean;
};

export default function Feedback({ label, saved, onGive, onWithdraw, whole = false }: Props) {
  const [asking, setAsking] = useState(false);
  const [reasons, setReasons] = useState<string[]>(saved?.reasons ?? []);
  const [note, setNote] = useState(saved?.note ?? '');
  const [state, setState] = useState<{ busy: boolean; error?: string; thanks?: string }>({ busy: false });

  async function run(work: () => Promise<unknown>, thanks?: string) {
    setState({ busy: true });
    try {
      await work();
      setState({ busy: false, thanks });
    } catch (err) {
      setState({ busy: false, error: (err as Error).message || "Couldn't send that. Please try again." });
    }
  }

  const up = () => (saved?.rating === 'up' ? run(onWithdraw) : run(() => onGive('up'), 'Thanks!'));
  const down = () => {
    if (saved?.rating === 'down' && !asking) return run(onWithdraw);
    setAsking(true);
    setState({ busy: false });
    return undefined;
  };
  const send = () => run(async () => {
    await onGive('down', reasons, note);
    setAsking(false);
  }, reasons.includes('unsafe') ? 'Thanks. Our team has been told.' : "Thanks. We'll use this to improve.");
  const toggle = (key: string) => setReasons((r) => (r.includes(key) ? r.filter((x) => x !== key) : [...r, key]));

  return (
    <div className={`feedback${whole ? ' feedback--whole' : ''}`}>
      <div className="feedback__row">
        <span className="feedback__ask">{whole ? 'How is this plan?' : 'Good pick?'}</span>
        <button type="button" className="feedback__thumb" aria-pressed={saved?.rating === 'up'} disabled={state.busy}
          aria-label={`Good: ${label}`} onClick={() => void up()}>
          <ThumbsUp size={16} aria-hidden="true" fill={saved?.rating === 'up' ? 'currentColor' : 'none'} />
        </button>
        <button type="button" className="feedback__thumb" aria-pressed={saved?.rating === 'down' || asking} disabled={state.busy}
          aria-label={`Not good: ${label}`} onClick={() => void down()}>
          <ThumbsDown size={16} aria-hidden="true" fill={saved?.rating === 'down' ? 'currentColor' : 'none'} />
        </button>
        {state.busy && <LoaderCircle size={14} className="spinner" aria-hidden="true" />}
        {state.thanks && !asking && <span className="feedback__thanks" role="status">{state.thanks}</span>}
      </div>
      {asking && (
        <div className="feedback__why" role="group" aria-label={`What was wrong with ${label}?`}>
          <div className="chip-row">
            {REASONS.map(([key, text]) => (
              <button key={key} type="button" className="chip" aria-pressed={reasons.includes(key)} onClick={() => toggle(key)}>{text}</button>
            ))}
          </div>
          <label className="feedback__note">
            <span className="sr-only">Anything else? (optional)</span>
            <input className="input" maxLength={200} value={note} placeholder="Anything else? (optional)" onChange={(e) => setNote(e.target.value)} />
          </label>
          <div className="feedback__buttons">
            <button type="button" className="btn btn--primary btn--sm" disabled={state.busy} onClick={() => void send()}>Send feedback</button>
            <button type="button" className="btn btn--ghost btn--sm" disabled={state.busy} onClick={() => setAsking(false)}>Cancel</button>
          </div>
        </div>
      )}
      {state.error && <p className="form-error" role="alert">{state.error}</p>}
    </div>
  );
}
