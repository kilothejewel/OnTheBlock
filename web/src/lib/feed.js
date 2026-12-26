import { useCallback, useEffect, useRef, useState } from 'react';

// The feed's category chips: the same keys as CATEGORIES in app/services/feed.py (#190).
export const FEED_CATEGORIES = [
  { key: 'food', label: 'Food' }, { key: 'coffee', label: 'Coffee' }, { key: 'drinks', label: 'Drinks' },
  { key: 'nightlife', label: 'Nightlife' }, { key: 'outdoors', label: 'Outdoors' }, { key: 'culture', label: 'Culture' },
  { key: 'markets', label: 'Markets' }, { key: 'wine', label: 'Wine' },
];

// The Discover feed (#190), a page at a time. Key the component that uses it
// by city and category, so a new choice starts a fresh list.
export function feedPath(city, category, cursor) {
  const query = new URLSearchParams();
  if (category) query.set('category', category);
  if (cursor) query.set('cursor', cursor);
  const qs = query.toString();
  return `/cities/${encodeURIComponent(city)}/feed${qs ? `?${qs}` : ''}`;
}

// The path key of a tile's place page (#186): the catalogue id, else a Demo place's mock_ id.
export function placeKey(tile) {
  return String(tile.place_id ?? tile.google_place_id ?? tile.name);
}

// The last feed shown, kept a few minutes so Back from a place page returns
// to the same tiles and scroll position instead of reloading from the top.
const KEEP_MS = 5 * 60 * 1000;
let last = null; // { key, at, state, scrollY }

export function forgetFeed() {
  last = null;
}

export function useFeed(api, city, category) {
  const memoryKey = `${city}:${category ?? ''}`;
  const [kept] = useState(() => (last && last.key === memoryKey && Date.now() - last.at < KEEP_MS && !last.state.error ? last : null));
  const [state, setState] = useState(() => kept?.state ?? { tiles: [], cursor: null, done: false, loading: true, error: null, demo: false, categories: [] });
  const busy = useRef(false);

  useEffect(() => {
    if (!state.loading) last = { key: memoryKey, at: Date.now(), state, scrollY: last?.key === memoryKey ? last.scrollY : 0 };
  }, [memoryKey, state]);
  const rememberScroll = useCallback((y) => {
    if (last && last.key === memoryKey) last = { ...last, scrollY: y };
  }, [memoryKey]);

  const load = useCallback(async (cursor) => {
    if (busy.current) return;
    busy.current = true;
    if (cursor !== null) setState((s) => ({ ...s, loading: true, error: null }));
    try {
      const body = await api(feedPath(city, category, cursor));
      setState((s) => ({
        tiles: cursor ? [...s.tiles, ...body.tiles] : body.tiles,
        cursor: body.next_cursor ?? null,
        done: !body.next_cursor,
        loading: false,
        error: null,
        demo: Boolean(body.demo),
        categories: body.categories || s.categories,
      }));
    } catch (err) {
      setState((s) => ({ ...s, loading: false, error: { message: err.message || "Couldn't load places. Please try again." } }));
    } finally {
      busy.current = false;
    }
  }, [api, city, category]);

  useEffect(() => {
    if (!kept) load(null);
  }, [kept, load]);

  const { cursor, done, loading, tiles } = state;
  const loadMore = useCallback(() => {
    if (!done && !loading && cursor) load(cursor);
  }, [cursor, done, load, loading]);
  const retry = useCallback(() => load(tiles.length ? cursor : null), [cursor, load, tiles.length]);

  return { ...state, loadMore, retry, rememberScroll, restoredScroll: kept ? kept.scrollY : null };
}
