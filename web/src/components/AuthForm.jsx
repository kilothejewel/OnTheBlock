import { ArrowRight, LoaderCircle, CircleAlert } from 'lucide-react';

// The sign-up / sign-in fields, shared by the full-page screen (/login,
// /signup) and the sign-in sheet (#126). `idPrefix` keeps ids unique when both
// could be on the page.
export default function AuthForm({ authMode, authForm, setAuthForm, authLoading, authError, onSubmit, idPrefix = 'auth' }) {
  const isLogin = authMode === 'login';
  const update = (key) => (e) => setAuthForm((f) => ({ ...f, [key]: e.target.value }));

  return (
    <form className="auth__form" onSubmit={onSubmit}>
      {isLogin ? (
        <div className="field">
          <label className="field__label" htmlFor={`${idPrefix}-identifier`}>Email or username</label>
          <input
            id={`${idPrefix}-identifier`}
            className="input"
            type="text"
            autoComplete="username"
            placeholder="you@example.com"
            value={authForm.identifier}
            onChange={update('identifier')}
            required
          />
        </div>
      ) : (
        <>
          <div className="field">
            <label className="field__label" htmlFor={`${idPrefix}-email`}>Email</label>
            <input
              id={`${idPrefix}-email`}
              className="input"
              type="email"
              autoComplete="email"
              placeholder="you@example.com"
              value={authForm.email}
              onChange={update('email')}
              required
            />
          </div>
          <div className="field">
            <label className="field__label" htmlFor={`${idPrefix}-username`}>Username</label>
            <input
              id={`${idPrefix}-username`}
              className="input"
              type="text"
              autoComplete="username"
              value={authForm.username}
              onChange={update('username')}
              required
              minLength={3}
              aria-describedby={`${idPrefix}-username-hint`}
            />
            <span id={`${idPrefix}-username-hint`} className="field__hint">At least 3 characters.</span>
          </div>
        </>
      )}

      <div className="field">
        <label className="field__label" htmlFor={`${idPrefix}-password`}>Password</label>
        <input
          id={`${idPrefix}-password`}
          className="input"
          type="password"
          autoComplete={isLogin ? 'current-password' : 'new-password'}
          value={authForm.password}
          onChange={update('password')}
          required
          minLength={isLogin ? undefined : 8}
          aria-describedby={isLogin ? undefined : `${idPrefix}-password-hint`}
        />
        {!isLogin && <span id={`${idPrefix}-password-hint`} className="field__hint">At least 8 characters.</span>}
      </div>

      {authError && (
        <div className="form-error" role="alert">
          <CircleAlert size={18} aria-hidden="true" style={{ flexShrink: 0, marginTop: 1 }} />
          <span>{authError}</span>
        </div>
      )}

      <button type="submit" className="btn btn--primary btn--lg btn--block" disabled={authLoading}>
        {authLoading ? (
          <><LoaderCircle size={18} className="spinner" aria-hidden="true" /> {isLogin ? 'Signing in…' : 'Creating account…'}</>
        ) : (
          <>{isLogin ? 'Sign in' : 'Create account'} <ArrowRight size={18} aria-hidden="true" /></>
        )}
      </button>
    </form>
  );
}
