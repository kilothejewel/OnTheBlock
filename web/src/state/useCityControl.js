import { useLocation, useNavigate } from 'react-router';
import { usePlanning, useSession } from './contexts';
import { useRequireSignIn } from './useRequireSignIn';

// The one city for the whole app, shown in the top bar (#166).
// On the planner a new city opens a new Plan there (/plan/{city}, #89);
// everywhere else it just switches the city (and clears old results).
export function useCityControl() {
  const planning = usePlanning();
  const { api } = useSession();
  const requireSignIn = useRequireSignIn();
  const navigate = useNavigate();
  const { pathname } = useLocation();
  const onPlan = pathname === '/plan' || pathname.startsWith('/plan/');

  // "Request this city" from the city search box (#89). Resolves true once sent.
  const onRequestCity = requireSignIn(async (text) => {
    await api('/city-requests', { method: 'POST', body: { text } });
    return true;
  });

  return {
    city: planning.city,
    onCityChange: (slug) => (onPlan ? navigate(`/plan/${slug}`) : planning.changeCity(slug)),
    onRequestCity,
  };
}
