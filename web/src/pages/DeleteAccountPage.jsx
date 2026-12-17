import { useState } from 'react';
import { useNavigate } from 'react-router';
import { Trash2 } from 'lucide-react';
import { useAccountPrompt, useSession, useToast } from '../state/contexts';

// /account/delete (#61): how to delete an account, public so app stores can
// link to it, and the form that does it for a signed-in account.
export default function DeleteAccountPage() {
  const { signedIn, username, api, signOut } = useSession();
  const { openSignIn } = useAccountPrompt();
  const { notify } = useToast();
  const navigate = useNavigate();
  const [password, setPassword] = useState('');
  const [sure, setSure] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');

  const submit = async (e) => {
    e.preventDefault();
    if (!sure || !password || busy) return;
    setBusy(true);
    setError('');
    try {
      await api('/auth/me', { method: 'DELETE', body: { password } });
      signOut();
      notify('Your account and everything in it is deleted.', 'info');
      navigate('/', { replace: true });
    } catch (err) {
      setError(err.status === 403 ? "That password isn't right." : (err.message || "Couldn't delete your account. Please try again."));
      setBusy(false);
    }
  };

  return (
    <section className="delete-account">
      <h1 className="page-title">Delete your account</h1>
      <p>Deleting your On the Block account removes, straight away and for good:</p>
      <ul>
        <li>your account (email, username and password)</li>
        <li>your chats and every Plan made in them</li>
        <li>your History and Favorites</li>
      </ul>
      <p className="muted">
        City requests you sent are kept without your name, as a count of who wants a city.
        Without an account (as a guest), there is nothing to delete: what you did is removed after 30 days without a visit.
      </p>

      {signedIn ? (
        <form className="card card--pad delete-account__form" onSubmit={submit}>
          <p>Signed in as <strong>{username}</strong>. Enter your password to confirm.</p>
          <div className="field">
            <label className="field__label" htmlFor="delete-password">Password</label>
            <input id="delete-password" className="input" type="password" autoComplete="current-password"
              value={password} onChange={(e) => setPassword(e.target.value)} />
          </div>
          <label className="delete-account__confirm">
            <input type="checkbox" checked={sure} onChange={(e) => setSure(e.target.checked)} />
            I understand this can't be undone.
          </label>
          {error && <p className="form-error" role="alert">{error}</p>}
          <button type="submit" className="btn btn--danger" disabled={!sure || !password || busy}>
            <Trash2 size={18} aria-hidden="true" /> {busy ? 'Deleting…' : 'Delete my account'}
          </button>
        </form>
      ) : (
        <div className="card card--pad delete-account__form">
          <p>Sign in to the account you want to delete, then come back to this page (it's also in the account menu).</p>
          <button type="button" className="btn btn--primary" onClick={() => openSignIn('login', 'Sign in to delete your account.')}>Sign in</button>
        </div>
      )}
    </section>
  );
}
