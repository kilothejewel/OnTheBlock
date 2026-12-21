import { useRef } from 'react';
import { Search, LoaderCircle, Info } from 'lucide-react';
import PlaceArt from './PlaceArt';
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

// Quick starts on the empty Discover screen: tapping one searches for it.
const DISCOVER_CATEGORIES = ['Beaches', 'Coffee', 'Food', 'Nature', 'Nightlife'];

export default function DiscoverView({ city, searchQuery, setSearchQuery, onSearch, onPickCategory, searchLoading, searchError, onRetry, places, savedHotspots, onToggleSave }) {
  const box = useRef(null);
  const cityName = cityBySlug(useCities(), city)?.name;
  const isDemo = places.length > 0 && places.every((p) => p.demo || isDemoPlaceId(p.google_place_id));

  return (
    <>
      <section className="page-header">
        <span className="eyebrow">Discover</span>
        <h1 className="page-title">What's good <strong>on the block?</strong></h1>
        <p className="page-lede">Find cafés, bars, restaurants and things to do in {cityName}. Save the ones you like.</p>
      </section>

      <form className="search-hero" onSubmit={onSearch} role="search">
        <label htmlFor="discover-search" className="sr-only">Search places</label>
        <div className="search-bar">
          <div className="input-group">
            <Search className="input-group__icon" size={20} aria-hidden="true" />
            <input
              id="discover-search"
              ref={box}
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
      </form>

      {searchLoading ? (
        <div className="grid" aria-busy="true">
          {[0, 1, 2].map((i) => <SkeletonCard key={i} />)}
        </div>
      ) : searchError ? (
        <RetryPanel message={searchError.message} onRetry={onRetry} busy={searchLoading} />
      ) : places.length === 0 ? (
        <section aria-labelledby="moods-title">
          <h2 id="moods-title" className="section-title">What are you in the mood for in {cityName || 'the city'}?</h2>
          <div className="moods" role="group" aria-label="Popular searches">
            {DISCOVER_CATEGORIES.map((category) => (
              <button key={category} type="button" className="mood" onClick={() => onPickCategory(category)}>
                <PlaceArt text={category} />
                <span className="mood__label">{category}</span>
              </button>
            ))}
          </div>
        </section>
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
