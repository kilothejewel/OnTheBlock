import { useRef, useState } from 'react';
import { useSearchParams } from 'react-router';
import { Search, LoaderCircle, Info, X } from 'lucide-react';
import DiscoverFeed from './DiscoverFeed';
import { FEED_CATEGORIES } from '../lib/feed';
import PlaceCard from './PlaceCard';
import { RetryPanel } from './Feedback';
import { cityBySlug, useCities } from '../lib/cities';
import { isDemoPlaceId } from '../lib/places';
import { isSameFavourite } from '../state/favourites';

function SkeletonCard() {
  return (
    <div className="card place-card" aria-hidden="true">
      <div className="skeleton" style={{ height: 168, borderRadius: 0 }} />
      <div className="place-card__body">
        <div className="skeleton" style={{ height: 20, width: '70%' }} />
        <div className="skeleton" style={{ height: 14, width: '90%' }} />
        <div className="skeleton" style={{ height: 14, width: '40%' }} />
        <div className="skeleton" style={{ height: 44, marginTop: 12 }} />
      </div>
    </div>
  );
}

// Discover (#191): the city's places as a grid of tiles, narrowed by a category
// chip; search sits behind the magnifying glass.
export default function DiscoverView({ api, city, searchQuery, setSearchQuery, onSearch, onClearSearch, searchLoading, searchError, onRetry, places, savedHotspots, onToggleSave }) {
  const box = useRef(null);
  const cityName = cityBySlug(useCities(), city)?.name;
  const isDemo = places.length > 0 && places.every((p) => p.demo || isDemoPlaceId(p.google_place_id));
  // The chip is in the address (?category=coffee), so Back from a place returns to it.
  const [params, setParams] = useSearchParams();
  const category = FEED_CATEGORIES.some((c) => c.key === params.get('category')) ? params.get('category') : null;
  const setCategory = (key) => setParams(key ? { category: key } : {}, { replace: true });
  const [searching, setSearching] = useState(Boolean(searchQuery) || places.length > 0);
  const showResults = searching && (searchLoading || searchError || places.length > 0);
  const closeSearch = () => { setSearching(false); onClearSearch(); };

  return (
    <>
      <section className="page-header">
        <span className="eyebrow">Discover</span>
        <h1 className="page-title">What's good <strong>on the block?</strong></h1>
        <p className="page-lede">Find cafés, bars, restaurants and things to do in {cityName}. Save the ones you like.</p>
      </section>

      <div className="feed-toolbar">
        <div className="chip-row feed-chips" role="group" aria-label="Categories">
          {[{ key: null, label: 'All' }, ...FEED_CATEGORIES].map((c) => (
            <button key={c.key ?? 'all'} type="button" className="chip" aria-pressed={!searching && category === c.key}
              onClick={() => { if (searching) closeSearch(); setCategory(c.key); }}>
              {c.label}
            </button>
          ))}
        </div>
        <button type="button" className="btn btn--ghost btn--icon feed-toolbar__search" aria-expanded={searching} aria-controls="discover-search-form"
          aria-label={searching ? 'Close search' : 'Search places'} onClick={() => (searching ? closeSearch() : setSearching(true))}>
          {searching ? <X size={20} aria-hidden="true" /> : <Search size={20} aria-hidden="true" />}
        </button>
      </div>

      {searching && <form id="discover-search-form" className="search-hero" onSubmit={onSearch} role="search">
        <label htmlFor="discover-search" className="sr-only">Search places</label>
        <div className="search-bar">
          <div className="input-group">
            <Search className="input-group__icon" size={20} aria-hidden="true" />
            <input
              id="discover-search"
              ref={box}
              autoFocus
              className="input"
              type="search"
              value={searchQuery}
              onChange={(e) => setSearchQuery(e.target.value)}
              placeholder="e.g. rooftop bars, brunch, live music"
            />
          </div>
          {/* With nothing typed it takes you to the box, rather than sitting there greyed out. */}
          <button type={searchQuery.trim() ? 'submit' : 'button'} className="btn btn--primary btn--lg" disabled={searchLoading}
            onClick={() => { if (!searchQuery.trim()) box.current?.focus(); }}>
            {searchLoading ? <LoaderCircle size={18} className="spinner" aria-hidden="true" /> : <Search size={18} aria-hidden="true" />}
            {searchLoading ? 'Searching…' : 'Find places'}
          </button>
        </div>
      </form>}

      {!showResults ? (
        <DiscoverFeed key={`${city}:${category ?? ''}`} api={api} city={city} cityName={cityName} category={category} />
      ) : searchLoading ? (
        <div className="grid" aria-busy="true">
          {[0, 1, 2].map((i) => <SkeletonCard key={i} />)}
        </div>
      ) : searchError ? (
        <RetryPanel message={searchError.message} onRetry={onRetry} busy={searchLoading} />
      ) : (
        <>
          <div className="results-head">
            <h2 className="section-title">Results</h2>
            <span className="muted">{places.length} {places.length === 1 ? 'place' : 'places'}</span>
          </div>
          {isDemo && (
            <p className="demo-note">
              <Info size={16} aria-hidden="true" style={{ flexShrink: 0, marginTop: 2 }} />
              Showing demo places for {cityName}. Live photos, ratings and prices appear when Google Places is connected.
            </p>
          )}
          <div className="grid">
            {places.map((place) => (
              <PlaceCard
                key={place.place_id ?? place.google_place_id}
                place={place}
                loadPhoto={false}
                isSaved={savedHotspots.some((h) => isSameFavourite(h, place))}
                onToggleSave={onToggleSave}
              />
            ))}
          </div>
        </>
      )}
    </>
  );
}
