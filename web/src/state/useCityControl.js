import { useLocation, useNavigate } from 'react-router';
import { usePlanning, useSession } from './contexts';

// The one city for the whole app, shown in the top bar (#166).
// On the planner a new city opens that city's chat (/plan/{city}, #89, #118);
// everywhere else it just switches the city (and clears old results).
export function useCityControl() {
  const planning = usePlanning();
  const { actorApi } = useSession();
  const navigate = useNavigate();
  const { pathname } = useLocation();
  const onPlan = pathname === '/plan' || pathname.startsWith('/plan/');

  // "Request this city" from the city search box (#89). Resolves true once sent.
  // Guests can ask too (the API takes a guest, #125), so no account is needed.
  const onRequestCity = async (text) => {
    await actorApi('/city-requests', { method: 'POST', body: { text } });
    return true;
  };

  return {
    city: planning.city,
    onCityChange: (slug) => {
      planning.changeCity(slug);
      if (onPlan) navigate(`/plan/${slug}`); // each city keeps its own chat (#103)
    },
    onRequestCity,
  };
}
