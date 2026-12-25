// The app's two looks: Day (red and blush) and Night (night glow).
// On "auto" the look follows the Plan: a Night out turns the app dark.

export const LOOKS = ['auto', 'day', 'night'];

const LOOK_KEY = 'otb_look';
const MODE_KEY = 'otb_plan_mode';

function read(key) {
  try {
    return localStorage.getItem(key);
  } catch {
    return null;
  }
}

function write(key, value) {
  try {
    if (value) localStorage.setItem(key, value);
    else localStorage.removeItem(key);
  } catch {
    // storage unavailable: the choice lasts for this tab only
  }
}

export function storedLook() {
  const look = read(LOOK_KEY);
  return LOOKS.includes(look) ? look : 'auto';
}

export const storeLook = (look) => write(LOOK_KEY, look === 'auto' ? null : look);

// The Mode of the Plan being made, kept so a refresh opens in the right look.
export const storedPlanMode = () => read(MODE_KEY);
export const storePlanMode = (mode) => write(MODE_KEY, mode);

export function isNight(look, planMode) {
  return look === 'night' || (look === 'auto' && planMode === 'night');
}

const THEME_COLOR = { day: '#e8707b', night: '#0c0a0b' };

export function applyLook(night) {
  const root = document.documentElement;
  if (night) root.dataset.theme = 'dark';
  else delete root.dataset.theme;
  document.querySelector('meta[name="theme-color"]')?.setAttribute('content', night ? THEME_COLOR.night : THEME_COLOR.day);
}
