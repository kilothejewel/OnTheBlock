// Favorites (#30): keyed on our catalogue place, else the Google or Demo place ID.
import { apiFetch } from '../lib/api';

export function favouriteKey(fav) {
  return fav.place_id ?? fav.google_place_id;
}

export function isSameFavourite(fav, place) {
  if (fav.place_id != null && place.place_id != null) return fav.place_id === place.place_id;
  return Boolean(fav.google_place_id) && fav.google_place_id === place.google_place_id;
}

// An old saved place our catalogue doesn't know has no name: ask the details
// endpoint (its name is shown with Google's attribution, never stored).
export async function withNames(favourites, token) {
  const missing = favourites.filter((f) => !f.name && f.google_place_id).map((f) => f.google_place_id).slice(0, 20);
  if (missing.length === 0) return favourites;
  try {
    const details = await apiFetch(`/places?ids=${missing.map(encodeURIComponent).join(',')}`, { token });
    const byId = new Map(details.map((d) => [d.google_place_id, d]));
    return favourites.map((f) => {
      const d = byId.get(f.google_place_id);
      return d?.name ? { ...f, name: d.name, address: d.address ?? f.address, rating: d.rating ?? null } : f;
    });
  } catch {
    return favourites;
  }
}
