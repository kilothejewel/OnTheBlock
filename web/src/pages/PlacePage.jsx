import { useEffect, useState } from 'react';
import { Link, useNavigate, useParams } from 'react-router';
import { ArrowLeft, Clock, Globe, Heart, Info, LoaderCircle, MapPin, MapPinOff, Navigation, Phone, Sparkles, Star } from 'lucide-react';
import PlaceArt from '../components/PlaceArt';
import GoogleAttribution from '../components/GoogleAttribution';
import ReportProblem from '../components/ReportProblem';
import { EmptyState, RetryPanel } from '../components/Feedback';
import { basisLabel, range } from '../chat/money';
import { prettyType } from '../lib/places';
import { FEED_CATEGORIES } from '../lib/feed';
import { useLibrary, useSession } from '../state/contexts';
import { useRequireSignIn } from '../state/useRequireSignIn';
import { isSameFavourite } from '../state/favourites';

// Why the live check didn't run, in words (#186).
const NOT_CHECKED = {
  no_key: "Live hours and ratings appear when Google Places is connected.",
  not_matched: "We haven't matched this place on Google yet, so we can't check its hours.",
  quota: "We've used today's live checks. Try again tomorrow, or open it in Google Maps.",
  cap: "We've used today's live checks. Try again tomorrow, or open it in Google Maps.",
  error: "Google didn't answer just now. Try again in a moment.",
  wrong_match: "Google's listing didn't match this place, so we've left it out.",
  closed: 'Google lists this place as closed.',
};

function LiveCheck({ placeKey }) {
  const { actorApi } = useSession();
  const [state, setState] = useState({ status: 'idle' });

  const check = async () => {
    setState({ status: 'loading' });
    try {
      setState({ status: 'done', live: await actorApi(`/places/${encodeURIComponent(placeKey)}/live`) });
    } catch (err) {
      setState({ status: 'failed', message: err.message || "Couldn't check right now. Please try again." });
    }
  };

  if (state.status === 'idle' || state.status === 'loading') {
    return (
      <button type="button" className="btn btn--outline place-page__live-btn" onClick={check} disabled={state.status === 'loading'}>
        {state.status === 'loading' ? <LoaderCircle size={18} className="spinner" aria-hidden="true" /> : <Clock size={18} aria-hidden="true" />}
        {state.status === 'loading' ? 'Checking…' : "Check today's hours and rating"}
      </button>
    );
  }
  if (state.status === 'failed') return <RetryPanel message={state.message} onRetry={check} />;

  const { live } = state;
  if (!live.confirmed) {
    return (
      <p className="demo-note" role="status">
        <Info size={16} aria-hidden="true" style={{ flexShrink: 0, marginTop: 2 }} />
        {NOT_CHECKED[live.reason] || NOT_CHECKED.error}
      </p>
    );
  }
  return (
    <section className="card place-page__live" aria-label="Today, from Google Maps" role="status">
      <div className="place-page__live-row">
        {live.open_now != null && (
          <span className={live.open_now ? 'badge badge--open' : 'badge badge--closed'}>{live.open_now ? 'Open now' : 'Closed now'}</span>
        )}
        {live.rating != null && (
          <span className="place-card__rating">
            <Star size={15} fill="currentColor" aria-hidden="true" /> {live.rating}
            <span className="sr-only"> out of 5</span>
            {live.user_rating_count != null && (
              <span className="muted" style={{ fontWeight: 400 }}>({live.user_rating_count.toLocaleString()}<span className="sr-only"> reviews</span>)</span>
            )}
          </span>
        )}
      </div>
      {live.hours.length > 0 && (
        <ul className="place-page__hours" aria-label="Opening hours">
          {live.hours.map((line) => <li key={line}>{line}</li>)}
        </ul>
      )}
      <div className="place-page__live-row">
        {live.phone && <a href={`tel:${live.phone.replace(/\s/g, '')}`}><Phone size={15} aria-hidden="true" /> {live.phone}</a>}
        {live.website && <a href={live.website} target="_blank" rel="noreferrer"><Globe size={15} aria-hidden="true" /> Website</a>}
      </div>
      <GoogleAttribution />
    </section>
  );
}

// /places/:key (#186): a place's own page. Our catalogue's fields and price
// estimate load at once; hours and rating only when asked for.
export default function PlacePage() {
  const { key } = useParams();
  const navigate = useNavigate();
  const { api } = useSession();
  const { savedHotspots, toggleSaveHotspot } = useLibrary();
  const requireSignIn = useRequireSignIn();
  const [state, setState] = useState({ key: null });

  useEffect(() => {
    let cancelled = false;
    api(`/places/${encodeURIComponent(key)}`)
      .then((place) => { if (!cancelled) setState({ key, place }); })
      .catch((err) => { if (!cancelled) setState({ key, error: err }); });
    return () => { cancelled = true; };
  }, [api, key, state.retry]);

  const back = (
    <button type="button" className="btn btn--ghost place-page__back" onClick={() => (window.history.length > 1 ? navigate(-1) : navigate('/discover'))}>
      <ArrowLeft size={18} aria-hidden="true" /> Back
    </button>
  );

  if (state.key !== key) return <p className="muted" role="status">Loading the place…</p>;
  if (state.error?.status === 404) {
    return (
      <EmptyState icon={MapPinOff} title="Place not found" action={<Link className="btn btn--primary" to="/discover">Back to Discover</Link>}>
        This place isn't on On the Block, or it's been taken down.
      </EmptyState>
    );
  }
  if (state.error) {
    return <RetryPanel message={state.error.message || "Couldn't load this place."} onRetry={() => setState({ key: null, retry: Date.now() })} />;
  }

  const { place } = state;
  const price = range(place.price_min, place.price_max, place.currency);
  const category = FEED_CATEGORIES.find((c) => c.key === place.category);
  const saved = savedHotspots.some((h) => isSameFavourite(h, place));
  const onSave = requireSignIn(toggleSaveHotspot, 'Create a free account to keep places in Favorites.');

  return (
    <article className="place-page">
      {back}
      <div className="place-page__cover">
        {place.cover_url
          ? <img src={place.cover_url} alt="" decoding="async" />
          : <PlaceArt category={place.category} text={`${place.name} ${place.types.join(' ')}`} />}
        {place.demo && <span className="badge badge--demo place-page__demo">Demo</span>}
      </div>

      <header className="place-page__head">
        <h1 className="page-title place-page__name">{place.name}</h1>
        <p className="place-card__meta"><MapPin size={15} aria-hidden="true" style={{ flexShrink: 0 }} /> {place.address}</p>
        <div className="place-page__tags">
          {category && <span className="tag tag--strong">{category.label}</span>}
          {place.types.slice(0, 3).map((t) => <span key={t} className="tag">{prettyType(t)}</span>)}
        </div>
      </header>

      <section className="place-page__price" aria-label="Price">
        {price ? (
          <>
            <strong>{price === 'Free' ? 'Free' : `${price} per person`}</strong>
            <span className="muted">From {basisLabel(place.price_basis)}.</span>
          </>
        ) : (
          <span className="muted">We don't have a price for this place yet.</span>
        )}
      </section>

      {place.why_go && (
        <section className="place-page__why" aria-label="Why go">
          <p>{place.why_go}</p>
          {place.why_go_credit && <p className="muted">— {place.why_go_credit}</p>}
        </section>
      )}

      <div className="place-page__actions">
        <button type="button" className={saved ? 'btn btn--accent-outline' : 'btn btn--primary'} aria-pressed={saved}
          aria-label={saved ? `In Favorites. Remove ${place.name} from Favorites` : `Add ${place.name} to Favorites`} onClick={() => onSave(place)}>
          <Heart size={16} aria-hidden="true" fill={saved ? 'currentColor' : 'none'} /> {saved ? 'Favorite' : 'Add to Favorites'}
        </button>
        <Link className="btn btn--outline" to={`/plan?add=${encodeURIComponent(place.name)}`}>
          <Sparkles size={16} aria-hidden="true" /> Add to a plan
        </Link>
        <a className="btn btn--outline" href={place.maps_url} target="_blank" rel="noreferrer">
          <Navigation size={16} aria-hidden="true" /> Directions
        </a>
        {place.website && (
          <a className="btn btn--ghost" href={place.website} target="_blank" rel="noreferrer">
            <Globe size={16} aria-hidden="true" /> Website
          </a>
        )}
      </div>

      <LiveCheck key={place.key} placeKey={place.key} />

      {/* Demo places aren't stored, so there's nothing to report. */}
      {!place.demo && place.place_id != null && (
        <ReportProblem key={place.key} targetType="place" targetId={place.place_id} name={place.name} />
      )}
    </article>
  );
}
