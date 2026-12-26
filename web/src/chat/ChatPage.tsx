// The chat planner page (#103): chat on one side, the live Plan on the other.
// On a phone the chat comes first and the Plan is a bottom sheet that opens when it's ready.
import { type FormEvent, type ReactNode, useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { Navigate, useParams, useSearchParams } from 'react-router';
import {
  ArrowUpRight, Car, CarTaxiFront, ChevronDown, ChevronUp, ExternalLink, Footprints, Globe, MapPin, MessageCircleQuestion, Phone, RotateCcw,
  Send, Sparkles, TriangleAlert,
} from 'lucide-react';
import GoogleAttribution from '../components/GoogleAttribution';
import PlaceArt from '../components/PlaceArt';
import { cityBySlug, useCities } from '../lib/cities';
import { useAccountPrompt, useLibrary, useLook, usePlanning, useSession } from '../state/contexts';
import { basisLabel, breakdown, closeToBudget, money, overBudget, range, total, totalLine } from './money';
import PlanningScene from './PlanningScene';
import Feedback from './Feedback';
import { useFeedback } from './feedbackApi';
import { planningStep } from './planningSteps';
import type { Chip, Feedback as SavedFeedback, Leg, Stop } from './types';
import { type Action, type Line, type Source, chipMessage, useChat } from './useChat';

export const ASK_HINT = 'Ask me anything about these places';

function sourceLabel(source: Source): string {
  if (source.label.startsWith('Google')) return source.at ? `Google, checked ${source.at}` : 'Google';
  return source.label;
}

const ACTION_ICONS = { website: Globe, call: Phone, maps: MapPin, ask_else: MessageCircleQuestion, retry: RotateCcw, plan: Sparkles };

function ActionButton({ action, onAsk, onRetry, disabled }: { action: Action; onAsk: () => void; onRetry: () => void; disabled: boolean }) {
  const Icon = ACTION_ICONS[action.kind] ?? Globe;
  const content = <><Icon size={14} aria-hidden="true" /> {action.label}</>;
  if (action.url) {
    const external = !action.url.startsWith('tel:');
    return (
      <a className="btn btn--outline btn--sm" href={action.url} {...(external ? { target: '_blank', rel: 'noreferrer' } : {})}
        aria-label={external ? `${action.label} (opens in a new tab)` : action.label}>{content}</a>
    );
  }
  return (
    <button type="button" className="btn btn--outline btn--sm" disabled={disabled && action.kind === 'retry'}
      onClick={action.kind === 'retry' ? onRetry : onAsk}>{content}</button>
  );
}

function Bubble({ line, onAsk, onRetry, busy }: { line: Line; onAsk: () => void; onRetry: () => void; busy: boolean }) {
  const classes = ['bubble', `bubble--${line.role}`, line.kind ? `bubble--${line.kind}` : '', line.level === 5 ? 'bubble--urgent' : ''];
  return (
    <div className={classes.filter(Boolean).join(' ')}>
      {line.level === 5 && <TriangleAlert size={16} aria-hidden="true" className="bubble__icon" />}
      <p className="bubble__text">{line.text}</p>
      {line.sources && line.sources.length > 0 && (
        <ul className="source-chips" aria-label="Sources">
          {line.sources.map((s) => (
            <li key={`${s.label}-${s.url ?? ''}`} className="source-chip">
              {s.url ? <a href={s.url} target="_blank" rel="noreferrer">{sourceLabel(s)}</a> : sourceLabel(s)}
            </li>
          ))}
        </ul>
      )}
      {line.actions && line.actions.length > 0 && (
        <div className="bubble__actions" role="group" aria-label="What you can do">
          {line.actions.map((a) => <ActionButton key={`${a.kind}-${a.label}`} action={a} onAsk={onAsk} onRetry={onRetry} disabled={busy} />)}
        </div>
      )}
    </div>
  );
}

export const MAX_INPUT = 500;

const STARTERS: Record<string, string[]> = {
  'cape-town': ['R500 day of beaches and coffee', 'Nature by day, clubbing at night, about R1,000', 'Wine and a long lunch for two'],
  johannesburg: ['Night out in Maboneng under R800', 'Markets and art on Saturday', 'Live music and a good dinner'],
  durban: ['Beach morning and a bunny chow lunch', 'R600 day out with the kids', 'Sunset drinks and dinner'],
  pretoria: ['Museums and coffee under R400', 'A relaxed Sunday with nature', 'Dinner and live music'],
  stellenbosch: ['A wine day for two, about R1,500', 'Coffee, a hike and lunch', 'Markets and a long lunch'],
};
const DEFAULT_STARTERS = ['A R500 day out', 'Coffee and art', 'Dinner and drinks tonight'];

const MODE_WORDS: Record<string, string> = { day: 'Day', night: 'Night', full_day: 'Full day' };

type Brief = Record<string, unknown>;

function perPerson(brief: Brief): number | null {
  const amount = typeof brief.budget_amount === 'number' ? brief.budget_amount : null;
  if (amount == null) return null;
  const party = typeof brief.party_size === 'number' && brief.party_size > 0 ? brief.party_size : 1;
  return brief.budget_basis === 'total' ? Math.floor(amount / party) : amount;
}

function BriefCard({ brief, currency }: { brief: Brief; currency: string }) {
  const interests = Array.isArray(brief.interests)
    ? (brief.interests as Array<{ interest: string }>).map((i) => i.interest.replace('_', ' '))
    : [];
  const parts: string[] = [];
  const budget = perPerson(brief);
  if (budget != null) parts.push(`${money(budget, currency)} pp`);
  if (typeof brief.date === 'string') {
    parts.push(new Date(`${brief.date}T12:00:00`).toLocaleDateString('en-ZA', { weekday: 'short', day: 'numeric', month: 'short' }));
  }
  if (typeof brief.mode === 'string') parts.push(MODE_WORDS[brief.mode] ?? brief.mode);
  if (!parts.length && !interests.length) return null;
  return (
    <div className="brief-card" aria-label="Your plan so far">
      {parts.map((p) => <span key={p} className="brief-card__part">{p}</span>)}
      {interests.map((i) => <span key={i} className="brief-card__part brief-card__part--interest">{i}</span>)}
    </div>
  );
}

function ChipRow({ chips, disabled, onSend }: { chips: Chip[]; disabled: boolean; onSend: (chip: Chip) => void }) {
  const [picked, setPicked] = useState<string[]>([]);
  const [asking, setAsking] = useState<string | null>(null); // a chip with no value: "Custom", "Pick a date"
  const [value, setValue] = useState('');
  const fieldOf = (c: Chip) => (c.payload as { field?: string }).field;
  const interests = chips.length > 0 && chips.every((c) => fieldOf(c) === 'interests');

  if (asking) {
    const isDate = asking === 'date';
    const submit = (e: FormEvent) => {
      e.preventDefault();
      if (!value) return;
      onSend({ label: value, payload: { field: asking, value: isDate ? value : Number(value) } });
      setAsking(null);
      setValue('');
    };
    return (
      <form className="chip-row chip-row--ask" onSubmit={submit}>
        <input
          className="input" aria-label={isDate ? 'Date' : 'Budget per person'} autoFocus
          type={isDate ? 'date' : 'number'} min={isDate ? undefined : 0} value={value} onChange={(e) => setValue(e.target.value)}
        />
        <button className="btn btn--primary" type="submit" disabled={!value || disabled}>OK</button>
        <button className="btn btn--ghost" type="button" onClick={() => setAsking(null)}>Back</button>
      </form>
    );
  }

  if (interests) {
    const keys = chips.map((c) => ((c.payload as { value: string[] }).value ?? [])[0]);
    const toggle = (key: string) => setPicked((p) => (p.includes(key) ? p.filter((k) => k !== key) : [...p, key]));
    return (
      <div className="chip-row" role="group" aria-label="Interests">
        {chips.map((c, i) => (
          <button
            key={c.label} type="button" className="chip"
            aria-pressed={picked.includes(keys[i])} disabled={disabled} onClick={() => toggle(keys[i])}
          >{c.label}</button>
        ))}
        <button
          type="button" className="btn btn--primary chip-row__done" disabled={disabled || picked.length === 0}
          onClick={() => {
            onSend({ label: picked.map((k) => k.replace('_', ' ')).join(', '), payload: { field: 'interests', value: picked } });
            setPicked([]);
          }}
        >Done</button>
      </div>
    );
  }

  return (
    <div className="chip-row">
      {chips.map((c) => {
        const payload = c.payload as { field?: string; value?: unknown };
        const needsValue = payload.field && payload.value === null;
        return (
          <button
            key={c.label} type="button" className="chip" disabled={disabled}
            onClick={() => (needsValue ? setAsking(payload.field as string) : onSend(c))}
          >{c.label}</button>
        );
      })}
    </div>
  );
}

function LegRow({ leg, currency }: { leg: Leg; currency: string }) {
  const Icon = leg.mode === 'walk' ? Footprints : leg.mode === 'drive' ? Car : CarTaxiFront;
  const words = leg.mode === 'walk' ? 'Walk' : leg.mode === 'drive' ? 'Drive' : 'E-hailing';
  const cost = leg.mode === 'walk' ? null : range(leg.cost_min, leg.cost_max, currency);
  return (
    <li className="leg">
      <Icon size={14} aria-hidden="true" />
      <span>{words} · {leg.minutes} min{cost ? ` · ${cost}` : leg.mode === 'e_hailing' ? ' · price not confirmed' : ''}</span>
    </li>
  );
}

// "not confirmed" says nothing new on a Demo Plan: the panel already says it isn't checked live.
const HIDDEN_BADGES = { live: ['price not confirmed'], demo: ['price not confirmed', 'not confirmed'] };

function sentence(text: string): string {
  return text.charAt(0).toUpperCase() + text.slice(1);
}

function StopCard({ stop, currency, demo = false, feedback }: { stop: Stop; currency: string; demo?: boolean; feedback?: ReactNode }) {
  const [showBasis, setShowBasis] = useState(false);
  const cost = range(stop.cost_min, stop.cost_max, currency);
  return (
    <li className="stop">
      <span className="stop__art"><PlaceArt category={stop.slot_kind} text={`${stop.name} ${stop.title ?? ''}`} /></span>
      <div className="stop__body">
        <div className="stop__time">{stop.start_time}</div>
        <h3 className="stop__name">{stop.name}</h3>
        {stop.area && <div className="stop__area"><MapPin size={12} aria-hidden="true" /> {stop.area}</div>}
        <p className="stop__why">{stop.why}</p>
        {stop.tip && <p className="stop__tip">Tip: {stop.tip}</p>}
        <div className="stop__meta">
          <button type="button" className="stop__cost" onClick={() => setShowBasis((s) => !s)} aria-expanded={showBasis}>
            {cost ?? 'Price not confirmed'}
          </button>
          {stop.rating != null && <span className="stop__rating">★ {stop.rating.toFixed(1)}</span>}
          {stop.badges?.filter((b) => !HIDDEN_BADGES[demo ? 'demo' : 'live'].includes(b))
            .map((b) => <span key={b} className="tag tag--sentence">{sentence(b)}</span>)}
          {stop.maps_url && (
            <a className="stop__maps" href={stop.maps_url} target="_blank" rel="noreferrer">
              Open in Google Maps <ExternalLink size={12} aria-hidden="true" />
            </a>
          )}
        </div>
        {showBasis && <p className="stop__basis">Per person, based on {basisLabel(stop.cost_basis)}.</p>}
        {stop.sources?.map((s) => (
          <p key={s.url} className="stop__source">Source: <a href={s.url} target="_blank" rel="noreferrer">{s.title}</a> ({s.licence})</p>
        ))}
        {feedback}
      </div>
    </li>
  );
}

export default function ChatPage() {
  const { city: cityParam } = useParams();
  const planning = usePlanning();
  const cities = useCities();
  const citySlug = cityParam || planning.city;
  const city = cityBySlug(cities, citySlug);
  const { ensureGuest, signedIn, api } = useSession();
  const { addTrip } = useLibrary();
  const { requireAccount, noteEngagement } = useAccountPrompt();
  const { night, setPlanMode } = useLook();
  // "Add to a plan" from Favorites (#175) opens here with the place in the box, ready to send.
  const [searchParams] = useSearchParams();
  const [text, setText] = useState(() => {
    const add = searchParams.get('add')?.trim().slice(0, 80);
    return add ? `Include ${add} in my plan` : '';
  });
  const [sheetOpen, setSheetOpen] = useState(false);
  const bottom = useRef<HTMLDivElement>(null);
  const input = useRef<HTMLInputElement>(null);

  const getToken = useCallback(() => ensureGuest() as Promise<string>, [ensureGuest]);
  const onAccountRequired = useCallback(() => {
    requireAccount(() => undefined, 'Create a free account to keep this plan in History.')();
  }, [requireAccount]);
  const chat = useChat({ city: citySlug, getToken, onAccountRequired });
  const planVersionId = chat.plan?.plan_version_id;
  const feedback = useFeedback(api, planVersionId);

  const currency = chat.plan?.currency || city?.currency || 'ZAR';
  const budget = perPerson(chat.brief);
  const sum = useMemo(() => total(chat.stops), [chat.stops]);
  const ready = Boolean(chat.plan) || chat.stops.length > 0;

  // The look follows the Plan: a Night out turns the app dark. While a chat is
  // being restored its Mode isn't known yet, so the last one stays.
  const mode = typeof chat.brief.mode === 'string' ? chat.brief.mode : null;
  const { restoring } = chat;
  useEffect(() => {
    if (!restoring) setPlanMode(mode);
  }, [mode, restoring, setPlanMode]);

  const { city: planningCity, changeCity } = planning;
  useEffect(() => {
    if (city && city.slug !== planningCity) changeCity(city.slug);
  }, [city, planningCity, changeCity]);
  useEffect(() => {
    if (chat.plan && !chat.plan.restored) setSheetOpen(true);
  }, [chat.plan]);
  // A guest's Plans for today are used up: offer an account, then ask again
  // without another tap (#126). Each refusal opens the sheet once.
  const askedFor = useRef<unknown>(null);
  const { error: chatError, retry } = chat;
  useEffect(() => {
    if (chatError?.code !== 'account_required' || askedFor.current === chatError) return;
    askedFor.current = chatError;
    requireAccount(retry, 'Create a free account for more Plans today.')();
  }, [chatError, retry, requireAccount]);
  useEffect(() => {
    bottom.current?.scrollIntoView?.({ block: 'end' });
  }, [chat.lines, chat.status]);

  if (cityParam && cities.length > 0 && !city) return <Navigate to="/plan" replace />;

  const sendText = (e?: FormEvent) => {
    e?.preventDefault();
    const content = text.trim().slice(0, MAX_INPUT);
    if (!content || chat.busy) return;
    setText('');
    noteEngagement();
    void chat.send({ content }, content);
  };
  const sendChip = (chip: Chip) => {
    noteEngagement();
    void chat.send(chipMessage(chip), chip.label);
  };
  // Runs for an account only (a guest signs up first). The server saved the Plan on "looks good";
  // asking again by its id is idempotent and gives History its copy (#101).
  const confirm = async () => {
    const planVersionId = chat.plan?.plan_version_id;
    await chat.send({ action: { action: 'looks_good' } }, 'Looks good');
    if (!planVersionId) return;
    try {
      addTrip(await api('/itineraries/', { method: 'POST', body: { plan_version_id: planVersionId } }));
    } catch {
      // The chat already said whether it saved; History reloads its list on the next visit.
    }
  };

  const empty = chat.lines.length === 0;
  const planningNow = chat.busy && chat.stops.length === 0 && planningStep(chat.status) >= 0;
  const confirmed = chat.lines.some((l) => l.role === 'user' && l.text.toLowerCase() === 'looks good') && chat.chips.length === 0;

  return (
    <div className="chat-page">
      <section className="chat-panel" aria-label="Chat">
        <header className="chat-panel__head">
          <h1 className={empty ? 'sr-only' : 'chat-panel__title'}>Plan in {city?.name ?? 'your city'}</h1>
          {chat.lines.length > 0 && (
            <button type="button" className="btn btn--ghost btn--sm" onClick={chat.startOver}>
              <RotateCcw size={14} aria-hidden="true" /> New plan
            </button>
          )}
        </header>
        {city?.status === 'beta' && <p className="chat-note">Beta: places here are less checked so far.</p>}
        <BriefCard brief={chat.brief} currency={currency} />

        <div className="chat-log" aria-live="polite">
          {empty && !chat.restoring && (
            <div className="chat-welcome">
              <h2 className="display-title">
                {night ? <>The city's open.<br />Where to?</> : <>Let's <strong>plan</strong> your<br />perfect day out</>}
              </h2>
              <p className="chat-welcome__lede">Tell me what kind of day or night you want, and your budget. Or try one of these:</p>
              <div className="starters">
                {(STARTERS[citySlug] ?? DEFAULT_STARTERS).map((s) => (
                  <button key={s} type="button" className="starter" disabled={chat.busy}
                    onClick={() => { noteEngagement(); void chat.send({ content: s }, s); }}>
                    <span className="starter__art"><PlaceArt text={s} /></span>
                    <span className="starter__text">{s}</span>
                    <ArrowUpRight className="starter__go" size={20} aria-hidden="true" />
                  </button>
                ))}
              </div>
            </div>
          )}
          {chat.lines.map((line) => (
            <Bubble key={line.id} line={line} busy={chat.busy} onRetry={chat.retry} onAsk={() => input.current?.focus()} />
          ))}
          {confirmed && !chat.busy && <p className="chat-hint">{ASK_HINT}: hours, prices, the area, how to get in touch.</p>}
          {planningNow && <PlanningScene status={chat.status ?? ''} />}
          {chat.status && !planningNow && <div className="chat-status" role="status"><span className="dots" aria-hidden="true" /> {chat.status}</div>}
          {chat.error?.retryable && (
            <button type="button" className="btn btn--outline" onClick={chat.retry} disabled={chat.busy}>
              <RotateCcw size={14} aria-hidden="true" /> Try again
            </button>
          )}
          {chat.chips.length > 0 && <ChipRow key={chat.chips.map((c) => c.label).join('|')} chips={chat.chips} disabled={chat.busy} onSend={sendChip} />}
          <div ref={bottom} />
        </div>

        <form className="chat-input" onSubmit={sendText}>
          <label className="sr-only" htmlFor="chat-input">Message</label>
          <input
            id="chat-input" ref={input} className="input" value={text} maxLength={MAX_INPUT} disabled={chat.busy}
            placeholder={chat.busy ? 'Working on it…' : confirmed ? `${ASK_HINT}…` : 'Type a message'}
            onChange={(e) => setText(e.target.value)}
          />
          {text.length > MAX_INPUT - 50 && <span className="chat-input__count">{MAX_INPUT - text.length}</span>}
          {/* Never greyed out: with nothing typed it takes you to the box instead. */}
          <button className="send-btn" type={text.trim() ? 'submit' : 'button'} aria-label="Send" aria-disabled={chat.busy || !text.trim()}
            onClick={() => { if (!text.trim()) input.current?.focus(); }}>
            {chat.busy ? <span className="send-btn__dots" aria-hidden="true"><i /><i /><i /></span> : <Send size={21} aria-hidden="true" />}
          </button>
        </form>
      </section>

      <section className={`plan-panel ${ready ? 'plan-panel--ready' : ''} ${sheetOpen ? 'plan-panel--open' : ''}`} aria-label="Your plan">
        <button type="button" className="plan-panel__handle" onClick={() => setSheetOpen((o) => !o)} aria-expanded={sheetOpen}>
          <span>{sheetOpen ? 'Hide plan' : `Your plan · ${chat.stops.length} ${chat.stops.length === 1 ? 'stop' : 'stops'} · ${totalLine(sum, currency)}`}</span>
          {sheetOpen ? <ChevronDown size={16} aria-hidden="true" /> : <ChevronUp size={16} aria-hidden="true" />}
        </button>
        {!ready ? (
          <div className="plan-panel__empty">Your plan shows up here as soon as it's ready.</div>
        ) : (
          <div className="plan-panel__body">
            <h2 className="plan-panel__title">{chat.plan?.title || 'Your plan'}</h2>
            {chat.change && (
              <div className="plan-change" role="status">
                <span>{chat.change.summary}</span>
                <button type="button" className="btn btn--ghost btn--sm" onClick={() => void chat.undo()} disabled={chat.busy}>
                  <RotateCcw size={14} aria-hidden="true" /> Undo
                </button>
              </div>
            )}
            <p className={`plan-panel__total ${overBudget(sum, budget) ? 'plan-panel__total--over' : ''}`}>
              {totalLine(sum, currency, budget)}{sum.max > 0 ? ' per person' : ''}
            </p>
            {sum.max > 0 && <BudgetBar stops={chat.stops} budget={budget} currency={currency} />}
            {closeToBudget(sum, budget, currency) && <p className="plan-panel__note">{closeToBudget(sum, budget, currency)}</p>}
            {chat.demo && <p className="chat-note">Demo: sample places, not checked live.</p>}
            <ol className="timeline">
              {chat.stops.map((stop) => (
                <StopAndLeg key={`${stop.index}-${stop.name}`} stop={stop} currency={currency} demo={chat.demo}
                  feedback={planVersionId && (
                    <Feedback key={`${planVersionId}-${stop.index}`} label={stop.name} saved={feedback.byStop[stop.index] as SavedFeedback | undefined}
                      onGive={(rating, reasons, note) => feedback.give(stop.index, rating, reasons, note)}
                      onWithdraw={() => feedback.withdraw(stop.index)} />
                  )} />
              ))}
            </ol>
            {chat.plan?.notes?.map((n) => <p key={n} className="plan-panel__note">{n}</p>)}
            {planVersionId && !chat.busy && (
              <Feedback key={planVersionId} whole label="this plan" saved={feedback.byStop[0]}
                onGive={(rating, reasons, note) => feedback.give(0, rating, reasons, note)} onWithdraw={() => feedback.withdraw(0)} />
            )}
            {chat.stops.length > 0 && !chat.demo && <GoogleAttribution className="plan-panel__attribution" />}
            {chat.plan && !confirmed && (
              <button type="button" className="btn btn--primary plan-panel__save" disabled={chat.busy}
                onClick={signedIn ? () => void confirm() : requireAccount(() => void confirm(), 'Create a free account to save this plan to History.')}>
                Save to History
              </button>
            )}
          </div>
        )}
      </section>
    </div>
  );
}

function BudgetBar({ stops, budget, currency }: { stops: Stop[]; budget: number | null; currency: string }) {
  const parts = breakdown(stops, budget);
  const legs = stops.flatMap((s) => (s.travel_to_next ? [s.travel_to_next] : []));
  const unpricedLegs = legs.some((l) => l.cost_min == null || l.cost_max == null);
  const unpriced = unpricedLegs || stops.some((s) => s.cost_min == null || s.cost_max == null);
  const whole = Math.max(parts.stops + parts.transport + parts.left, 1);
  const width = (n: number) => `${(n / whole) * 100}%`;
  const words: Array<[string, string]> = [
    ['stops', `Places ${money(parts.stops, currency)}`],
    ['transport', parts.transport === 0 && unpricedLegs ? 'Transport not confirmed' : `Transport ${money(parts.transport, currency)}`],
    ...(parts.over > 0 ? [['over', `${money(parts.over, currency)} over`] as [string, string]]
      : budget ? [['left', `${unpriced ? 'Up to ' : ''}${money(parts.left, currency)} left`] as [string, string]] : []),
  ];
  return (
    <div className="budget">
      <div className="budget__bar" aria-hidden="true">
        <span className="budget__part budget__part--stops" style={{ width: width(parts.stops) }} />
        <span className="budget__part budget__part--transport" style={{ width: width(parts.transport) }} />
        {parts.left > 0 && <span className="budget__part budget__part--left" style={{ width: width(parts.left) }} />}
      </div>
      <p className="budget__legend">
        {words.map(([kind, text]) => (
          <span key={kind} className={`budget__key budget__key--${kind}`}>{text}</span>
        ))}
      </p>
    </div>
  );
}

function StopAndLeg({ stop, currency, demo, feedback }: { stop: Stop; currency: string; demo?: boolean; feedback?: ReactNode }) {
  return (
    <>
      <StopCard stop={stop} currency={currency} demo={demo} feedback={feedback} />
      {stop.travel_to_next && <LegRow leg={stop.travel_to_next} currency={currency} />}
    </>
  );
}
