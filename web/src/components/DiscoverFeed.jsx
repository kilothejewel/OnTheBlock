import { useEffect, useLayoutEffect, useRef } from 'react';
import { Link } from 'react-router';
import { Info, LoaderCircle } from 'lucide-react';
import PlaceArt from './PlaceArt';
import { RetryPanel } from './Feedback';
import { placeKey, useFeed } from '../lib/feed';

function FeedTile({ tile }) {
  return (
    <li className={tile.featured ? 'feed-tile feed-tile--tall' : 'feed-tile'}>
      <Link className="feed-tile__button" to={`/places/${encodeURIComponent(placeKey(tile))}`}>
        {tile.cover_url
          ? <img className="feed-tile__img" src={tile.cover_url} alt="" loading="lazy" decoding="async" sizes="(min-width: 1200px) 20vw, (min-width: 768px) 25vw, 33vw" />
          : <PlaceArt category={tile.category} text={`${tile.name} ${tile.types || ''}`} />}
        <span className="feed-tile__label">
          <span className="feed-tile__name">{tile.name}</span>
          {tile.address && <span className="feed-tile__where">{tile.address.split(',')[0]}</span>}
        </span>
        {tile.featured && <span className="badge feed-tile__badge">Featured</span>}
      </Link>
    </li>
  );
}

export default function DiscoverFeed({ api, city, cityName, category }) {
  const feed = useFeed(api, city, category);
  const sentinel = useRef(null);
  const { loadMore, restoredScroll, rememberScroll } = feed;

  // Back from a place: the same tiles, at the same place in the list.
  useLayoutEffect(() => {
    if (restoredScroll != null) window.scrollTo(0, restoredScroll);
    return () => rememberScroll(window.scrollY);
  }, [restoredScroll, rememberScroll]);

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
        {feed.tiles.map((tile) => <FeedTile key={placeKey(tile)} tile={tile} />)}
        {feed.loading && [0, 1, 2, 3, 4, 5].map((i) => <li key={`s${i}`} className="feed-tile skeleton" aria-hidden="true" />)}
      </ul>
      <div ref={sentinel} className="feed-end">
        {feed.error ? <RetryPanel message={feed.error.message} onRetry={feed.retry} busy={feed.loading} />
          : feed.loading && feed.tiles.length > 0 ? <LoaderCircle size={20} className="spinner" aria-label="Loading more places" />
            : !feed.done && <button type="button" className="btn btn--outline" onClick={loadMore}>Show more</button>}
      </div>
    </section>
  );
}
