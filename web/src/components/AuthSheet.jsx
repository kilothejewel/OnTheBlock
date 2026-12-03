import { useEffect, useRef, useState } from 'react';
import { X } from 'lucide-react';
import AuthForm from './AuthForm';

export const SOFT_PROMPT_TITLE = 'Enjoying the block?';
export const SOFT_PROMPT_REASON = 'Make an account to keep your favourite spots, save your plans and join the conversation. Takes 20 seconds.';

// The sign-in sheet (#126): a bottom sheet on phones, a dialog on desktop.
// kind 'soft': offered after a few searches or Plans, with "Continue as guest".
// kind 'action': opened by something that needs an account, with "Not now".
// Closing it, either way, leaves the page exactly as it was.
export default function AuthSheet({
  kind, reason, initialMode = 'register', auth, onSubmit, onClose, onContinueAsGuest,
}) {
  const [mode, setMode] = useState(initialMode);
  const dialogRef = useRef(null);
  const onCloseRef = useRef(onClose);
  useEffect(() => { onCloseRef.current = onClose; }, [onClose]);

  useEffect(() => {
    const onKey = (e) => { if (e.key === 'Escape') onCloseRef.current(); };
    document.addEventListener('keydown', onKey);
    dialogRef.current?.focus();
    const prevOverflow = document.body.style.overflow;
    document.body.style.overflow = 'hidden';
    return () => {
      document.removeEventListener('keydown', onKey);
      document.body.style.overflow = prevOverflow;
    };
  }, []);

  const soft = kind === 'soft';
  const title = soft ? SOFT_PROMPT_TITLE : mode === 'register' ? 'Create a free account' : 'Welcome back';

  return (
    <div className="scrim" onMouseDown={(e) => { if (e.target === e.currentTarget) onClose(); }}>
      <div className="sheet auth-sheet" role="dialog" aria-modal="true" aria-labelledby="auth-sheet-title" aria-describedby="auth-sheet-reason" tabIndex={-1} ref={dialogRef}>
        <div className="sheet__head">
          <h2 id="auth-sheet-title" className="sheet__title">{title}</h2>
          <button type="button" className="btn btn--ghost btn--icon" aria-label="Close" onClick={onClose}>
            <X size={20} aria-hidden="true" />
          </button>
        </div>

        <div className="sheet__body">
          <p id="auth-sheet-reason" className="muted auth-sheet__reason">{soft ? SOFT_PROMPT_REASON : reason}</p>

          <div className="segmented" role="radiogroup" aria-label="Account">
            {[['register', 'Create account'], ['login', 'Sign in']].map(([value, label]) => (
              <button
                key={value}
                type="button"
                role="radio"
                aria-checked={mode === value}
                className="segmented__option"
                onClick={() => { auth.setError(''); setMode(value); }}
              >
                {label}
              </button>
            ))}
          </div>

          <AuthForm
            idPrefix="sheet"
            authMode={mode}
            authForm={auth.form}
            setAuthForm={auth.setForm}
            authLoading={auth.loading}
            authError={auth.error}
            onSubmit={(e) => { e.preventDefault(); onSubmit(mode); }}
          />
        </div>

        <div className="sheet__foot auth-sheet__foot">
          {soft ? (
            <button type="button" className="btn btn--ghost btn--block" onClick={onContinueAsGuest}>Continue as guest</button>
          ) : (
            <button type="button" className="btn btn--ghost btn--block" onClick={onClose}>Not now</button>
          )}
        </div>
      </div>
    </div>
  );
}
