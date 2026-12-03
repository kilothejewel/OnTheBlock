import { useLocation, useNavigate } from 'react-router';
import { usePlanning, useSession } from './contexts';

// The one city for the whole app, shown in the top bar (#166).
// On the planner a new city opens a new Plan there (/plan/{city}, #89), and
// on the chat planner that city's chat (/chat/{city}, #103);
// everywhere else it just switches the city (and clears old results).
export function useCityControl() {
  const planning = usePlanning();
  const { actorApi } = useSession();
  const navigate = useNavigate();
  const { pathname } = useLocation();
  const onPlan = pathname === '/plan' || pathname.startsWith('/plan/');
  const onChat = pathname === '/chat' || pathname.startsWith('/chat/');

  // "Request this city" from the city search box (#89). Resolves true once sent.
  // Guests can ask too (the API takes a guest, #125), so no account is needed.
  const onRequestCity = async (text) => {
    await actorApi('/city-requests', { method: 'POST', body: { text } });
    return true;
  };

  return {
    city: planning.city,
    onCityChange: (slug) => {
      if (onPlan) navigate(`/plan/${slug}`);
      else if (onChat) {
        planning.changeCity(slug);
        navigate(`/chat/${slug}`); // each city keeps its own chat (#103)
      } else planning.changeCity(slug);
    },
    onRequestCity,
  };
}
