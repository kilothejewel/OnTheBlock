// Which drawing stands in for a place that has no real photo (PlaceArt.jsx).
// The first rule that matches what we know about the place wins; then its category.
const RULES = [
  ['beach', /\b(beach\w*|surf\w*|swim\w*|muizenberg|clifton|umhlanga|promenade|beachfront)\b/],
  ['harbour', /\b(harbour|harbor|waterfront|marina|boat\w*|cruise|pier|docks?|kalk bay|aquarium)\b/],
  ['wine', /\b(wine\w*|vineyards?|cellar|estate)\b/],
  ['market', /\b(markets?|food hall|shopping|mall)\b/],
  ['mountain', /\b(mountains?|hik\w*|peak|trail|lion'?s head|cable ?way|viewpoint|lookout)\b/],
  ['garden', /\b(gardens?|parks?|nature|botanical\w*|kirstenbosch|picnic|zoo)\b/],
  ['club', /\b(club\w*|nightlife|night_club|jazz|live music|dj|dance\w*|party)\b/],
  ['coffee', /\b(caf[eé]s?|coffee|espresso|roaster\w*|baker\w*|breakfast|brunch|tea)\b/],
  ['museum', /\b(museums?|history|heritage|castle|monument|memorial)\b/],
  ['gallery', /\b(art|arts|gallery|galleries|art_gallery|mural\w*|theat(er|re))\b/],
  ['food', /\b(lunch|dinner|restaurants?|food|eat\w*|sushi|seafood|grill|bistro|meal|bunny chow)\b/],
  ['drinks', /\b(bars?|pubs?|cocktails?|drinks?|rooftop|sundowners?|brewer\w*)\b/],
];

const BY_CATEGORY = {
  cafe: 'coffee', museum: 'museum', art: 'gallery', food: 'food', nightlife: 'club', outdoor: 'garden',
};

export function artKind(category, ...texts) {
  const words = texts.filter(Boolean).join(' ').replace(/_/g, ' ').toLowerCase();
  for (const [kind, re] of RULES) if (re.test(words)) return kind;
  return BY_CATEGORY[category] || artFromWord(category) || 'city';
}

// A Slot kind ("breakfast", "nightlife") used as the category, as in History's covers.
function artFromWord(word) {
  const text = String(word || '').replace(/_/g, ' ');
  return RULES.find(([, re]) => re.test(text))?.[0];
}
