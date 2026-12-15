// The login saved on this device. Only a real JWT (three dot-separated parts)
// counts; anything else, such as the old demo login's "mock_token_guest", is
// cleared so the visitor starts signed out instead of with a dead session.
//
// An account keeps a 15-minute access token and a refresh token (#50), both in
// localStorage: the web and the API are on different sites, so an HttpOnly
// cookie would be third-party and Safari blocks it (revisit with #75).

const TOKEN = 'otb_token';
const USERNAME = 'otb_username';
const REFRESH = 'otb_refresh_token';

export function loadStoredSession() {
  try {
    const token = localStorage.getItem(TOKEN) || '';
    if (token.split('.').length === 3) {
      return { token, username: localStorage.getItem(USERNAME) || '' };
    }
    clearStoredSession();
  } catch {
    // storage unavailable (private mode): start signed out
  }
  return { token: '', username: '' };
}

export function storedRefreshToken() {
  try {
    return localStorage.getItem(REFRESH) || '';
  } catch {
    return '';
  }
}

export function storedAccessToken() {
  try {
    return localStorage.getItem(TOKEN) || '';
  } catch {
    return '';
  }
}

export function storeSession({ token, username, refreshToken }) {
  try {
    localStorage.setItem(TOKEN, token);
    if (username !== undefined) localStorage.setItem(USERNAME, username);
    if (refreshToken) localStorage.setItem(REFRESH, refreshToken);
    else if (refreshToken === '') localStorage.removeItem(REFRESH);
  } catch {
    // storage unavailable: signed in for this tab only
  }
}

export function clearStoredSession() {
  try {
    localStorage.removeItem(TOKEN);
    localStorage.removeItem(USERNAME);
    localStorage.removeItem(REFRESH);
  } catch {
    // nothing stored
  }
}

/** Whether a JWT runs out within `seconds` (or can't be read). */
export function expiresWithin(token, seconds = 60) {
  try {
    const part = token.split('.')[1].replace(/-/g, '+').replace(/_/g, '/');
    const { exp } = JSON.parse(atob(part.padEnd(part.length + ((4 - (part.length % 4)) % 4), '=')));
    return typeof exp !== 'number' || exp * 1000 - Date.now() < seconds * 1000;
  } catch {
    return true;
  }
}

export const SESSION_KEYS = { TOKEN, USERNAME, REFRESH };
