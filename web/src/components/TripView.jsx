import { useEffect, useMemo, useState } from 'react';
import {
  ArrowLeft, BadgeCheck, CalendarDays, ChevronDown, ChevronUp, Info, MapPin, Navigation, Trash2,
} from 'lucide-react';
import GoogleAttribution from './GoogleAttribution';
import PlacePhoto from './PlacePhoto';
import { fetchPlaceDetails } from '../lib/placeDetails';
import { CATEGORY_ICONS } from '../lib/categoryIcons';
import {
  BUDGET_LABELS, buildDays, cleanLocation, costLabel, isDemoPlaceId, isGooglePlace, mapsUrl, money, stopCategory,
} from '../lib/places';

/* ------------------------------------------------------------------ */
/* One stop on the timeline                                            */
/* ------------------------------------------------------------------ */
function StopCard({ item, open, onToggle, currency, details }) {
  const category = stopCategory(item);
  const Icon = CATEGORY_ICONS[category];
  // A Stop saved with only its place ID gets its name and address from Google (#29).
  const location = cleanLocation(item.location) || details?.name || '';
  const address = item.address || details?.address;
  const title = location || item.activity;
  const showActivity = location && item.activity && item.activity !== location;
  const detailsId = `stop-details-${item._key}`;

  return (
    <article className="card stop hover-zoom">
      {/* The real photo only once the Stop is opened, so a Plan doesn't fetch one per Stop (#29). */}
      <PlacePhoto category={category} seed={`${title}-${item.time}`} src={item.photo_url} placeId={open ? item.google_place_id : undefined} iconSize={44}>
        <span className="time-chip">{item.time}</span>
        {Icon && <span className="icon-chip" aria-hidden="true"><Icon size={16} /></span>}
      </PlacePhoto>

      <div className="stop__body">
        <div className="stop__top">
          <div style={{ minWidth: 0 }}>
            <h3 className="stop__title">{title}</h3>
            {showActivity && <p className="stop__activity">{item.activity}</p>}
          </div>
          <span className="stop__cost" aria-label={`Estimated cost ${costLabel(item, currency)}`}>{costLabel(item, currency)}</span>
        </div>

        {address ? (
          <p className="stop__meta">
            <MapPin size={14} aria-hidden="true" style={{ flexShrink: 0 }} />
            <span>{address}</span>
            {item.verified && (
              <span className="stop__verified"><BadgeCheck size={14} aria-hidden="true" /> Verified place</span>
            )}
          </p>
        ) : (item.verified === false || /^\[Unverified\]/i.test(item.location || '')) ? (
          <p className="stop__meta">General activity · no fixed address</p>
        ) : null}

        {open && item.description && (
          <p id={detailsId} className="stop__desc">{item.description}</p>
        )}

        {isGooglePlace(item.google_place_id) && <GoogleAttribution className="stop__attribution" />}

        <div className="stop__actions">
          {item.description && (
            <button type="button" className="btn btn--outline" aria-expanded={open} aria-controls={open ? detailsId : undefined} onClick={onToggle}>
              {open ? 'Hide details' : 'Details'}
              {open ? <ChevronUp size={16} aria-hidden="true" /> : <ChevronDown size={16} aria-hidden="true" />}
            </button>
          )}
          <a
            className="btn btn--accent-outline"
            href={mapsUrl({ name: location || item.activity, address, placeId: item.google_place_id })}
            target="_blank"
            rel="noreferrer"
          >
            <Navigation size={16} aria-hidden="true" /> Directions
          </a>
        </div>
      </div>
    </article>
  );
}

/* ------------------------------------------------------------------ */
/* The trip screen                                                     */
/* ------------------------------------------------------------------ */
// A saved Plan from History. New Plans are made and reviewed in the chat (#118).
export default function TripView({ itinerary, onBack, onDelete }) {
  const currency = itinerary.currency || 'USD';
  const isDemo = Boolean(itinerary.demo) || (itinerary.items || []).some((i) => isDemoPlaceId(i.google_place_id));
  const days = useMemo(() => buildDays(itinerary), [itinerary]);
  const [dayIdx, setDayIdx] = useState(0);
  const [openKeys, setOpenKeys] = useState(() => new Set());
  const [confirmDelete, setConfirmDelete] = useState(false);
  // place id -> display details, fetched once for the whole Plan (one batched request).
  const [details, setDetails] = useState(() => new Map());
  const placeIds = useMemo(
    () => [...new Set((itinerary.items || []).map((i) => i.google_place_id).filter((id) => isGooglePlace(id)))],
    [itinerary],
  );
  useEffect(() => {
    let cancelled = false;
    Promise.all(placeIds.map((id) => fetchPlaceDetails(id).then((d) => [id, d]))).then((pairs) => {
      if (!cancelled) setDetails(new Map(pairs.filter(([, d]) => d)));
    });
    return () => { cancelled = true; };
  }, [placeIds]);

  const safeIdx = Math.min(dayIdx, days.length - 1);
  const current = days[safeIdx];
  const tripTotal = days.reduce((t, d) => t + d.total, 0);
  const maxDayTotal = Math.max(1, ...days.map((d) => d.total));
  const stopCount = days.reduce((t, d) => t + d.items.length, 0);

  const pickDay = (i) => { setDayIdx(i); setOpenKeys(new Set()); };
  const toggle = (key) => setOpenKeys((prev) => {
    const next = new Set(prev);
    if (next.has(key)) next.delete(key); else next.add(key);
    return next;
  });

  const dayTabLabel = (d) => `${d.items.length} ${d.items.length === 1 ? 'stop' : 'stops'} · ${money(d.total, currency) || '—'}`;

  const deleteBlock = confirmDelete ? (
    <div className="confirm" role="alertdialog" aria-labelledby="confirm-delete-text">
      <p id="confirm-delete-text" style={{ fontWeight: 600 }}>Delete this trip? This can't be undone.</p>
      <div className="confirm__actions">
        <button type="button" className="btn btn--outline" onClick={() => setConfirmDelete(false)}>Keep it</button>
        <button type="button" className="btn btn--primary" onClick={() => onDelete(itinerary.id)}>Delete</button>
      </div>
    </div>
  ) : (
    <button type="button" className="btn btn--danger-ghost btn--block" onClick={() => setConfirmDelete(true)}>
      <Trash2 size={16} aria-hidden="true" /> Delete trip
    </button>
  );

  return (
    <div className="trip">
      <div className="trip__main">
        <button type="button" className="btn btn--ghost trip__back" onClick={onBack}>
          <ArrowLeft size={18} aria-hidden="true" /> All plans
        </button>

        <header className="trip__header">
          <span className="eyebrow">Saved plan</span>
          <h1 className="page-title">{itinerary.title}</h1>
          <div className="trip__meta">
            <span className="trip__meta-item"><MapPin size={16} aria-hidden="true" /> {itinerary.destination}</span>
            <span aria-hidden="true">·</span>
            <span>{days.length} {days.length === 1 ? 'day' : 'days'}</span>
            <span aria-hidden="true">·</span>
            <span>{stopCount} {stopCount === 1 ? 'stop' : 'stops'}</span>
            <span className="badge">{itinerary.budget} {BUDGET_LABELS[itinerary.budget] || ''}</span>
          </div>
          {itinerary.created_at && (
            <span className="muted" style={{ fontSize: 14 }}>
              <CalendarDays size={14} aria-hidden="true" style={{ verticalAlign: -2, marginRight: 6 }} />
              Saved {new Date(itinerary.created_at).toLocaleDateString(undefined, { day: 'numeric', month: 'short', year: 'numeric' })}
            </span>
          )}
        </header>

        {isDemo && (
          <p className="demo-note">
            <Info size={16} aria-hidden="true" style={{ flexShrink: 0, marginTop: 2 }} />
            Demo plan built from well-known places. Live photos, ratings and opening hours appear when Google Places is connected.
          </p>
        )}

        {/* Budget summary (phones & tablets; desktop shows it in the side panel) */}
        <section className="card budget-card only-narrow" aria-label="Budget">
          <div>
            <div className="budget-card__label">Day {current.day} estimate</div>
            <div className="budget-card__big">{money(current.total, currency) || '—'}</div>
          </div>
          <div style={{ textAlign: 'right' }}>
            <div className="budget-card__label">Total</div>
            <div style={{ fontSize: 16, fontWeight: 700 }}>{money(tripTotal, currency) || '—'}</div>
            <div className="muted" style={{ fontSize: 12 }}>{currency} per person, approx.</div>
          </div>
        </section>

        {/* Day tabs */}
        {days.length > 1 && (
          <>
            <div className="segmented day-tabs-narrow" role="group" aria-label="Choose a day">
              {days.map((d, i) => (
                <button key={d.day} type="button" className="segmented__option" aria-pressed={i === safeIdx} onClick={() => pickDay(i)}>
                  Day {d.day}
                  <span className="segmented__sub">{dayTabLabel(d)}</span>
                </button>
              ))}
            </div>
            <div className="day-tabs-wide" role="group" aria-label="Choose a day">
              {days.map((d, i) => (
                <button key={d.day} type="button" className="day-tab" aria-pressed={i === safeIdx} onClick={() => pickDay(i)}>
                  <span className="day-tab__label">Day {d.day}</span>
                  <span className="day-tab__sub">{dayTabLabel(d)}</span>
                </button>
              ))}
            </div>
          </>
        )}

        {/* Timeline */}
        <section className="timeline" aria-label={`Day ${current.day} schedule`}>
          {current.groups.length === 0 && (
            <p className="timeline__empty">Nothing planned for this day yet.</p>
          )}
          {current.groups.map((group, gi) => (
            <div key={group.name} className="timeline__group">
              <div className="timeline__rail" aria-hidden="true">
                <div className="timeline__dot" />
                {gi < current.groups.length - 1 && <div className="timeline__line" />}
              </div>
              <div className="timeline__body">
                <h2 className="timeline__label">{group.name}</h2>
                {group.items.map((item) => (
                  <StopCard key={item._key} item={item} currency={currency} details={details.get(item.google_place_id)} open={openKeys.has(item._key)} onToggle={() => toggle(item._key)} />
                ))}
              </div>
            </div>
          ))}
        </section>

        <div className="only-narrow">{deleteBlock}</div>
      </div>

      {/* Desktop side panel */}
      <aside className="trip__aside" aria-label="Plan summary">
        <section className="card card--pad summary">
          <div className="summary__head">
            <h2 className="section-title" style={{ fontSize: 18 }}>Budget</h2>
            <span className="badge">{itinerary.budget} {BUDGET_LABELS[itinerary.budget] || ''}</span>
          </div>
          <div>
            <div className="summary__total">{money(tripTotal, currency) || '—'}</div>
            <div className="muted" style={{ fontSize: 13 }}>Estimated, {currency} per person</div>
          </div>
          {days.length > 1 && (
            <div className="summary__rows">
              {days.map((d) => (
                <div key={d.day} className="summary__row">
                  <div className="summary__row-top">
                    <span style={{ color: 'var(--text-2)' }}>Day {d.day}</span>
                    <span style={{ fontWeight: 700 }}>{money(d.total, currency) || '—'}</span>
                  </div>
                  <div className="bar"><div className="bar__fill" style={{ width: `${Math.round((d.total / maxDayTotal) * 100)}%` }} /></div>
                </div>
              ))}
            </div>
          )}
          <div className="summary__actions">
            {deleteBlock}
          </div>
        </section>

      </aside>

    </div>
  );
}
