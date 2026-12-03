import { useEffect, useState } from 'react';
import { Link, Navigate, useNavigate, useParams } from 'react-router';
import { MapPinOff } from 'lucide-react';
import DiscoverView from '../components/DiscoverView';
import { EmptyState, RetryPanel } from '../components/Feedback';
import { GeneratingState, PlannerForm } from '../components/PlannerView';
import TripView from '../components/TripView';
import { SavedView, TripsView } from '../components/CollectionViews';
import { cityBySlug, useCities } from '../lib/cities';
import { useAccountPrompt, useLibrary, usePlanning, useSession } from '../state/contexts';
import { useRequireSignIn } from '../state/useRequireSignIn';

export function DiscoverPage() {
  const planning = usePlanning();
  const { savedHotspots, toggleSaveHotspot } = useLibrary();
  const requireSignIn = useRequireSignIn();
  const { noteEngagement } = useAccountPrompt();
  // Discover's search asks Google, so it needs an account until #128 moves it to our own places list.
  const searchNow = (query) => {
    noteEngagement();
    requireSignIn((q) => planning.search(q), 'Create a free account to search places.')(query);
  };
  return (
    <DiscoverView
      city={planning.city}
      searchQuery={planning.searchQuery}
      setSearchQuery={planning.setSearchQuery}
      onSearch={(e) => { if (e) e.preventDefault(); searchNow(); }}
      onPickCategory={(category) => { planning.setSearchQuery(category); searchNow(category); }}
      searchLoading={planning.searchLoading}
      searchError={planning.searchError}
      onRetry={() => planning.search()}
      places={planning.places}
      savedHotspots={savedHotspots}
      onToggleSave={requireSignIn(toggleSaveHotspot, 'Create a free account to keep places in Favorites.')}
    />
  );
}

export function PlanPage() {
  const planning = usePlanning();
  const cities = useCities();
  const { savedHotspots } = useLibrary();
  const requireSignIn = useRequireSignIn();
  const { noteEngagement } = useAccountPrompt();
  const navigate = useNavigate();

  // /plan/{city} (#89): choosing a city in the search box opens a new Plan there.
  const { city: cityParam } = useParams();
  const { city, changeCity, clearPreview } = planning;
  const known = cityParam ? cityBySlug(cities, cityParam) : null;
  useEffect(() => {
    if (known && known.slug !== city) {
      changeCity(known.slug);
      clearPreview();
    }
  }, [known, city, changeCity, clearPreview]);

  if (cityParam && cities.length > 0 && !known) return <Navigate to="/plan" replace />;

  if (planning.generating) {
    return <GeneratingState destination={cityBySlug(cities, planning.city)?.name} duration={planning.duration} />;
  }
  if (planning.previewItinerary) {
    return (
      <TripView
        key={planning.previewItinerary.title}
        itinerary={planning.previewItinerary}
        mode="preview"
        savedHotspots={savedHotspots}
        busy={planning.generating || planning.savingTrip}
        onSave={requireSignIn(async () => {
          const saved = await planning.savePlan();
          if (saved) navigate(`/history/${saved.id}`);
        }, 'Create a free account to save this plan to History.')}
        onRegenerate={() => planning.generate()}
        onEditRequest={() => { planning.clearPreview(); window.scrollTo({ top: 0 }); }}
        onAddStop={planning.addStop}
      />
    );
  }
  return (
    <>
      {planning.planError && (
        <RetryPanel message={planning.planError.message} onRetry={() => planning.generate()} busy={planning.generating} />
      )}
      <Link className="chat-promo" to={`/chat/${planning.city}`}>
        New: plan by chatting. Tell us your budget and what you're into →
      </Link>
      <PlannerForm
      budget={planning.budget} setBudget={planning.setBudget}
      duration={planning.duration} setDuration={planning.setDuration}
      preferences={planning.preferences} setPreferences={planning.setPreferences}
      onSubmit={(e) => { if (e) e.preventDefault(); noteEngagement(); planning.generate(); }}
      generating={planning.generating}
      />
    </>
  );
}

export function TripsPage() {
  const { savedItineraries } = useLibrary();
  const navigate = useNavigate();
  return (
    <TripsView
      trips={savedItineraries}
      onOpen={(trip) => navigate(`/history/${trip.id}`)}
      onPlan={() => navigate('/plan')}
    />
  );
}

function TripNotFound() {
  return (
    <EmptyState icon={MapPinOff} title="Plan not found" action={<Link className="btn btn--primary" to="/history">Back to History</Link>}>
      This Plan doesn't exist, or it belongs to another account.
    </EmptyState>
  );
}

// /history/:id, opened from History or straight from a link.
export function TripPage() {
  const { id } = useParams();
  const { api } = useSession();
  const { savedItineraries, loaded, deleteTrip } = useLibrary();
  const navigate = useNavigate();
  const tripId = /^\d+$/.test(id || '') ? Number(id) : null;
  const known = savedItineraries.find((t) => t.id === tripId);
  // A Trip that isn't in the loaded list yet: { id, trip } once fetched (trip null if not found).
  const [fetched, setFetched] = useState(null);

  useEffect(() => {
    if (tripId === null || known || !loaded) return undefined;
    let cancelled = false;
    api(`/itineraries/${tripId}`)
      .then((trip) => { if (!cancelled) setFetched({ id: tripId, trip }); })
      .catch(() => { if (!cancelled) setFetched({ id: tripId, trip: null }); });
    return () => { cancelled = true; };
  }, [api, known, loaded, tripId]);

  if (tripId === null) return <TripNotFound />;
  const trip = known || (fetched?.id === tripId ? fetched.trip : undefined);
  if (trip === null) return <TripNotFound />;
  if (trip === undefined) return <p className="muted" role="status">Loading your Plan…</p>;

  return (
    <TripView
      key={trip.id}
      itinerary={trip}
      mode="saved"
      onBack={() => navigate('/history')}
      onDelete={async (tripToDelete) => {
        if (await deleteTrip(tripToDelete)) navigate('/history', { replace: true });
      }}
    />
  );
}

export function SavedPage() {
  const { savedHotspots, toggleSaveHotspot } = useLibrary();
  const navigate = useNavigate();
  return <SavedView places={savedHotspots} onToggleSave={toggleSaveHotspot} onDiscover={() => navigate('/discover')} />;
}

export function NotFoundPage() {
  return (
    <EmptyState icon={MapPinOff} title="Page not found" action={<Link className="btn btn--primary" to="/discover">Go to Discover</Link>}>
      There's nothing at this address.
    </EmptyState>
  );
}
