import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { Toast, WakingBanner } from '../components/Feedback';
import AuthSheet from '../components/AuthSheet';
import { apiFetch } from '../lib/api';
import { useServerWaking } from '../lib/useServerWaking';
import { cityBySlug, rememberCity, storedCity, useCities } from '../lib/cities';
import { PERIODS } from '../lib/places';
import { countEngagement, shouldShowSoftPrompt, snoozeSoftPrompt, softPromptSnoozed } from '../lib/accountPrompt';
import { AccountPromptContext, LibraryContext, PlanningContext, SessionContext, ToastContext, useAccountPrompt, useLibrary, useSession, useToast } from './contexts';
import { useAuthSubmit } from './useAuthSubmit';

function ToastProvider({ children }) {
  const waking = useServerWaking();
  const [notification, setNotification] = useState(null);
  const timer = useRef(null);

  const notify = useCallback((message, type = 'success') => {
    clearTimeout(timer.current);
    setNotification({ message, type });
    timer.current = setTimeout(() => setNotification(null), 4000);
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
      <Toast notification={notification} />
    </ToastContext.Provider>
  );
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

  const forgetGuest = useCallback(() => {
    storeGuestToken('');
    guestRef.current = '';
    setGuestToken('');
  }, []);

  const signIn = useCallback((token, username) => {
    try {
      localStorage.setItem('otb_token', token);
      localStorage.setItem('otb_username', username);
    } catch {
      // storage unavailable: signed in for this tab only
    }
    forgetGuest(); // the API claimed the guest when it was sent with the sign-up
    tokenRef.current = token;
    setSession({ token, username });
  }, [forgetGuest]);

  const signOut = useCallback(() => {
    try {
      localStorage.removeItem('otb_token');
      localStorage.removeItem('otb_username');
    } catch {
      // nothing stored
    }
    forgetGuest();
    tokenRef.current = '';
    setSession({ token: '', username: '' });
  }, [forgetGuest]);

  // One guest session per visitor; concurrent callers share the same request.
  const ensureGuest = useCallback(async () => {
    if (tokenRef.current) return tokenRef.current;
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
  }, []);

  // A request with the account token, or the guest token when there's no account.
  // A 401 on an account token means it expired, so sign out; on a guest token
  // (not "account_required", which asks for an account) the guest is gone.
  const send = useCallback(async (path, options, bearer) => {
    try {
      return await apiFetch(path, { ...options, token: bearer });
    } catch (err) {
      if (err.status === 401 && err.code !== 'account_required') {
        if (bearer && bearer === tokenRef.current) {
          signOut();
          notify('Your session has expired. Please sign in again.', 'warning');
        } else if (bearer) {
          forgetGuest();
        }
      }
      throw err;
    }
  }, [signOut, forgetGuest, notify]);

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
    signIn(result.jwt, result.name);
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
  const { token, api } = useSession();
  const { notify, reportError } = useToast();
  const [savedHotspots, setSavedHotspots] = useState([]);
  const [savedItineraries, setSavedItineraries] = useState([]);
  // The token the lists were loaded for; they're current when it matches.
  const [loadedFor, setLoadedFor] = useState(null);

  useEffect(() => {
    if (!token) return undefined;
    let cancelled = false;
    Promise.all([apiFetch('/hotspots/', { token }), apiFetch('/itineraries/', { token })])
      .then(([hotspots, itineraries]) => {
        if (cancelled) return;
        setSavedHotspots(hotspots);
        setSavedItineraries(itineraries);
        setLoadedFor(token);
      })
      .catch((err) => {
        if (cancelled) return;
        // A 401 here is handled by the next signed-in request.
        if (err.status !== 401) notify("Couldn't load your saved trips and places.", 'warning');
        setLoadedFor(token);
      });
    return () => { cancelled = true; };
  }, [token, notify]);

  const toggleSaveHotspot = useCallback(async (place) => {
    const isSaved = savedHotspots.some((h) => h.google_place_id === place.google_place_id);
    try {
      if (isSaved) {
        await api(`/hotspots/${encodeURIComponent(place.google_place_id)}`, { method: 'DELETE' });
        setSavedHotspots((prev) => prev.filter((h) => h.google_place_id !== place.google_place_id));
        notify('Removed from Favorites.', 'info');
      } else {
        const saved = await api('/hotspots/', { method: 'POST', body: place });
        setSavedHotspots((prev) => [...prev, saved]);
        notify(`Added ${place.name} to Favorites.`);
      }
    } catch (err) {
      reportError(err, isSaved ? "Couldn't remove that place." : "Couldn't save that place.");
    }
  }, [api, notify, reportError, savedHotspots]);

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
    loaded: signedIn && loadedFor === token,
    toggleSaveHotspot,
    addTrip,
    deleteTrip,
  }), [signedIn, savedHotspots, savedItineraries, loadedFor, token, toggleSaveHotspot, addTrip, deleteTrip]);
  return <LibraryContext.Provider value={value}>{children}</LibraryContext.Provider>;
}

function PlanningProvider({ children }) {
  const { token, api, actorApi } = useSession();
  const { requireAccount } = useAccountPrompt();
  const { addTrip } = useLibrary();
  const { notify, reportError } = useToast();

  // One city for the whole app. A remembered city that's no longer listed
  // (hidden, or removed) falls back to the first one, South Africa first.
  const cities = useCities();
  const [chosenCity, setCity] = useState(storedCity);
  const city = cities.length > 0 && !cityBySlug(cities, chosenCity) ? cities[0].slug : chosenCity;
  // Discover
  const [searchQuery, setSearchQuery] = useState('');
  const [places, setPlaces] = useState([]);
  const [searchLoading, setSearchLoading] = useState(false);
  // A failed search or Plan the user can retry: { message }, shown with a Retry button.
  const [searchError, setSearchError] = useState(null);
  const [planError, setPlanError] = useState(null);
  // Plan form and the unsaved Plan
  const [budget, setBudget] = useState(''); // nothing pre-picked: the user chooses
  const [duration, setDuration] = useState(1);
  const [preferences, setPreferences] = useState('');
  const [previewItinerary, setPreviewItinerary] = useState(null);
  const [generating, setGenerating] = useState(false);
  const [savingTrip, setSavingTrip] = useState(false);

  // Results and the unsaved Plan belong to the session they were made in.
  const [madeFor, setMadeFor] = useState(token);
  if (madeFor !== token) {
    setMadeFor(token);
    if (!token) {
      setPlaces([]);
      setPreviewItinerary(null);
    }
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
      setPlaces(await api(`/hotspots/recommend?query=${encodeURIComponent(q)}&city=${city}`));
    } catch (err) {
      if (err.retryable) setSearchError({ message: err.message || "Couldn't load places. Please try again." });
      else reportError(err, "Couldn't load places. Please try again.");
    } finally {
      setSearchLoading(false);
    }
  }, [api, city, reportError, searchQuery]);

  const generate = useCallback(async () => {
    const attempt = async () => {
      setGenerating(true);
      setPreviewItinerary(null);
      setPlanError(null);
      window.scrollTo({ top: 0 });
      try {
        // Guests can plan (#125): without an account this starts a guest session.
        /** @type {import('../lib/api').GeneratedPlan} */
        const itinerary = await actorApi('/itineraries/generate', {
          method: 'POST',
          body: { city, budget, duration_days: Number(duration), preferences },
        });
        setPreviewItinerary(itinerary);
      } catch (err) {
        if (err.code === 'account_required') {
          // A guest's 2nd Plan today: ask for an account, then plan without another tap.
          requireAccount(attempt, 'Create a free account for more Plans today.')();
        } else if (err.retryable) {
          setPlanError({ message: err.message || "Couldn't plan that day. Please try again." });
        } else {
          reportError(err, "Couldn't plan that day. Please try again.");
        }
      } finally {
        setGenerating(false);
      }
    };
    await attempt();
  }, [actorApi, budget, city, duration, preferences, reportError, requireAccount]);

  // Add one of the user's Saved places to the unsaved Plan.
  const addStop = useCallback((place, day, periodId) => {
    const period = PERIODS.find((p) => p.id === periodId) || PERIODS[1];
    setPreviewItinerary((prev) => prev && {
      ...prev,
      items: [
        ...prev.items,
        {
          day,
          time: period.time,
          activity: 'Favorite spot',
          location: place.name,
          address: place.address,
          google_place_id: place.google_place_id,
          latitude: place.latitude,
          longitude: place.longitude,
          price_level: place.price_level,
          verified: true,
          description: place.types ? `One of your Favorites (${place.types.replace(/_/g, ' ')}).` : 'One of your Favorites.',
        },
      ],
    });
    notify(`Added ${place.name} to Day ${day}.`);
  }, [notify]);

  // Saves the unsaved Plan to Trips; resolves to the saved Trip, or null.
  const savePlan = useCallback(async () => {
    if (!previewItinerary || savingTrip) return null;
    setSavingTrip(true);
    try {
      /** @type {import('../lib/api').SavedPlan} */
      const saved = await api('/itineraries/', { method: 'POST', body: previewItinerary });
      addTrip(saved);
      setPreviewItinerary(null);
      notify('Saved to History.');
      return saved;
    } catch (err) {
      reportError(err, "Couldn't save this plan. Please try again.");
      return null;
    } finally {
      setSavingTrip(false);
    }
  }, [addTrip, api, notify, previewItinerary, reportError, savingTrip]);

  const value = useMemo(() => ({
    city, changeCity,
    searchQuery, setSearchQuery, places, searchLoading, search, searchError,
    budget, setBudget, duration, setDuration, preferences, setPreferences,
    previewItinerary, clearPreview: () => setPreviewItinerary(null),
    generating, generate, addStop, savingTrip, savePlan, planError,
  }), [
    city, changeCity, searchQuery, places, searchLoading, search, searchError, budget, duration, preferences,
    previewItinerary, generating, generate, addStop, savingTrip, savePlan, planError,
  ]);
  return <PlanningContext.Provider value={value}>{children}</PlanningContext.Provider>;
}

// Every provider, in the order they depend on each other.
export function AppProviders({ initialSession, children }) {
  return (
    <ToastProvider>
      <SessionProvider initialSession={initialSession}>
        <AccountPromptProvider>
          <LibraryProvider>
            <PlanningProvider>{children}</PlanningProvider>
          </LibraryProvider>
        </AccountPromptProvider>
      </SessionProvider>
    </ToastProvider>
  );
}
