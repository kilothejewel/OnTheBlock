import { useState } from 'react';
import { Flag, LoaderCircle } from 'lucide-react';
import { useSession } from '../state/contexts';
import { useRequireSignIn } from '../state/useRequireSignIn';

// Report a problem with an item (#181). Accounts only; three reports from
// different people hide user content until a moderator looks. Places are
// ours, so a report only puts them in the moderation queue.
const REASONS = {
  place: [
    { key: 'wrong_info', label: 'Wrong or out-of-date details', hint: 'Closed, moved, or the price is off' },
    { key: 'unsafe', label: 'Unsafe or misleading' },
    { key: 'offensive', label: 'Offensive name or description' },
    { key: 'spam', label: 'Spam or an advert' },
    { key: 'other', label: 'Something else' },
  ],
};

export default function ReportProblem({ targetType, targetId, name }) {
  const { api } = useSession();
  const requireSignIn = useRequireSignIn();
  const [open, setOpen] = useState(false);
  const [reason, setReason] = useState('');
  const [details, setDetails] = useState('');
  const [state, setState] = useState({ status: 'idle' });
  const reasons = REASONS[targetType] || REASONS.place;
  const start = requireSignIn(() => setOpen(true), 'Create a free account to report a problem.');

  if (state.status === 'sent') {
    return (
      <p className="report-problem__done" role="status">
        <Flag size={15} aria-hidden="true" />
        {state.already ? "You've already reported this. A moderator will look at it." : 'Thanks for telling us. A moderator will look at it.'}
      </p>
    );
  }

  if (!open) {
    return (
      <button type="button" className="btn btn--ghost report-problem__open" onClick={() => start()}>
        <Flag size={15} aria-hidden="true" /> Report a problem
      </button>
    );
  }

  const send = async (event) => {
    event.preventDefault();
    if (!reason) {
      setState({ status: 'invalid', message: 'Choose what the problem is.' });
      return;
    }
    setState({ status: 'sending' });
    try {
      const receipt = await api('/reports', {
        method: 'POST',
        body: { target_type: targetType, target_id: String(targetId), reason, details: details.trim() || null },
      });
      setState({ status: 'sent', already: receipt.already_reported });
    } catch (err) {
      setState({ status: 'failed', message: err.message || "Couldn't send your report. Please try again." });
    }
  };

  const sending = state.status === 'sending';
  return (
    <form className="card report-problem" onSubmit={send} aria-label={`Report a problem with ${name}`} noValidate>
      <fieldset className="report-problem__reasons">
        <legend>What's wrong with {name}?</legend>
        {reasons.map((r) => (
          <label key={r.key} className="report-problem__reason">
            <input type="radio" name="reason" value={r.key} checked={reason === r.key}
              onChange={() => { setReason(r.key); if (state.status === 'invalid') setState({ status: 'idle' }); }} />
            <span>{r.label}{r.hint && <span className="muted"> · {r.hint}</span>}</span>
          </label>
        ))}
      </fieldset>
      <label className="report-problem__details">
        <span>Anything we should know? <span className="muted">(optional)</span></span>
        <textarea rows={3} maxLength={500} value={details} onChange={(e) => setDetails(e.target.value)} />
      </label>
      {(state.status === 'invalid' || state.status === 'failed') && <p className="form-error" role="alert">{state.message}</p>}
      <div className="report-problem__buttons">
        <button type="submit" className="btn btn--primary" disabled={sending}>
          {sending && <LoaderCircle size={16} className="spinner" aria-hidden="true" />}
          {sending ? 'Sending…' : 'Send report'}
        </button>
        <button type="button" className="btn btn--ghost" onClick={() => { setOpen(false); setState({ status: 'idle' }); }} disabled={sending}>Cancel</button>
      </div>
    </form>
  );
}
