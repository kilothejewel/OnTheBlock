import { useAccountPrompt } from './contexts';

// Wraps an action that needs an account (#126): with one it runs straight
// away; without one the sign-in sheet opens with `reason`, and the action runs
// after the visitor signs up or signs in. Nobody is sent to another page.
export function useRequireSignIn() {
  const { requireAccount } = useAccountPrompt();
  return (action, reason) => requireAccount(action, reason);
}
