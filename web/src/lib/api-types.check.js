// Compile-time checks that the generated types match what the web relies on.
// Never imported at runtime; `npm run check:api` type-checks this file.

/** @type {import('./api').SavedStop} */
export const stop = {
  day: 1,
  time: '09:00 AM',
  activity: 'Breakfast',
  estimated_cost: 180,
  google_place_id: 'ChIJabc123def456',
  verified: true,
};

/** @type {import('./api').PlanToSave} */
export const plan = { plan_version_id: '0b6c7c55-1c1e-4c0f-9a51-6a1d3d0c5e2a', title: 'Sunday with Gran' };

/** @type {import('./api').PlanToSave} */
// @ts-expect-error: Stops are never sent when saving (#101)
export const planWithStops = { plan_version_id: 'x', items: [stop] };
