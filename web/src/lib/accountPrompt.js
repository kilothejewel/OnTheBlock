// When to suggest an account without being asked (#126, redesign 2 Dec 2026).
//
// After the 3rd search or Plan (counted together), a signed-out visitor sees
// the sign-in sheet once, with "Continue as guest". Choosing that hides it for
// 7 days. Everything here is pure or touches only localStorage, so it's easy
// to test and safe when storage is unavailable.

export const SOFT_PROMPT_AFTER = 3;
export const SNOOZE_DAYS = 7;
const COUNT_KEY = 'otb_engagement';
const SNOOZE_KEY = 'otb_soft_prompt_snooze_until';

function read(key) {
  try {
    return localStorage.getItem(key);
  } catch {
    return null;
  }
}

function write(key, value) {
  try {
    localStorage.setItem(key, value);
  } catch {
    // storage unavailable: the prompt may show again next visit, which is fine
  }
}

/** Counts one search or Plan and returns the new total. */
export function countEngagement() {
  const next = (Number(read(COUNT_KEY)) || 0) + 1;
  write(COUNT_KEY, String(next));
  return next;
}

/** Hides the soft prompt for SNOOZE_DAYS from `now` (ms). */
export function snoozeSoftPrompt(now = Date.now()) {
  write(SNOOZE_KEY, String(now + SNOOZE_DAYS * 24 * 60 * 60 * 1000));
}

export function softPromptSnoozed(now = Date.now()) {
  return now < (Number(read(SNOOZE_KEY)) || 0);
}

/**
 * Whether to show the soft prompt now.
 * @param {{ count: number, signedIn: boolean, snoozed: boolean, shownThisVisit: boolean }} state
 */
export function shouldShowSoftPrompt({ count, signedIn, snoozed, shownThisVisit }) {
  return !signedIn && !snoozed && !shownThisVisit && count >= SOFT_PROMPT_AFTER;
}
