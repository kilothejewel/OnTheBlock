import { useCallback, useEffect, useState } from 'react';
import { Link, useNavigate, useParams } from 'react-router';
import { ArrowLeft, ArrowRight, Clock, History, MapPin, MessageSquare, Sparkles } from 'lucide-react';
import PlacePhoto from '../components/PlacePhoto';
import { EmptyState, RetryPanel } from '../components/Feedback';
import { TripGrid } from '../components/CollectionViews';
import { cityBySlug, useCities } from '../lib/cities';
import { prettyType } from '../lib/places';
import { money, range } from '../chat/money';
import { continueChat, storedStops } from '../chat/useChat';
import { useAccountPrompt, useLibrary, useSession } from '../state/contexts';

// History (#174): past chats and their Plans, for guests and accounts, plus an
// account's saved Plans. Guests keep theirs while they keep coming back.

const MODES = { day: 'Day out', night: 'Night out', full_day: 'Full day' };

function when(date) {
  if (!date) return null;
  const d = new Date(`${date}T12:00:00`);
  return Number.isNaN(d.getTime()) ? null : d.toLocaleDateString('en-ZA', { weekday: 'short', day: 'numeric', month: 'short' });
}

function chatTitle(chat, cityName) {
  if (chat.title) return chat.title;
  const mode = MODES[chat.plan?.mode] || 'A plan';
  return `${mode} in ${cityName || 'the city'}`;
}

function budgetLine(plan, currency) {
  if (plan?.budget_amount == null) return null;
  return `${money(plan.budget_amount, currency)}${plan.budget_basis === 'total' ? ' total' : ' pp'}`;
}

function ChatCard({ chat, city }) {
  const plan = chat.plan;
  const currency = city?.currency || 'ZAR';
  const date = when(plan?.date);
  const budget = budgetLine(plan, currency);
  return (
    <article className="card trip-card hover-zoom">
      <PlacePhoto category={plan?.cover_kind || 'place'} hint={plan?.stop_titles?.[0]} placeId={plan?.cover_place_id || undefined}>
        {budget ? <span className="badge">{budget}</span> : <span />}
        {!plan && <span className="badge badge--demo">No plan yet</span>}
      </PlacePhoto>
      <div className="trip-card__body">
        <h3 className="trip-card__title">
          <Link className="trip-card__link" to={`/history/chat/${chat.id}`}>{chatTitle(chat, city?.name)}</Link>
        </h3>
        <span className="trip-card__meta">
          <span style={{ display: 'inline-flex', alignItems: 'center', gap: 4 }}>
            <MapPin size={14} aria-hidden="true" /> {city?.name || chat.city}
          </span>
          {date && <span>{date}</span>}
          {plan && <span>{plan.stops} {plan.stops === 1 ? 'stop' : 'stops'}</span>}
        </span>
        {plan?.interests?.length > 0 && (
          <span className="chip-row history-card__tags">
            {plan.interests.slice(0, 3).map((i) => <span key={i} className="tag">{prettyType(i)}</span>)}
          </span>
        )}
        {plan?.stop_titles?.length > 0 && <p className="muted history-card__stops">{plan.stop_titles.join(' → ')}</p>}
        <span className="trip-card__foot">
          <span className="muted">{range(plan?.total_min, plan?.total_max, currency) || ''}</span>
          <span className="trip-card__cta" aria-hidden="true">Open <ArrowRight size={16} /></span>
        </span>
      </div>
    </article>
  );
}

export function HistoryPage() {
  const { signedIn, guestToken, api } = useSession();
  const { savedItineraries } = useLibrary();
  const { openSignIn } = useAccountPrompt();
  const cities = useCities();
  const navigate = useNavigate();
  const canAsk = signedIn || Boolean(guestToken);
  const [chats, setChats] = useState({ items: [], next: null, expiresAt: null, loading: canAsk, error: null });

  // State changes only once the request answers; a button press marks it loading first (more()).
  const load = useCallback(async (cursor = null) => {
    try {
      const page = await api(`/chats?limit=20${cursor ? `&cursor=${encodeURIComponent(cursor)}` : ''}`);
      setChats((c) => ({
        items: cursor ? [...c.items, ...page.items] : page.items,
        next: page.next_cursor, expiresAt: page.expires_at, loading: false, error: null,
      }));
    } catch (err) {
      setChats((c) => ({ ...c, loading: false, error: err.message || "Couldn't load your history." }));
    }
  }, [api]);

  useEffect(() => {
    if (canAsk) load();
  }, [canAsk, signedIn, load]);
  const more = (cursor = null) => {
    setChats((c) => ({ ...c, loading: true, error: null }));
    load(cursor);
  };

  const nothing = !chats.loading && !chats.error && chats.items.length === 0 && savedItineraries.length === 0;
  return (
    <>
      <section className="page-header">
        <span className="eyebrow">History</span>
        <h1 className="page-title">Your <strong>plans</strong></h1>
        <p className="page-lede">Every chat and plan you've made, ready to pick up again.</p>
      </section>

      {!signedIn && chats.expiresAt && (
        <div className="demo-note history-banner" role="note">
          <Clock size={16} aria-hidden="true" style={{ flexShrink: 0, marginTop: 2 }} />
          <span>
            Guest history is kept for 30 days.{' '}
            <button type="button" className="link-button" onClick={() => openSignIn('register', 'Create a free account to keep your history.')}>
              Create an account to keep it.
            </button>
          </span>
        </div>
      )}

      {chats.error ? (
        <RetryPanel message={chats.error} onRetry={() => more()} busy={chats.loading} />
      ) : nothing ? (
        <EmptyState
          icon={History}
          title="No plans yet"
          action={(
            <button type="button" className="btn btn--primary btn--lg" onClick={() => navigate('/plan')}>
              <Sparkles size={18} aria-hidden="true" /> Plan a day
            </button>
          )}
        >
          Plan a day out in the chat and it will show up here.
        </EmptyState>
      ) : (
        <>
          {chats.items.length > 0 && (
            <section aria-labelledby="history-chats" className="favourites-group">
              <h2 id="history-chats" className="section-title">Chats</h2>
              <div className="grid">
                {chats.items.map((chat) => <ChatCard key={chat.id} chat={chat} city={cityBySlug(cities, chat.city)} />)}
              </div>
              {chats.next && (
                <div className="history-more">
                  <button type="button" className="btn btn--outline" onClick={() => more(chats.next)} disabled={chats.loading}>
                    {chats.loading ? 'Loading…' : 'Show older chats'}
                  </button>
                </div>
              )}
            </section>
          )}
          {chats.loading && chats.items.length === 0 && <p className="muted" aria-busy="true">Loading your history…</p>}
          {signedIn && savedItineraries.length > 0 && (
            <section aria-labelledby="history-saved" className="favourites-group">
              <h2 id="history-saved" className="section-title">Saved plans</h2>
              <TripGrid trips={savedItineraries} onOpen={(trip) => navigate(`/history/${trip.id}`)} />
            </section>
          )}
        </>
      )}
    </>
  );
}

// /history/chat/:chatId: a past chat's latest Plan, read-only, and Continue this chat.
export function ChatHistoryPage() {
  const { chatId } = useParams();
  const { signedIn, guestToken, api } = useSession();
  const cities = useCities();
  const navigate = useNavigate();
  const canAsk = signedIn || Boolean(guestToken);
  // { id, chat, error } once the chat with that id has answered.
  const [found, setFound] = useState(null);
  const [attempt, setAttempt] = useState(0);

  useEffect(() => {
    if (!canAsk) return undefined;
    let cancelled = false;
    api(`/chats/${encodeURIComponent(chatId)}`)
      .then((chat) => { if (!cancelled) setFound({ id: chatId, chat, error: null }); })
      .catch((err) => {
        if (!cancelled) setFound({ id: chatId, chat: null, error: err.status === 404 ? null : (err.message || "Couldn't load this chat.") });
      });
    return () => { cancelled = true; };
  }, [api, chatId, canAsk, attempt]);

  const answered = !canAsk || found?.id === chatId;
  if (!answered) return <p className="muted" aria-busy="true">Loading…</p>;
  const load = () => { setFound(null); setAttempt((n) => n + 1); };
  const current = canAsk ? found : { chat: null, error: null }; // no token: nothing of theirs to show
  if (current.error) return <RetryPanel message={current.error} onRetry={load} />;
  const chat = current.chat;
  if (!chat) {
    return (
      <EmptyState icon={MessageSquare} title="Chat not found" action={<Link className="btn btn--primary" to="/history">Back to History</Link>}>
        This chat doesn't exist, or it isn't yours.
      </EmptyState>
    );
  }

  const city = cityBySlug(cities, chat.city);
  const currency = city?.currency || 'ZAR';
  const latest = [...(chat.plan_versions || [])].sort((a, b) => a.created_at.localeCompare(b.created_at)).pop();
  const stops = latest ? storedStops(latest.data) : [];
  const firstTyped = (chat.messages || []).find((m) => m.role === 'user');
  const goOn = () => {
    continueChat(chat.city, chat.id);
    navigate(`/plan/${chat.city}`);
  };

  return (
    <>
      <Link className="btn btn--ghost btn--sm history-back" to="/history"><ArrowLeft size={16} aria-hidden="true" /> History</Link>
      <section className="page-header">
        <span className="eyebrow">{city?.name || chat.city}{when(chat.brief?.date) ? ` · ${when(chat.brief.date)}` : ''}</span>
        <h1 className="page-title">{latest?.data.intro || firstTyped?.content || 'Your chat'}</h1>
        {latest && (
          <p className="page-lede">{range(latest.data.total_min, latest.data.total_max, currency) || ''}{budgetLine(chat.brief, currency) ? ` · budget ${budgetLine(chat.brief, currency)}` : ''}</p>
        )}
      </section>
      <button type="button" className="btn btn--primary btn--lg" onClick={goOn}>
        <MessageSquare size={18} aria-hidden="true" /> Continue this chat
      </button>
      {stops.length > 0 ? (
        <ol className="history-stops">
          {stops.map((stop) => (
            <li key={stop.index} className="card history-stop">
              <span className="history-stop__time">{stop.start_time}</span>
              <div>
                <h2 className="history-stop__title">{stop.title}</h2>
                {stop.why && <p className="muted">{stop.why}</p>}
                <span className="muted">{range(stop.cost_min, stop.cost_max, currency) || 'Price not confirmed'}</span>
              </div>
            </li>
          ))}
        </ol>
      ) : (
        <p className="muted history-noplan">No plan in this chat yet. Continue it to finish planning.</p>
      )}
    </>
  );
}
