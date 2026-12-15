import { Heart, MapPin, Navigation, Star } from 'lucide-react';
import GoogleAttribution from './GoogleAttribution';
import PlacePhoto from './PlacePhoto';
import { isGooglePlace, mapsUrl, money, placeCategory, priceLevelLabel, prettyType } from '../lib/places';

// loadPhoto: false on Discover, whose results come from our own catalogue
// (#128): a Google photo per card would cost a call each.
export default function PlaceCard({ place, isSaved, onToggleSave, loadPhoto = true, children }) {
  const category = placeCategory(place);
  const types = (place.types || '').split(',').map((t) => t.trim()).filter(Boolean).slice(0, 3);
  // Our own per-person estimate (#175), else a Demo place's price level.
  const low = money(place.price_min, place.currency || 'ZAR');
  const high = money(place.price_max, place.currency || 'ZAR');
  const price = low ? (low === high ? `${low} pp` : `${low}–${high} pp`) : priceLevelLabel(place.price_level);
  const fromGoogle = isGooglePlace(place.google_place_id);
  const isDemo = place.demo ?? !fromGoogle;
  // Favorites are keyed on our catalogue place, else the Google or Demo place ID (#30).
  const canSave = place.place_id != null || Boolean(place.google_place_id);
  // Google's attribution goes with Google content: a rating, or a photo we load.
  const showsGoogle = fromGoogle && (loadPhoto || place.rating != null);

  return (
    <article className="card place-card hover-zoom">
      <PlacePhoto category={category} seed={place.google_place_id || place.name} src={place.photo_url} placeId={loadPhoto ? place.google_place_id : undefined}>
        {price ? <span className="badge">{price}</span> : <span />}
        {isDemo && <span className="badge badge--demo">Demo</span>}
      </PlacePhoto>

      <div className="place-card__body">
        <h3 className="place-card__name">{place.name || 'Saved place'}</h3>
        {place.address && (
          <p className="place-card__meta">
            <MapPin size={15} aria-hidden="true" style={{ flexShrink: 0 }} /> {place.address}
          </p>
        )}
        <div style={{ display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}>
          {place.rating != null && (
            <span className="place-card__rating">
              <Star size={15} fill="currentColor" aria-hidden="true" />
              {place.rating}
              <span className="sr-only"> out of 5</span>
              {place.user_rating_count != null && (
                <span className="muted" style={{ fontWeight: 400 }}>
                  ({place.user_rating_count.toLocaleString()}<span className="sr-only"> reviews</span>)
                </span>
              )}
            </span>
          )}
          {types.map((t) => <span key={t} className="tag">{prettyType(t)}</span>)}
        </div>
        {showsGoogle && <GoogleAttribution className="place-card__attribution" />}
        {children}
        <div className="place-card__footer">
          <a
            className="btn btn--outline"
            href={place.maps_url || mapsUrl({ name: place.name, address: place.address, placeId: place.google_place_id })}
            target="_blank"
            rel="noreferrer"
          >
            <Navigation size={16} aria-hidden="true" /> Directions
          </a>
          <button
            type="button"
            className={isSaved ? 'btn btn--accent-outline' : 'btn btn--primary'}
            aria-pressed={isSaved}
            aria-label={isSaved ? `In Favorites. Remove ${place.name} from Favorites` : `Add ${place.name} to Favorites`}
            disabled={!canSave}
            title={canSave ? undefined : "This place can't be saved yet."}
            onClick={() => onToggleSave(place)}
          >
            <Heart size={16} aria-hidden="true" fill={isSaved ? 'currentColor' : 'none'} />
            {isSaved ? 'Favorite' : 'Add to Favorites'}
          </button>
        </div>
      </div>
    </article>
  );
}
