import { useState } from 'react';
import Logo from './Logo';
import AuthForm from './AuthForm';
import { AUTH_PHOTO } from '../lib/places';

export default function AuthScreen({ authMode, onModeChange, authForm, setAuthForm, authLoading, authError, onSubmit }) {
  // If the photo can't load (offline, blocked), the panel stays solid brand red.
  const [photoFailed, setPhotoFailed] = useState(false);
  const isLogin = authMode === 'login';

  return (
    <div className="auth">
      <aside className="auth__visual" aria-hidden="true">
        {!photoFailed && <img className="auth__visual-photo" src={AUTH_PHOTO} alt="" onError={() => setPhotoFailed(true)} />}
        <Logo className="logo--inverse auth__visual-logo" />
        <div className="auth__visual-copy">
          <h2>Your city, one block at a time.</h2>
          <p>Find the spots people are talking about and turn them into a day plan that fits your budget.</p>
        </div>
      </aside>

      <main className="auth__panel">
        <div className="auth__card">
          <div className="auth__brand">
            <Logo className="auth__logo" />
            <h1 className="section-title" style={{ fontSize: 24, lineHeight: '32px' }}>
              {isLogin ? 'Welcome back' : 'Create your account'}
            </h1>
            <p className="muted">
              {isLogin
                ? 'Sign in to see your plans and favorite places.'
                : 'Save places you love and plan days out that fit your budget.'}
            </p>
          </div>

          <div className="segmented" role="radiogroup" aria-label="Account">
            {[['register', 'Create account'], ['login', 'Sign in']].map(([mode, label]) => (
              <button
                key={mode}
                type="button"
                role="radio"
                aria-checked={authMode === mode}
                className="segmented__option"
                onClick={() => onModeChange(mode)}
              >
                {label}
              </button>
            ))}
          </div>

          <AuthForm
            authMode={authMode}
            authForm={authForm}
            setAuthForm={setAuthForm}
            authLoading={authLoading}
            authError={authError}
            onSubmit={onSubmit}
          />
        </div>
      </main>
    </div>
  );
}
