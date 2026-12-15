import { Navigate, useLocation, useNavigate } from 'react-router';
import AuthScreen from '../components/AuthScreen';
import { useSession, useToast } from '../state/contexts';
import { useAuthSubmit } from '../state/useAuthSubmit';

// Where to go after signing in: the screen that sent the visitor here, else the planner.
function returnPath(location) {
  const from = location.state?.from;
  if (!from?.pathname || from.pathname === '/login' || from.pathname === '/signup') return '/plan';
  return `${from.pathname}${from.search || ''}`;
}

// /login and /signup. mode: 'login' | 'register'
export default function AuthPage({ mode }) {
  const { signedIn, signIn, guestToken } = useSession();
  const { notify } = useToast();
  const location = useLocation();
  const navigate = useNavigate();
  const auth = useAuthSubmit();

  if (signedIn) return <Navigate to={returnPath(location)} replace />;

  const isRegister = mode === 'register';

  // Sent with the guest token (if any), so what they made as a guest stays theirs (#125).
  const handleSubmit = async (e) => {
    e.preventDefault();
    const result = await auth.submit(mode, guestToken);
    if (!result) return;
    signIn(result.jwt, result.name, result.refresh);
    notify(isRegister ? `Welcome to On the Block, ${result.name}!` : `Welcome back, ${result.name}!`, 'success');
    navigate(returnPath(location), { replace: true });
  };

  return (
    <AuthScreen
      authMode={mode}
      onModeChange={(next) => {
        auth.setError('');
        navigate(next === 'register' ? '/signup' : '/login', { replace: true, state: location.state });
      }}
      authForm={auth.form}
      setAuthForm={auth.setForm}
      authLoading={auth.loading}
      authError={auth.error}
      onSubmit={handleSubmit}
    />
  );
}
