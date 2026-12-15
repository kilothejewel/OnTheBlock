import { useState } from 'react';
import { apiFetch } from '../lib/api';

export const EMPTY_AUTH_FORM = { identifier: '', email: '', username: '', password: '' };

// The sign-up / sign-in form's state and submit, shared by /login, /signup and
// the sign-in sheet. Sent with the guest token, so the API keeps what the
// visitor made as a guest (#125): register upgrades the guest in place, login
// moves their chats to the account.
export function useAuthSubmit() {
  const [form, setForm] = useState(EMPTY_AUTH_FORM);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState('');

  /**
   * @param {'login' | 'register'} mode
   * @param {string} [guestToken]
   * @returns {Promise<{ jwt: string, name: string, refresh: string } | null>} null when it failed (error is set)
   */
  const submit = async (mode, guestToken) => {
    setError('');
    const isRegister = mode === 'register';
    const payload = isRegister
      ? { email: form.email.trim(), username: form.username.trim(), password: form.password }
      : { identifier: form.identifier.trim(), password: form.password };

    if (isRegister && (!payload.email || !payload.username || !payload.password)) {
      setError('Email, username and password are all needed.');
      return null;
    }
    if (!isRegister && (!payload.identifier || !payload.password)) {
      setError('Enter your email or username, and your password.');
      return null;
    }

    setLoading(true);
    try {
      const { access_token: jwt, refresh_token: refresh = '' } = await apiFetch(isRegister ? '/auth/register' : '/auth/login', {
        method: 'POST', body: payload, token: guestToken || undefined,
      });
      let name = isRegister ? payload.username : payload.identifier;
      try {
        const me = await apiFetch('/auth/me', { token: jwt });
        name = me.username || name;
      } catch {
        // non-fatal: fall back to the value entered
      }
      return { jwt, name, refresh };
    } catch (err) {
      setError(err.message || 'Please check your details and try again.');
      return null;
    } finally {
      setLoading(false);
    }
  };

  return { form, setForm, loading, error, setError, submit };
}
