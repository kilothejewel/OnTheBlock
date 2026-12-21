// The status lines the planner sends while it makes a Plan (app/services/planner.py), in order.
export const PLANNING_STEPS = [
  { starts: 'Finding', label: 'Find places you’d like' },
  { starts: 'Writing', label: 'Write your plan' },
  { starts: 'Checking', label: 'Check opening hours and your budget' },
];

/** Which step a status line belongs to, or -1 for any other status ("Understanding…"). */
export function planningStep(status: string | null): number {
  return status ? PLANNING_STEPS.findIndex((s) => status.startsWith(s.starts)) : -1;
}
