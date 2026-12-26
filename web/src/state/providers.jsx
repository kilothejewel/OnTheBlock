import { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from 'react';
import { Toast, WakingBanner } from '../components/Feedback';
import AuthSheet from '../components/AuthSheet';
import { ApiError, apiFetch } from '../lib/api';
import { SESSION_KEYS, clearStoredSession, expiresWithin, storeSession, storedAccessToken, storedRefreshToken } from '../lib/session';
import { useServerWaking } from '../lib/useServerWaking';
import { cityBySlug, rememberCity, storedCity, useCities } from '../lib/cities';
import { countEngagement, shouldShowSoftPrompt, snoozeSoftPrompt, softPromptSnoozed } from '../lib/accountPrompt';
import { LOOKS, applyLook, isNight, storeLook, storePlanMode, storedLook, storedPlanMode } from '../lib/look';
import { AccountPromptContext, LibraryContext, LookContext, PlanningContext, SessionContext, ToastContext, useSession, useToast } from './contexts';
import { useAuthSubmit } from './useAuthSubmit';
import { favouriteKey, isSameFavourite, withNames } from './favourites';

function ToastProvider({ children }) {
  const waking = useServerWaking();
  const [notification, setNotification] = useState(null);
  const timer = useRef(null);

  // action: an optional { label, onClick } button, e.g. Undo; such a toast stays a little longer.
  const notify = useCallback((message, type = 'success', action = null) => {
    clearTimeout(timer.current);
    setNotification({ message, type, action });
    timer.current = setTimeout(() => setNotification(null), action ? 7000 : 4000);
  }, []);
  const dismiss = useCallback(() => {
    clearTimeout(timer.current);
    setNotification(null);
  }, []);

  // A failed request. 401s are handled by the session (it signs out), and
  // 5xx details are server internals, so those get the friendly fallback.
  const reportError = useCallback((err, fallback) => {
    if (err.status === 401) return;
    notify(err.status >= 500 ? fallback : (err.message || fallback), 'error');
  }, [notify]);

  const value = useMemo(() => ({ notify, reportError }), [notify, reportError]);
  return (
    <ToastContext.Provider value={value}>
      <WakingBanner show={waking} />
      {children}
      <Toast notification={notification} onDismiss={dismiss} />
    </ToastContext.Provider>
  );
}

// Day or Night look. Applied before the first paint, so a Night out never flashes the day look.
function LookProvider({ children }) {
  const [look, setLook] = useState(storedLook);
  const [planMode, setMode] = useState(storedPlanMode);
  const night = isNight(look, planMode);
  useLayoutEffect(() => applyLook(night), [night]);

  const setPlanMode = useCallback((mode) => {
    storePlanMode(mode);
    setMode(mode);
  }, []);
  const cycleLook = useCallback(() => {
    const next = LOOKS[(LOOKS.indexOf(look) + 1) % LOOKS.length];
    storeLook(next);
    setLook(next);
  }, [look]);

  const value = useMemo(() => ({ look, night, cycleLook, setPlanMode }), [look, night, cycleLook, setPlanMode]);
  return <LookContext.Provider value={value}>{children}</LookContext.Provider>;
}

const GUEST_KEY = 'otb_guest_token';

function storedGuestToken() {
  try {
    const token = localStorage.getItem(GUEST_KEY) || '';
    return token.split('.').length === 3 ? token : '';
  } catch {
    return '';
  }
}

function storeGuestToken(token) {
  try {
    if (token) localStorage.setItem(GUEST_KEY, token);
    else localStorage.removeItem(GUEST_KEY);
  } catch {
    // storage unavailable: a guest for this tab only
  }
}

// The account token, or a guest token (#125): visitors use the planner before
// they have an account. The guest session starts the first time something needs
// it, and the visitor never sees the word "guest" unless they choose it.
function SessionProvider({ initialSession, children }) {
  const { notify } = useToast();
  const [session, setSession] = useState(initialSession);
  const [guestToken, setGuestToken] = useState(storedGuestToken);
  const guestRequest = useRef(null);
  // The tokens requests use, read at send time: an action kept from before a
  // sign-in (requireAccount) must send the new account token, not the old one.
  const tokenRef = useRef(initialSession.token);
  const guestRef = useRef(guestToken);

  const refreshRef = useRef(storedRefreshToken());
  const refreshing = useRef(null);

  const forgetGuest = useCallback(() => {
    storeGuestToken('');
    guestRef.current = '';
    setGuestToken('');
  }, []);

  const signIn = useCallback((token, username, refreshToken = '') => {
    storeSession({ token, username, refreshToken });
    forgetGuest(); // the API claimed the guest when it was sent with the sign-up
    tokenRef.current = token;
    refreshRef.current = refreshToken;
    setSession({ token, username });
  }, [forgetGuest]);

  // Signing out here signs the refresh family out on the server too (#50);
  // `everywhere` is false when another tab already did it.
  const signOut = useCallback((everywhere = true) => {
    const spent = refreshRef.current;
    if (everywhere && spent) apiFetch('/auth/logout', { method: 'POST', body: { refresh_token: spent } }).catch(() => {});
    clearStoredSession();
    forgetGuest();
    tokenRef.current = '';
    refreshRef.current = '';
    setSession({ token: '', username: '' });
  }, [forgetGuest]);

  const expired = useCallback(() => {
    signOut(false);
    notify('Your session has expired. Please sign in again.', 'warning');
  }, [signOut, notify]);

  // A new access token from the refresh token (#50). One refresh at a time per
  // tab; if another tab already refreshed, its stored pair is used instead.
  // Only a 401 from /auth/refresh signs out: a network error or a sleeping
  // server keeps the session.
  const refresh = useCallback(() => {
    if (refreshing.current) return refreshing.current;
    refreshing.current = (async () => {
      const stored = storedAccessToken();
      if (stored && stored !== tokenRef.current && !expiresWithin(stored, 30)) {
        refreshRef.current = storedRefreshToken();
        tokenRef.current = stored;
        setSession((s) => ({ ...s, token: stored }));
        return stored;
      }
      if (!refreshRef.current) {
        expired();
        throw new ApiError('Your session has expired. Please sign in again.', 401);
      }
      try {
        const pair = await apiFetch('/auth/refresh', { method: 'POST', body: { refresh_token: refreshRef.current } });
        storeSession({ token: pair.access_token, refreshToken: pair.refresh_token });
        tokenRef.current = pair.access_token;
        refreshRef.current = pair.refresh_token;
        setSession((s) => ({ ...s, token: pair.access_token }));
        return pair.access_token;
      } catch (err) {
        if (err.status === 401) expired();
        throw err;
      }
    })().finally(() => { refreshing.current = null; });
    return refreshing.current;
  }, [expired]);

  // The account token, refreshed first when it's about to run out; a refresh
  // that can't reach the server leaves the old one to try.
  const freshToken = useCallback(async () => {
    const token = tokenRef.current;
    if (!token || !refreshRef.current || !expiresWithin(token, 60)) return token;
    try {
      return await refresh();
    } catch (err) {
      if (err.status === 401) throw err;
      return tokenRef.current;
    }
  }, [refresh]);

  // Another tab signed in, refreshed or signed out: follow it.
  useEffect(() => {
    const onStorage = (e) => {
      if (e.key !== SESSION_KEYS.TOKEN && e.key !== SESSION_KEYS.REFRESH) return;
      const stored = storedAccessToken();
      if (!stored && tokenRef.current) {
        signOut(false);
      } else if (stored && stored !== tokenRef.current) {
        tokenRef.current = stored;
        refreshRef.current = storedRefreshToken();
        setSession({ token: stored, username: localStorage.getItem(SESSION_KEYS.USERNAME) || '' });
      }
    };
    window.addEventListener('storage', onStorage);
    return () => window.removeEventListener('storage', onStorage);
  }, [signOut]);

  // One guest session per visitor; concurrent callers share the same request.
  const ensureGuest = useCallback(async () => {
    if (tokenRef.current) return freshToken();
    if (guestRef.current) return guestRef.current;
    if (!guestRequest.current) {
      guestRequest.current = apiFetch('/auth/guest', { method: 'POST', body: {} })
        .then(({ access_token: jwt }) => {
          storeGuestToken(jwt);
          guestRef.current = jwt;
          setGuestToken(jwt);
          return jwt;
        })
        .finally(() => { guestRequest.current = null; });
    }
    return guestRequest.current;
  }, [freshToken]);

  // A request with the account token, or the guest token when there's no account.
  // A 401 on an account token: refresh once and try again (#50), signing out
  // only when the refresh is refused. On a guest token (not "account_required",
  // which asks for an account) the guest is gone.
  const send = useCallback(async (path, options, bearer) => {
    const account = Boolean(bearer) && bearer === tokenRef.current;
    const token = account ? await freshToken() : bearer;
    try {
      return await apiFetch(path, { ...options, token });
    } catch (err) {
      if (err.status !== 401 || err.code === 'account_required') throw err;
      if (account) {
        if (!refreshRef.current) {
          expired();
          throw err;
        }
        return apiFetch(path, { ...options, token: await refresh() });
      }
      if (bearer) forgetGuest();
      throw err;
    }
  }, [freshToken, refresh, expired, forgetGuest]);

  const api = useCallback((path, options = {}) => send(path, options, tokenRef.current || guestRef.current), [send]);
  const actorApi = useCallback(async (path, options = {}) => send(path, options, await ensureGuest()), [send, ensureGuest]);

  const value = useMemo(
    () => ({ ...session, signedIn: Boolean(session.token), guestToken, signIn, signOut, api, actorApi, ensureGuest }),
    [session, guestToken, signIn, signOut, api, actorApi, ensureGuest],
  );
  return <SessionContext.Provider value={value}>{children}</SessionContext.Provider>;
}

// The sign-in sheet and what to do after signing in (#126). requireAccount(action,
// reason) runs `action` straight away for an account; otherwise it keeps the
// action, opens the sheet with the reason, and runs it once after sign-up or
// sign-in, so "Save" doesn't need tapping twice. Closing the sheet drops the
// action and leaves the page as it was.
function AccountPromptProvider({ children }) {
  const { signedIn, signIn, guestToken, ensureGuest } = useSession();
  const { notify, reportError } = useToast();
  const auth = useAuthSubmit();
  const [sheet, setSheet] = useState(null); // { kind, reason, mode }
  const pending = useRef(null);
  const softShown = useRef(false);

  const close = useCallback(() => {
    pending.current = null;
    auth.setError('');
    setSheet(null);
  }, [auth]);

  const openSignIn = useCallback((mode = 'login', reason = 'Sign in to see your plans and favorite places.') => {
    setSheet({ kind: 'action', reason, mode });
  }, []);

  const requireAccount = useCallback((action, reason = 'Create a free account to save this.') => (...args) => {
    if (signedIn) return action(...args);
    pending.current = () => action(...args);
    setSheet({ kind: 'action', reason, mode: 'register' });
    return undefined;
  }, [signedIn]);

  const noteEngagement = useCallback(() => {
    const count = countEngagement();
    if (shouldShowSoftPrompt({ count, signedIn, snoozed: softPromptSnoozed(), shownThisVisit: softShown.current })) {
      softShown.current = true;
      setSheet((current) => current || { kind: 'soft', reason: '', mode: 'register' });
    }
  }, [signedIn]);

  const submit = useCallback(async (mode) => {
    const result = await auth.submit(mode, guestToken);
    if (!result) return;
    const action = pending.current;
    pending.current = null;
    setSheet(null);
    auth.setForm((f) => ({ ...f, password: '' }));
    signIn(result.jwt, result.name, result.refresh);
    notify(mode === 'register' ? `Welcome to On the Block, ${result.name}!` : `Welcome back, ${result.name}!`, 'success');
    if (action) {
      // After the new token is in place: the action's request uses the account.
      setTimeout(async () => {
        try {
          await action();
        } catch (err) {
          reportError(err, "Couldn't finish that. Please try again.");
        }
      }, 0);
    }
  }, [auth, guestToken, signIn, notify, reportError]);

  const continueAsGuest = useCallback(async () => {
    snoozeSoftPrompt();
    setSheet(null);
    try {
      await ensureGuest();
    } catch {
      // the next action that needs it will try again
    }
  }, [ensureGuest]);

  const value = useMemo(() => ({ requireAccount, openSignIn, noteEngagement }), [requireAccount, openSignIn, noteEngagement]);
  return (
    <AccountPromptContext.Provider value={value}>
      {children}
      {sheet && (
        <AuthSheet
          kind={sheet.kind}
          reason={sheet.reason}
          initialMode={sheet.mode}
          auth={auth}
          onSubmit={submit}
          onClose={close}
          onContinueAsGuest={continueAsGuest}
        />
      )}
    </AccountPromptContext.Provider>
  );
}

function LibraryProvider({ children }) {
  const { token, username, api } = useSession();
  const { notify, reportError } = useToast();
  const [savedHotspots, setSavedHotspots] = useState([]);
  const [savedItineraries, setSavedItineraries] = useState([]);
  // Who the lists were loaded for: an account, not a token, which a refresh
  // replaces every 15 minutes (#50) without anything to reload.
  const account = token ? `account:${username}` : '';
  const [loadedFor, setLoadedFor] = useState(null);

  useEffect(() => {
    if (!account) return undefined;
    let cancelled = false;
    Promise.all([api('/me/favourites').then((favs) => withNames(favs, api)), api('/itineraries/')])
      .then(([favourites, itineraries]) => {
        if (cancelled) return;
        setSavedHotspots(favourites);
        setSavedItineraries(itineraries);
        setLoadedFor(account);
      })
      .catch((err) => {
        if (cancelled) return;
        // A refused session has already signed out.
        if (err.status !== 401) notify("Couldn't load your saved trips and places.", 'warning');
        setLoadedFor(account);
      });
    return () => { cancelled = true; };
  }, [account, api, notify]);

  // Favorites (#30) are keyed on our catalogue place, else the Google or Demo place ID.
  const addFavourite = useCallback(async (place, keep = {}) => {
    let added = await api('/me/favourites', { method: 'POST', body: { place_id: place.place_id ?? null, google_place_id: place.google_place_id ?? null } });
    if (keep.note || keep.visited) {
      added = await api(`/me/favourites/${encodeURIComponent(favouriteKey(added))}`, { method: 'PATCH', body: { note: keep.note ?? null, visited: Boolean(keep.visited) } });
    }
    // Keep a name we filled in from the details endpoint (an unmatched place has none of its own).
    const shown = { ...added, name: added.name || place.name, address: added.address || place.address };
    setSavedHotspots((prev) => [shown, ...prev.filter((h) => h.id !== shown.id)]);
    return shown;
  }, [api]);

  // Removing asks nothing; the toast offers Undo, which brings back the note and Been here too (#175).
  const toggleSaveHotspot = useCallback(async (place) => {
    const saved = savedHotspots.find((h) => isSameFavourite(h, place));
    try {
      if (saved) {
        await api(`/me/favourites/${encodeURIComponent(favouriteKey(saved))}`, { method: 'DELETE' });
        setSavedHotspots((prev) => prev.filter((h) => h !== saved));
        const undo = () => addFavourite(saved, saved).catch((err) => reportError(err, "Couldn't put that place back."));
        notify(`Removed ${saved.name || 'that place'} from Favorites.`, 'info', { label: 'Undo', onClick: undo });
      } else {
        await addFavourite(place);
        notify(`Added ${place.name} to Favorites.`);
      }
    } catch (err) {
      reportError(err, saved ? "Couldn't remove that place." : "Couldn't save that place.");
    }
  }, [api, notify, reportError, savedHotspots, addFavourite]);

  // A private note or Been here; shown straight away, put back if the save fails.
  const updateFavourite = useCallback(async (fav, changes) => {
    setSavedHotspots((prev) => prev.map((h) => (h.id === fav.id ? { ...h, ...changes } : h)));
    try {
      const updated = await api(`/me/favourites/${encodeURIComponent(favouriteKey(fav))}`, { method: 'PATCH', body: changes });
      setSavedHotspots((prev) => prev.map((h) => (h.id === fav.id ? { ...h, note: updated.note, visited: updated.visited } : h)));
      return true;
    } catch (err) {
      setSavedHotspots((prev) => prev.map((h) => (h.id === fav.id ? { ...h, note: fav.note, visited: fav.visited } : h)));
      reportError(err, "Couldn't save that change.");
      return false;
    }
  }, [api, reportError]);

  const addTrip = useCallback((trip) => setSavedItineraries((prev) => [trip, ...prev.filter((t) => t.id !== trip.id)]), []);

  const deleteTrip = useCallback(async (id) => {
    try {
      await api(`/itineraries/${id}`, { method: 'DELETE' });
      setSavedItineraries((prev) => prev.filter((i) => i.id !== id));
      notify('Plan deleted.', 'info');
      return true;
    } catch (err) {
      reportError(err, "Couldn't delete this trip. Please try again.");
      return false;
    }
  }, [api, notify, reportError]);

  const signedIn = Boolean(token);
  const value = useMemo(() => ({
    // Nothing is shown from a previous session once signed out.
    savedHotspots: signedIn ? savedHotspots : [],
    savedItineraries: signedIn ? savedItineraries : [],
    loaded: signedIn && loadedFor === account,
    toggleSaveHotspot,
    updateFavourite,
    addTrip,
    deleteTrip,
  }), [signedIn, savedHotspots, savedItineraries, loadedFor, account, toggleSaveHotspot, updateFavourite, addTrip, deleteTrip]);
  return <LibraryContext.Provider value={value}>{children}</LibraryContext.Provider>;
}

// The city the whole app is in, and Discover's search. Plans are made in the
// chat (chat/, #103); the old form planner is gone (#118).
function PlanningProvider({ children }) {
  const { token, actorApi } = useSession();
  const { reportError } = useToast();

  // One city for the whole app. A remembered city that's no longer listed
  // (hidden, or removed) falls back to the first one, South Africa first.
  const cities = useCities();
  const [chosenCity, setCity] = useState(storedCity);
  const city = cities.length > 0 && !cityBySlug(cities, chosenCity) ? cities[0].slug : chosenCity;
  // Discover
  const [searchQuery, setSearchQuery] = useState('');
  const [places, setPlaces] = useState([]);
  const [searchLoading, setSearchLoading] = useState(false);
  // A failed search the user can retry: { message }, shown with a Retry button.
  const [searchError, setSearchError] = useState(null);

  // Results belong to the session they were found in.
  const [madeFor, setMadeFor] = useState(token);
  if (madeFor !== token) {
    setMadeFor(token);
    if (!token) setPlaces([]);
  }

  // Switching city clears results from the old one.
  const changeCity = useCallback((slug) => {
    if (slug === city) return;
    setCity(slug);
    setPlaces([]);
    rememberCity(slug);
  }, [city]);

  // query: a category chip passes its own words, so it doesn't wait for the
  // state update; the form and Retry use what's in the search box.
  const search = useCallback(async (query = searchQuery) => {
    const q = typeof query === 'string' ? query.trim() : searchQuery.trim();
    if (!q) return;
    setSearchLoading(true);
    setSearchError(null);
    try {
      // Our own places catalogue (#128): no Google call, so guests can search too.
      setPlaces(await actorApi(`/discover?q=${encodeURIComponent(q)}&city=${city}`));
    } catch (err) {
      if (err.retryable) setSearchError({ message: err.message || "Couldn't load places. Please try again." });
      else reportError(err, "Couldn't load places. Please try again.");
    } finally {
      setSearchLoading(false);
    }
  }, [actorApi, city, reportError, searchQuery]);

  // Back to the Discover feed: the search and its results go.
  const clearSearch = useCallback(() => {
    setSearchQuery('');
    setPlaces([]);
    setSearchError(null);
  }, []);

  const value = useMemo(() => ({
    city, changeCity,
    searchQuery, setSearchQuery, places, searchLoading, search, searchError, clearSearch,
  }), [city, changeCity, searchQuery, places, searchLoading, search, searchError, clearSearch]);
  return <PlanningContext.Provider value={value}>{children}</PlanningContext.Provider>;
}

// Every provider, in the order they depend on each other.
export function AppProviders({ initialSession, children }) {
  return (
    <LookProvider>
      <ToastProvider>
        <SessionProvider initialSession={initialSession}>
          <AccountPromptProvider>
            <LibraryProvider>
              <PlanningProvider>{children}</PlanningProvider>
            </LibraryProvider>
          </AccountPromptProvider>
        </SessionProvider>
      </ToastProvider>
    </LookProvider>
  );
}
