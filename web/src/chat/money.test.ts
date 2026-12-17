import { describe, expect, it } from 'vitest';
import { basisLabel, breakdown, closeToBudget, money, overBudget, range, total, totalLine } from './money';

describe('money and ranges', () => {
  it('formats rands with thousands separators', () => {
    expect(money(1000, 'ZAR')).toBe('R1,000');
    expect(money(780, 'ZAR')).toBe('R780');
    expect(money(25, 'USD')).toBe('$25');
  });

  it('shows a range, one amount, free, or nothing when unknown', () => {
    expect(range(150, 250, 'ZAR')).toBe('R150–R250');
    expect(range(200, 200, 'ZAR')).toBe('R200');
    expect(range(0, 0, 'ZAR')).toBe('Free');
    expect(range(null, null, 'ZAR')).toBeNull();
  });
});

describe('the running total', () => {
  const stops = [
    { cost_min: 0, cost_max: 0, travel_to_next: { cost_min: 60, cost_max: 90 } },
    { cost_min: 200, cost_max: 300, travel_to_next: { cost_min: null, cost_max: null } },
    { cost_min: 520, cost_max: 550 },
  ];

  it('adds Stops and legs, counting unknown prices separately', () => {
    expect(total(stops)).toEqual({ min: 780, max: 940, unknown: 1 });
  });

  it('reads "≈R780–R940 of R1,000" and flags unconfirmed prices', () => {
    expect(totalLine({ min: 780, max: 940, unknown: 0 }, 'ZAR', 1000)).toBe('≈R780–R940 of R1,000');
    expect(totalLine(total(stops), 'ZAR', 1000)).toBe('≈R780–R940 of R1,000 + some prices not confirmed');
    expect(totalLine({ min: 0, max: 0, unknown: 0 }, 'ZAR', 0)).toBe('Free');
    expect(totalLine({ min: 100, max: 200, unknown: 0 }, 'ZAR')).toBe('≈R100–R200');
    expect(totalLine({ min: 0, max: 0, unknown: 3 }, 'ZAR', 1000)).toBe('Prices not confirmed yet (budget R1,000)');
  });

  it('knows when the top of the range is over budget', () => {
    expect(overBudget({ min: 780, max: 940, unknown: 0 }, 1000)).toBe(false);
    expect(overBudget({ min: 900, max: 1100, unknown: 0 }, 1000)).toBe(true);
    expect(overBudget({ min: 900, max: 1100, unknown: 0 }, null)).toBe(false);
  });
});

describe('the budget breakdown (#104)', () => {
  const stops = [
    { cost_min: 100, cost_max: 120, travel_to_next: { cost_min: 60, cost_max: 90 } },
    { cost_min: 200, cost_max: 300, travel_to_next: null },
  ];

  it('splits the top of the range into Stops, transport and what is left', () => {
    expect(breakdown(stops, 1000)).toEqual({ stops: 420, transport: 90, left: 490, over: 0 });
    expect(breakdown(stops, 400)).toEqual({ stops: 420, transport: 90, left: 0, over: 110 });
    expect(breakdown(stops, null)).toEqual({ stops: 420, transport: 90, left: 0, over: 0 });
  });

  it('notes a Plan within 10% of the budget, and only then', () => {
    expect(closeToBudget(total(stops), 540, 'ZAR')).toBe('Close to your budget: about R30 left per person.');
    expect(closeToBudget(total(stops), 510, 'ZAR')).toBe('Right at your budget per person.');
    expect(closeToBudget(total(stops), 1000, 'ZAR')).toBeNull();
    expect(closeToBudget(total(stops), 400, 'ZAR')).toBeNull(); // over: the total turns red instead
    expect(closeToBudget(total(stops), null, 'ZAR')).toBeNull();
  });

  it('says where a cost comes from in plain words', () => {
    expect(basisLabel('fee_table')).toBe('the entry fee');
    expect(basisLabel('google_price_level')).toBe("Google's price level");
    expect(basisLabel('something_new')).toBe('something new');
  });
});
