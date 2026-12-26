import { useEffect, useRef, useState } from 'react';
import { Info, LoaderCircle, X } from 'lucide-react';
import PlaceArt from './PlaceArt';
import PlaceCard from './PlaceCard';
import { RetryPanel } from './Feedback';
import { useFeed } from '../lib/feed';
import { isSameFavourite } from '../state/favourites';

function FeedTile({ tile, onOpen }) {
  return (
    <li className={tile.featured ? 'feed-tile feed-tile--tall' : 'feed-tile'}>
      <button type="button" className="feed-tile__button" onClick={() => onOpen(tile)}>
        {tile.cover_url
          ? <img className="feed-tile__img" src={tile.cover_url} alt="" loading="lazy" decoding="async" sizes="(min-width: 1200px) 20vw, (min-width: 768px) 25vw, 33vw" />
          : <PlaceArt category={tile.category} text={`${tile.name} ${tile.types || ''}`} />}
        <span className="feed-tile__label">
          <span className="feed-tile__name">{tile.name}</span>
          {tile.address && <span className="feed-tile__where">{tile.address.split(',')[0]}</span>}
        </span>
        {tile.featured && <span className="badge feed-tile__badge">Featured</span>}
      </button>
    </li>
  );
}

// A place opened from the grid, until its own page lands (#186): the place card in a sheet.
function PlaceSheet({ place, isSaved, onToggleSave, onClose }) {
  const ref = useRef(null);
  const onCloseRef = useRef(onClose);
  useEffect(() => { onCloseRef.current = onClose; }, [onClose]);
  useEffect(() => {
    const onKey = (e) => { if (e.key === 'Escape') onCloseRef.current(); };
    document.addEventListener('keydown', onKey);
    ref.current?.focus();
    return () => document.removeEventListener('keydown', onKey);
  }, []);
  return (
    <div className="scrim" onMouseDown={(e) => { if (e.target === e.currentTarget) onClose(); }}>
      <div className="sheet place-sheet" role="dialog" aria-modal="true" aria-label={place.name} tabIndex={-1} ref={ref}>
        <div className="place-sheet__head">
          <button type="button" className="btn btn--ghost btn--icon" aria-label="Close" onClick={onClose}>
            <X size={20} aria-hidden="true" />
          </button>
        </div>
        <PlaceCard place={place} loadPhoto={false} isSaved={isSaved} onToggleSave={onToggleSave} />
      </div>
    </div>
  );
}

export default function DiscoverFeed({ api, city, cityName, category, savedHotspots, onToggleSave }) {
  const feed = useFeed(api, city, category);
  const [open, setOpen] = useState(null);
  const sentinel = useRef(null);
  const { loadMore } = feed;

  // Infinite scroll: the next page loads as the end of the grid comes near.
  useEffect(() => {
    const end = sentinel.current;
    if (!end || typeof IntersectionObserver === 'undefined') return undefined;
    const watch = new IntersectionObserver((entries) => { if (entries.some((e) => e.isIntersecting)) loadMore(); }, { rootMargin: '600px 0px' });
    watch.observe(end);
    return () => watch.disconnect();
  }, [loadMore]);

  if (feed.error && feed.tiles.length === 0) return <RetryPanel message={feed.error.message} onRetry={feed.retry} busy={feed.loading} />;

  return (
    <section aria-label={`Places in ${cityName || 'the city'}`} aria-busy={feed.loading}>
      {feed.demo && (
        <p className="demo-note">
          <Info size={16} aria-hidden="true" style={{ flexShrink: 0, marginTop: 2 }} />
          Showing demo places for {cityName}. Live photos, ratings and prices appear when Google Places is connected.
        </p>
      )}
      {!feed.loading && feed.tiles.length === 0 && !feed.error && (
        <p className="muted feed-empty">Nothing here yet. Try another category, or search.</p>
      )}
      <ul className="feed-grid">
        {feed.tiles.map((tile) => <FeedTile key={tile.place_id ?? tile.google_place_id ?? tile.name} tile={tile} onOpen={setOpen} />)}
        {feed.loading && [0, 1, 2, 3, 4, 5].map((i) => <li key={`s${i}`} className="feed-tile skeleton" aria-hidden="true" />)}
      </ul>
      <div ref={sentinel} className="feed-end">
        {feed.error ? <RetryPanel message={feed.error.message} onRetry={feed.retry} busy={feed.loading} />
          : feed.loading && feed.tiles.length > 0 ? <LoaderCircle size={20} className="spinner" aria-label="Loading more places" />
            : !feed.done && <button type="button" className="btn btn--outline" onClick={loadMore}>Show more</button>}
      </div>
      {open && (
        <PlaceSheet
          place={open}
          isSaved={savedHotspots.some((h) => isSameFavourite(h, open))}
          onToggleSave={onToggleSave}
          onClose={() => setOpen(null)}
        />
      )}
    </section>
  );
}
