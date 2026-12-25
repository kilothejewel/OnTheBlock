// Helpers for presenting places and itinerary stops: categories, photos,
// money, time-of-day grouping and Google Maps links.

// Warm-lit restaurant terrace used behind the login screen's brand panel. A free
// Unsplash photo, loaded from Unsplash's CDN as Unsplash asks.
export const AUTH_PHOTO = 'https://images.unsplash.com/photo-1726873800099-53f5496281e0?auto=format&fit=crop&w=1600&q=70';

// Order matters: the first rule that matches wins (e.g. "Sunset dinner at
// X Diner & Bar" is food, not nightlife).
const RULES = [
  ['museum', /\b(museum|gallery|galleries|exhibit\w*|art_gallery)\b/],
  ['cafe', /\b(caf[eé]s?|coffee|espresso|bakery|bakeries|breakfast|brunch|tea ?house|pastr\w*)\b/],
  ['food', /\b(dinner|lunch|restaurants?|food|eat\w*|tapas|tacos?|sushi|seafood|diner|bistro|pizza\w*|grill|market|meal_\w+|meal)\b/],
  ['nightlife', /\b(bars?|pubs?|cocktails?|lounge|night ?club|night_club|clubs?|nightlife|rooftop|drinks?|jazz|brewer\w*|wine)\b/],
  ['art', /\b(art|arts|mural\w*|graffiti|street-art|design district|theat(er|re))\b/],
  ['outdoor', /\b(beach\w*|parks?|garden\w*|hik\w*|walk\w*|waterfront|pier|ocean|coast\w*|trail|bay|lake|river|natural_feature|campground)\b/],
];

export function categoryOf(...texts) {
  const hay = texts.filter(Boolean).join(' ').toLowerCase();
  for (const [cat, re] of RULES) if (re.test(hay)) return cat;
  return 'place';
}

export function stopCategory(item) {
  return item.category || categoryOf(item.activity, item.location, item.description);
}

export function placeCategory(place) {
  return categoryOf(place.types, place.name);
}

// The itinerary service prefixes places it couldn't verify.
export function cleanLocation(location = '') {
  return location.replace(/^\[Unverified\]\s*/i, '');
}

// Whole amounts in the plan's currency: "$25", "£18", "R450", "¥1,500"; 0 is "Free".
export function money(n, currency = 'USD') {
  if (n === undefined || n === null || Number.isNaN(Number(n))) return null;
  if (Number(n) === 0) return 'Free';
  return new Intl.NumberFormat('en-US', {
    style: 'currency', currency, currencyDisplay: 'narrowSymbol', maximumFractionDigits: 0,
  }).format(Number(n));
}

export function priceLevelLabel(level) {
  return level ? '$'.repeat(level) : null;
}

// A Stop's per-person cost (#96): "R120–R220", "Up to R120", "R480", "Free",
// with "rough estimate" for beta cities and "Price not confirmed" when unknown.
// Older Plans have only estimated_cost.
export function costLabel(item, currency) {
  if (item.cost_basis === 'unknown') return 'Price not confirmed';
  const { cost_min: low, cost_max: high } = item;
  if (low != null && high != null) {
    let range;
    if (low === high) range = money(high, currency);
    else if (Number(low) === 0) range = `Up to ${money(high, currency)}`;
    else range = `${money(low, currency)}–${money(high, currency)}`;
    return item.cost_basis === 'beta_estimate' ? `${range} (rough estimate)` : range;
  }
  return money(item.estimated_cost, currency) || priceLevelLabel(item.price_level) || '—';
}

// Demo data (no Google key) uses ids starting with "mock_".
export function isDemoPlaceId(id) {
  return String(id || '').startsWith('mock_');
}

// Whether a place's details came from Google Places, so they need the
// "Google Maps" attribution: a real place ID, not Demo data.
export function isGooglePlace(placeId) {
  return Boolean(placeId) && !isDemoPlaceId(placeId);
}

export function sumCost(items) {
  return items.reduce((total, i) => total + (Number(i.estimated_cost) || 0), 0);
}

// "09:00 AM" -> minutes since midnight (unknown -> 9am so it sorts early)
// (a Stop's time can be null from the API)
export function minutesOf(time) {
  const m = /^(\d{1,2}):(\d{2})\s*(AM|PM)?$/i.exec(String(time ?? '').trim());
  if (!m) return 9 * 60;
  let h = parseInt(m[1], 10) % 12;
  if (m[3] && m[3].toUpperCase() === 'PM') h += 12;
  if (!m[3] && parseInt(m[1], 10) >= 12) h = parseInt(m[1], 10);
  return h * 60 + parseInt(m[2], 10);
}

export const PERIODS = [
  { id: 'Morning', time: '10:00 AM' },
  { id: 'Afternoon', time: '02:00 PM' },
  { id: 'Evening', time: '07:00 PM' },
];

export function periodOf(time) {
  const mins = minutesOf(time);
  if (mins < 12 * 60) return 'Morning';
  if (mins < 17 * 60) return 'Afternoon';
  return 'Evening';
}

// Split an itinerary into days, each grouped into Morning/Afternoon/Evening.
export function buildDays(itinerary) {
  const items = (itinerary?.items || []).map((item, index) => ({ ...item, _key: `${item.day}-${index}` }));
  const maxDay = Math.max(Number(itinerary?.duration_days) || 1, ...items.map((i) => Number(i.day) || 1));
  const days = [];
  for (let d = 1; d <= maxDay; d += 1) {
    const dayItems = items
      .filter((i) => (Number(i.day) || 1) === d)
      .sort((a, b) => minutesOf(a.time) - minutesOf(b.time));
    const groups = PERIODS.map((p) => ({
      name: p.id,
      items: dayItems.filter((i) => periodOf(i.time) === p.id),
    })).filter((g) => g.items.length > 0);
    days.push({ day: d, items: dayItems, groups, total: sumCost(dayItems) });
  }
  return days;
}

export function mapsUrl({ name, address, placeId }) {
  const params = new URLSearchParams({ api: '1' });
  params.set('query', [name, address].filter(Boolean).join(', '));
  if (placeId && !String(placeId).startsWith('mock')) params.set('query_place_id', placeId);
  return `https://www.google.com/maps/search/?${params.toString()}`;
}

export const BUDGET_LABELS = {
  $: 'Budget',
  $$: 'Moderate',
  $$$: 'Premium',
};

export function prettyType(type = '') {
  return type.replace(/_/g, ' ').trim();
}
