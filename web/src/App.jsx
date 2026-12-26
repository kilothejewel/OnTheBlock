import { Navigate, Route, Routes, useParams } from 'react-router';
import { loadStoredSession } from './lib/session';
import { AppProviders } from './state/providers';
import AuthPage from './pages/AuthPage';
import Layout, { RequireAuth } from './pages/Layout';
import { DiscoverPage, NotFoundPage, SavedPage, TripPage } from './pages/Pages';
import { ChatHistoryPage, HistoryPage } from './pages/HistoryPage';
import ChatPage from './chat/ChatPage';
import DeleteAccountPage from './pages/DeleteAccountPage';
import AdminPage from './pages/AdminPage';
import PlacePage from './pages/PlacePage';

// Every screen has a URL. / opens on the planner, and Discover and the planner
// are open to everyone (no login wall, #126); the account screens (History,
// Favorites) offer a free account to visitors without one.
// The old /trips, /saved and /chat addresses redirect, so saved links keep working.
// Each screen's state lives in state/providers.jsx, not here.
function OldTripLink() {
  const { id } = useParams();
  return <Navigate to={`/history/${id}`} replace />;
}

// The chat planner lived at /chat until it became the Plan tab (#118).
function OldChatLink() {
  const { city } = useParams();
  return <Navigate to={city ? `/plan/${city}` : '/plan'} replace />;
}

export function AppRoutes() {
  return (
    <Routes>
      <Route path="/login" element={<AuthPage mode="login" />} />
      <Route path="/signup" element={<AuthPage mode="register" />} />
      <Route element={<Layout />}>
        <Route index element={<Navigate to="/plan" replace />} />
        <Route path="discover" element={<DiscoverPage />} />
        <Route path="places/:key" element={<PlacePage />} />
        <Route path="account/delete" element={<DeleteAccountPage />} />
        {/* Staff only (#177); everyone else gets the not-found page. The server checks every /admin route. */}
        <Route path="admin" element={<AdminPage />} />
        <Route path="admin/:section" element={<AdminPage />} />
        {/* The chat planner is the Plan tab (#103, #118); each city keeps its own chat. */}
        <Route path="plan" element={<ChatPage />} />
        <Route path="plan/:city" element={<ChatPage />} />
        <Route path="chat" element={<OldChatLink />} />
        <Route path="chat/:city" element={<OldChatLink />} />
        {/* History lists guests' chats too (#174); a saved Plan (/history/:id) is an account's. */}
        <Route path="history" element={<HistoryPage />} />
        <Route path="history/chat/:chatId" element={<ChatHistoryPage />} />
        <Route element={<RequireAuth />}>
          <Route path="history/:id" element={<TripPage />} />
          <Route path="favorites" element={<SavedPage />} />
        </Route>
        <Route path="trips" element={<Navigate to="/history" replace />} />
        <Route path="trips/:id" element={<OldTripLink />} />
        <Route path="saved" element={<Navigate to="/favorites" replace />} />
        <Route path="*" element={<NotFoundPage />} />
      </Route>
    </Routes>
  );
}

export default function App({ initialSession = loadStoredSession() }) {
  return (
    <AppProviders initialSession={initialSession}>
      <AppRoutes />
    </AppProviders>
  );
}
