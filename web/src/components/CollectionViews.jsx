import { useState } from 'react';
import { Link } from 'react-router';
import { ArrowRight, Check, History, Heart, MapPin, Sparkles, Compass } from 'lucide-react';
import PlacePhoto from './PlacePhoto';
import PlaceCard from './PlaceCard';
import { EmptyState } from './Feedback';
import { BUDGET_LABELS, cleanLocation, money, stopCategory, sumCost } from '../lib/places';

export function TripsView({ trips, onOpen, onPlan }) {
  return (
    <>
      <section className="page-header">
        <span className="eyebrow">History</span>
        <h1 className="page-title">Your plans</h1>
        <p className="page-lede">Every plan you've saved, ready for the day you go.</p>
      </section>

      {trips.length === 0 ? (
        <EmptyState
          icon={History}
          title="No plans yet"
          action={(
            <button type="button" className="btn btn--primary btn--lg" onClick={onPlan}>
              <Sparkles size={18} aria-hidden="true" /> Plan a day
            </button>
          )}
        >
          Plan a day out and save it here.
        </EmptyState>
      ) : (
        <div className="grid">
          {trips.map((trip) => {
            const items = trip.items || [];
            const first = items[0];
            const total = sumCost(items);
            return (
              <article key={trip.id} className="card trip-card hover-zoom">
                <PlacePhoto
                  category={first ? stopCategory(first) : 'place'}
                  seed={first ? `${cleanLocation(first.location)}-${first.time}` : trip.title}
                  src={first?.photo_url}
                  placeId={first?.google_place_id}
                >
                  <span className="badge">{trip.budget} {BUDGET_LABELS[trip.budget] || ''}</span>
                </PlacePhoto>
                <div className="trip-card__body">
                  <h2 className="trip-card__title">
                    <button type="button" className="trip-card__link" onClick={() => onOpen(trip)}>{trip.title}</button>
                  </h2>
                  <span className="trip-card__meta">
                    <span style={{ display: 'inline-flex', alignItems: 'center', gap: 4 }}>
                      <MapPin size={14} aria-hidden="true" /> {trip.destination}
                    </span>
                    <span>{trip.duration_days} {Number(trip.duration_days) === 1 ? 'day' : 'days'}</span>
                    <span>{items.length} {items.length === 1 ? 'stop' : 'stops'}</span>
                  </span>
                  <span className="trip-card__foot">
                    <span className="muted">Est. {money(total, trip.currency || 'USD') || '—'}</span>
                    <span className="trip-card__cta" aria-hidden="true">View trip <ArrowRight size={16} /></span>
                  </span>
                </div>
              </article>
            );
          })}
        </div>
      )}
    </>
  );
}

// Favorites (#175): grouped by city, each with a private note, Been here and Add to a plan.
export function SavedView({ places, cities = [], onToggleSave, onUpdate, onDiscover }) {
  const groups = [];
  for (const place of places) {
    const key = place.city || '';
    let group = groups.find((g) => g.key === key);
    if (!group) {
      group = { key, name: cities.find((c) => c.slug === key)?.name || 'Other places', places: [] };
      groups.push(group);
    }
    group.places.push(place);
  }
  return (
    <>
      <section className="page-header">
        <span className="eyebrow">Favorites</span>
        <h1 className="page-title">Your favorite places</h1>
        <p className="page-lede">Your shortlist, with your own notes. Add any of these to a day plan.</p>
      </section>

      {places.length === 0 ? (
        <EmptyState
          icon={Heart}
          title="No favorites yet"
          action={(
            <button type="button" className="btn btn--primary btn--lg" onClick={onDiscover}>
              <Compass size={18} aria-hidden="true" /> Discover places
            </button>
          )}
        >
          Tap the heart on any place in Discover and it will show up here.
        </EmptyState>
      ) : groups.map((group) => (
        <section key={group.key || 'other'} className="favourites-group" aria-labelledby={`fav-city-${group.key || 'other'}`}>
          {groups.length > 1 && <h2 id={`fav-city-${group.key || 'other'}`} className="section-title">{group.name}</h2>}
          <div className="grid">
            {group.places.map((place) => (
              <PlaceCard key={place.id} place={place} isSaved onToggleSave={onToggleSave}>
                <FavouriteExtras place={place} onUpdate={onUpdate} />
              </PlaceCard>
            ))}
          </div>
        </section>
      ))}
    </>
  );
}

function FavouriteExtras({ place, onUpdate }) {
  const [note, setNote] = useState(place.note || '');
  const [savedNote, setSavedNote] = useState(place.note || '');
  if ((place.note || '') !== savedNote) {  // changed elsewhere (an Undo, a failed save)
    setSavedNote(place.note || '');
    setNote(place.note || '');
  }
  const noteId = `fav-note-${place.id}`;
  const saveNote = () => {
    if (note.trim() !== savedNote.trim()) onUpdate(place, { note: note.trim() });
  };
  return (
    <div className="favourite-extras">
      <label htmlFor={noteId} className="favourite-extras__label">Private note</label>
      <textarea
        id={noteId}
        className="input favourite-extras__note"
        rows={2}
        maxLength={500}
        value={note}
        placeholder="Only you see this"
        onChange={(e) => setNote(e.target.value)}
        onBlur={saveNote}
      />
      <div className="favourite-extras__actions">
        <button
          type="button"
          className="chip"
          aria-pressed={Boolean(place.visited)}
          onClick={() => onUpdate(place, { visited: !place.visited })}
        >
          <Check size={14} aria-hidden="true" /> Been here
        </button>
        {place.city && place.name && (
          <Link className="btn btn--ghost btn--sm" to={`/plan/${place.city}?add=${encodeURIComponent(place.name)}`}>
            <Sparkles size={14} aria-hidden="true" /> Add to a plan
          </Link>
        )}
      </div>
    </div>
  );
}
