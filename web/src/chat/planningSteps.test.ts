import { expect, it } from 'vitest';
import { planningStep } from './planningSteps';

it('matches the planner’s status lines to a step, and leaves the others alone', () => {
  expect(planningStep('Finding nature spots in Cape Town…')).toBe(0);
  expect(planningStep('Writing your plan…')).toBe(1);
  expect(planningStep('Checking opening hours and your budget…')).toBe(2);
  expect(planningStep('Understanding…')).toBe(-1);
  expect(planningStep('Changing your plan…')).toBe(-1);
  expect(planningStep(null)).toBe(-1);
});
