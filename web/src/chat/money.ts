// Amounts and totals in the city's currency: "R780–R940", "≈R780–R940 of R1,000".

const SYMBOLS: Record<string, string> = { ZAR: 'R', USD: '$', GBP: '£', JPY: '¥' };

export function money(amount: number, currency: string): string {
  const symbol = SYMBOLS[currency];
  const digits = Math.round(amount).toLocaleString('en-ZA').replace(/ |\s/g, ',');
  return symbol ? `${symbol}${digits}` : `${digits} ${currency}`;
}

/** A cost range, or null when it isn't known ("price not confirmed"). */
export function range(min: number | null | undefined, max: number | null | undefined, currency: string): string | null {
  if (min == null || max == null) return null;
  if (max === 0) return 'Free';
  if (min === max) return money(min, currency);
  return `${money(min, currency)}–${money(max, currency)}`;
}

export interface Costed {
  cost_min?: number | null;
  cost_max?: number | null;
}

export interface Total {
  min: number;
  max: number;
  unknown: number; // Stops and legs whose cost isn't known
}

/** Σ over Stops and the legs between them, counting only what's known. */
export function total(stops: Array<Costed & { travel_to_next?: Costed | null }>): Total {
  const items: Costed[] = stops.flatMap((s) => (s.travel_to_next ? [s, s.travel_to_next] : [s]));
  let min = 0;
  let max = 0;
  let unknown = 0;
  for (const item of items) {
    if (item.cost_min == null || item.cost_max == null) unknown += 1;
    else {
      min += item.cost_min;
      max += item.cost_max;
    }
  }
  return { min, max, unknown };
}

/** "≈R780–R940 of R1,000", or without "of …" when there's no budget. */
export function totalLine(t: Total, currency: string, budget?: number | null): string {
  const of = budget != null && budget > 0 ? ` of ${money(budget, currency)}` : '';
  if (t.max === 0 && t.unknown > 0) return `Prices not confirmed yet${budget ? ` (budget ${money(budget, currency)})` : ''}`;
  const spend = t.max === 0 ? 'Free' : `≈${range(t.min, t.max, currency)}`;
  const more = t.unknown > 0 ? ' + some prices not confirmed' : '';
  return `${spend}${of}${more}`;
}

/** Whether the top of the range goes over the budget (for the warning colour). */
export function overBudget(t: Total, budget?: number | null): boolean {
  return budget != null && t.max > budget;
}

export interface Breakdown {
  stops: number; // top of the range, per person
  transport: number;
  left: number; // headroom under the budget
  over: number; // how far the top of the range goes past it
}

/** The top of the range split into Stops and transport, against the budget, for the bar (#104). */
export function breakdown(stops: Array<Costed & { travel_to_next?: Costed | null }>, budget?: number | null): Breakdown {
  const sum = (items: Costed[]) => items.reduce((n, c) => n + (c.cost_max ?? 0), 0);
  const places = sum(stops);
  const transport = sum(stops.flatMap((s) => (s.travel_to_next ? [s.travel_to_next] : [])));
  const spent = places + transport;
  const hasBudget = budget != null && budget > 0;
  return {
    stops: places,
    transport,
    left: hasBudget ? Math.max(0, budget - spent) : 0,
    over: hasBudget ? Math.max(0, spent - budget) : 0,
  };
}

/** One line when the top of the range is within 10% under the budget; null otherwise. */
export function closeToBudget(t: Total, budget: number | null | undefined, currency: string): string | null {
  if (budget == null || budget <= 0 || t.max > budget || t.max < budget * 0.9) return null;
  const left = budget - t.max;
  return left < 1 ? 'Right at your budget per person.' : `Close to your budget: about ${money(left, currency)} left per person.`;
}

const BASES: Record<string, string> = {
  fee_table: 'the entry fee',
  venue_menu: "the venue's own menu",
  google_price_range: "Google's price range",
  google_price_level: "Google's price level",
  category_band: 'what this kind of place usually costs',
  default: 'what this part of the day usually costs',
  beta_estimate: 'a rough estimate for a beta city',
  e_hailing_rates: 'typical e-hailing fares',
  parking_rates: 'local parking rates',
  free: 'free',
};

/** Where a cost comes from, in plain words ("the entry fee"). */
export function basisLabel(basis: string): string {
  return BASES[basis] ?? basis.replaceAll('_', ' ');
}
