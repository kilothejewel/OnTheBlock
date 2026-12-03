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
