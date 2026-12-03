import { useEffect } from 'react';
import { Outlet, useLocation, useNavigate } from 'react-router';
import { LockKeyhole } from 'lucide-react';
import { EmptyState } from '../components/Feedback';
import { BottomNav, Footer, TopBar } from '../components/AppShell';
import { useAccountPrompt, useLibrary, useSession, useToast } from '../state/contexts';
import { useCityControl } from '../state/useCityControl';

// The tab a path belongs to: /history/12 is the History tab.
function tabOf(pathname) {
  return pathname.split('/')[1] || 'discover';
}

const GATES = {
  history: { title: 'Your plans live here', body: 'Create a free account to keep the plans you make in History.' },
  favorites: { title: 'Keep the places you love', body: 'Create a free account to save places to Favorites.' },
};

// Account screens (History, Favorites): signed-out visitors see what they'd
// get and a way to sign up, not a redirect (#126). After signing in, this same
// screen shows their things.
export function RequireAuth() {
  const { signedIn } = useSession();
  const { openSignIn } = useAccountPrompt();
  const location = useLocation();
  if (signedIn) return <Outlet />;
  const gate = GATES[tabOf(location.pathname)] || GATES.history;
  return (
    <EmptyState
      icon={LockKeyhole}
      title={gate.title}
      action={(
        <div className="gate__actions">
          <button type="button" className="btn btn--primary" onClick={() => openSignIn('register', gate.body)}>Create a free account</button>
          <button type="button" className="btn btn--ghost" onClick={() => openSignIn('login', gate.body)}>Sign in</button>
        </div>
      )}
    >
      {gate.body}
    </EmptyState>
  );
}

// The top bar, page and bottom nav around every screen except sign-in.
export default function Layout() {
  const { username, signedIn, signOut } = useSession();
  const { openSignIn } = useAccountPrompt();
  const { savedHotspots } = useLibrary();
  const { notify } = useToast();
  const location = useLocation();
  const navigate = useNavigate();
  const tab = tabOf(location.pathname);
  const cityControl = useCityControl();

  // Each new screen starts at the top, as the tabs did.
  useEffect(() => {
    window.scrollTo({ top: 0 });
  }, [location.pathname]);

  const handleLogout = () => {
    signOut();
    notify('Signed out.', 'info');
    navigate('/');
  };

  return (
    <div className="app">
      <a href="#main" className="sr-only">Skip to content</a>
      <TopBar
        activeTab={tab}
        onNavigate={(path) => navigate(path)}
        savedCount={savedHotspots.length}
        username={signedIn ? username : ''}
        onLogout={handleLogout}
        onLogin={() => openSignIn('login')}
        cityControl={cityControl}
      />
      <main id="main" className="page" key={tab}>
        <Outlet />
      </main>
      <Footer />
      <BottomNav activeTab={tab} onNavigate={(path) => navigate(path)} savedCount={savedHotspots.length} />
    </div>
  );
}
