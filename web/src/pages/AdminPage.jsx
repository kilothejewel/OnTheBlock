import { useCallback, useEffect, useState } from 'react';
import { Link, NavLink, useParams } from 'react-router';
import { RetryPanel } from '../components/Feedback';
import { useCities } from '../lib/cities';
import { NotFoundPage } from './Pages';
import { useSession, useToast } from '../state/contexts';

// The admin portal (#177): staff only. The server checks every /admin route
// (#176); this page only decides what to show. Anyone without a moderator or
// admin role sees the ordinary not-found page, so the portal isn't advertised.

const SECTIONS = [
  { slug: '', label: 'Dashboard', role: 'moderator' },
  { slug: 'moderation', label: 'Moderation', role: 'moderator' },
  { slug: 'places', label: 'Places', soon: true },
  { slug: 'trending', label: 'Trending', soon: true },
  { slug: 'cities', label: 'Cities', soon: true },
  { slug: 'city-requests', label: 'City requests', role: 'moderator' },
  { slug: 'feedback', label: 'Feedback', role: 'moderator' },
  { slug: 'questions', label: 'Questions', role: 'moderator' },
  { slug: 'users', label: 'Users', role: 'admin' },
  { slug: 'audit', label: 'Audit log', role: 'admin' },
];
const RANK = { user: 0, moderator: 1, admin: 2 };
const allowed = (role, section) => !section.soon && RANK[role] >= RANK[section.role];

function useLoad(load, deps) {
  const [state, setState] = useState({ data: null, error: null, attempt: 0 });
  const retry = useCallback(() => setState((s) => ({ ...s, error: null, attempt: s.attempt + 1 })), []);
  useEffect(() => {
    let live = true;
    load()
      .then((data) => live && setState((s) => ({ ...s, data, error: null })))
      .catch((error) => live && setState((s) => ({ ...s, error })));
    return () => { live = false; };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [...deps, state.attempt]);
  return { ...state, retry, setData: (data) => setState((s) => ({ ...s, data })) };
}

function Tile({ label, value, note }) {
  return (
    <div className="admin-tile">
      <span className="admin-tile__label">{label}</span>
      <span className="admin-tile__value">{value ?? '–'}</span>
      {note && <span className="admin-tile__note">{note}</span>}
    </div>
  );
}

function percent(rate) {
  return rate == null ? '–' : `${Math.round(rate * 1000) / 10}%`;
}

function Dashboard() {
  const { api } = useSession();
  const { data, error, retry } = useLoad(() => Promise.all([api('/admin/stats'), api('/admin/status')]), []);
  if (error) return <RetryPanel message="Couldn't load the dashboard." onRetry={retry} />;
  if (!data) return <p className="admin-loading">Loading…</p>;
  const [stats, status] = data;
  const cap = stats.plans.cap;
  return (
    <>
      <div className="admin-tiles">
        <Tile label="Plans today" value={stats.plans.today} note={cap ? `Daily cap: ${cap.used} of ${cap.cap} used` : null} />
        <Tile label="Plans this month" value={stats.plans.month} />
        <Tile label="Errors today" value={stats.errors.today} note={`${stats.errors.week} in 7 days`} />
        <Tile label="LLM fallback rate" value={percent(stats.llm.fallback_rate)} note={`${stats.llm.fell_back} of ${stats.llm.runs} runs, ${stats.llm.window_days} days`} />
        <Tile label="New accounts today" value={stats.users.new_today} note={`${stats.users.new_week} in 7 days, ${stats.users.accounts} in all`} />
        <Tile label="Guests today" value={stats.users.guests_active_today} note={`${stats.users.guests_new_today} new`} />
      </div>

      <h2 className="section-title admin-subtitle">Free quota</h2>
      {stats.quota.length === 0 ? <p className="admin-muted">Nothing used yet this month.</p> : (
        <div className="admin-table-wrap">
          <table className="admin-table">
            <thead><tr><th scope="col">Resource</th><th scope="col">Period</th><th scope="col">Pool</th><th scope="col">Used</th><th scope="col">Limit</th></tr></thead>
            <tbody>
              {stats.quota.map((q) => (
                <tr key={`${q.resource}-${q.period}-${q.pool}`}>
                  <td>{q.resource}</td><td>{q.period}</td><td>{q.pool}</td><td>{q.used}</td><td>{q.limit ?? '–'}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      <h2 className="section-title admin-subtitle">Providers</h2>
      {Object.keys(status.breakers || {}).length === 0 && <p className="admin-muted">No calls to Google or the LLM providers since the API started.</p>}
      <ul className="admin-breakers">
        {Object.entries(status.breakers || {}).map(([name, b]) => (
          <li key={name}>
            <strong>{name}</strong> <span className={`admin-state admin-state--${b.state}`}>{b.state}</span>
            {b.recent_failures > 0 && <span className="admin-muted"> · {b.recent_failures} recent failures</span>}
          </li>
        ))}
      </ul>
    </>
  );
}

const REASON_LABELS = {
  spam: 'Spam', offensive: 'Offensive', harassment: 'Harassment', wrong_info: 'Wrong details', unsafe: 'Unsafe', other: 'Other',
};
const QUEUES = [
  { key: 'open', label: 'Open' },
  { key: 'actioned', label: 'Actioned' },
  { key: 'dismissed', label: 'Dismissed' },
];

function ModerateAccount({ userId, name }) {
  const { api } = useSession();
  const { reportError, notify } = useToast();
  const [open, setOpen] = useState(false);
  const [reason, setReason] = useState('');
  const [busy, setBusy] = useState(false);

  async function act(kind) {
    if (reason.trim().length < 3) {
      notify('Add a short reason first.', 'error');
      return;
    }
    setBusy(true);
    try {
      const result = await api(`/admin/users/${userId}/${kind}`, { method: 'POST', body: { reason: reason.trim() } });
      notify(kind === 'ban' ? `${name} is banned` : `${name} warned (${result.warnings} so far)`, 'success');
      setOpen(false);
      setReason('');
    } catch (err) {
      reportError(err, kind === 'ban' ? "Couldn't ban this account." : "Couldn't warn this account.");
    } finally {
      setBusy(false);
    }
  }

  if (!open) return <button type="button" className="btn btn--ghost btn--sm" onClick={() => setOpen(true)}>Warn or ban {name}</button>;
  return (
    <div className="admin-moderate">
      <label className="sr-only" htmlFor={`mod-reason-${userId}`}>Reason for {name}</label>
      <input id={`mod-reason-${userId}`} className="input" value={reason} maxLength={300} placeholder="Reason (they won't see it yet)"
        onChange={(e) => setReason(e.target.value)} />
      <button type="button" className="btn btn--outline btn--sm" disabled={busy} onClick={() => act('warn')}>Warn</button>
      <button type="button" className="btn btn--danger btn--sm" disabled={busy} onClick={() => act('ban')}>Ban</button>
      <button type="button" className="btn btn--ghost btn--sm" disabled={busy} onClick={() => setOpen(false)}>Cancel</button>
    </div>
  );
}

function itemLink(item) {
  if (!item.exists) return <span className="admin-muted">{item.target_type} {item.target_id} (gone)</span>;
  if (item.target_type === 'place') return <Link to={`/places/${item.target_id}`}>{item.label}</Link>;
  return item.label;
}

// The moderation queue (#181): reported items, most reported first. Acting on
// an item closes all its open reports; every action is in the audit log.
function Moderation() {
  const { api } = useSession();
  const { reportError, notify } = useToast();
  const [queue, setQueue] = useState('open');
  const [busy, setBusy] = useState(null);
  const { data, error, retry, setData } = useLoad(() => api(`/admin/reports?status=${queue}`), [queue]);

  async function resolve(item, action) {
    const id = `${item.target_type}:${item.target_id}`;
    setBusy(id);
    try {
      const result = await api('/admin/reports/resolve', {
        method: 'POST', body: { target_type: item.target_type, target_id: item.target_id, action },
      });
      setData(data.filter((i) => `${i.target_type}:${i.target_id}` !== id));
      const done = { hide: 'Hidden', unhide: 'Shown again', delete: 'Deleted', dismiss: 'Dismissed' }[action];
      notify(`${done}. ${result.reports_closed} report${result.reports_closed === 1 ? '' : 's'} closed.`, 'success');
    } catch (err) {
      reportError(err, "Couldn't update this item.");
    } finally {
      setBusy(null);
    }
  }

  return (
    <>
      <div className="chip-row admin-queues" role="group" aria-label="Which reports">
        {QUEUES.map((q) => (
          <button key={q.key} type="button" className="chip" aria-pressed={queue === q.key}
            onClick={() => setQueue(q.key)}>{q.label}</button>
        ))}
      </div>
      {error ? <RetryPanel message="Couldn't load the reports." onRetry={retry} /> : !data ? <p className="admin-loading">Loading…</p> : data.length === 0 ? (
        <p className="admin-muted">{queue === 'open' ? 'Nothing to review. Reports appear here as people send them.' : 'Nothing here yet.'}</p>
      ) : (
        <ul className="admin-reports">
          {data.map((item) => {
            const id = `${item.target_type}:${item.target_id}`;
            return (
              <li key={id} className="card admin-report">
                <div className="admin-report__head">
                  <strong>{itemLink(item)}</strong>
                  <span className="tag">{item.target_type}</span>
                  {item.hidden && <span className="badge badge--closed">Hidden</span>}
                  <span className="admin-muted">
                    {item.open_reports} report{item.open_reports === 1 ? '' : 's'} ·{' '}
                    {Object.entries(item.reasons).map(([k, n]) => `${REASON_LABELS[k] || k} ${n}`).join(', ')}
                  </span>
                </div>
                <ul className="admin-report__list">
                  {item.reports.map((r) => (
                    <li key={r.id}>
                      <span>{r.reporter || 'Deleted account'}</span>
                      <span className="tag">{REASON_LABELS[r.reason] || r.reason}</span>
                      <span className="admin-muted">{new Date(`${r.created_at}Z`).toLocaleString('en-ZA')}</span>
                      {r.details && <p className="admin-report__details">{r.details}</p>}
                      {queue === 'open' && r.reporter_id && <ModerateAccount userId={r.reporter_id} name={r.reporter} />}
                    </li>
                  ))}
                </ul>
                {queue === 'open' && (
                  <div className="admin-report__actions">
                    {item.exists && !item.hidden && (
                      <button type="button" className="btn btn--outline btn--sm" disabled={busy === id} onClick={() => resolve(item, 'hide')}>Hide</button>
                    )}
                    {item.exists && item.hidden && (
                      <button type="button" className="btn btn--outline btn--sm" disabled={busy === id} onClick={() => resolve(item, 'unhide')}>Show again</button>
                    )}
                    {item.exists && item.target_type !== 'place' && (
                      <button type="button" className="btn btn--danger btn--sm" disabled={busy === id} onClick={() => resolve(item, 'delete')}>Delete</button>
                    )}
                    <button type="button" className="btn btn--ghost btn--sm" disabled={busy === id} onClick={() => resolve(item, 'dismiss')}>Dismiss</button>
                  </div>
                )}
              </li>
            );
          })}
        </ul>
      )}
    </>
  );
}

function CityRequests() {
  const { api } = useSession();
  const { data, error, retry } = useLoad(() => api('/admin/city-requests'), []);
  if (error) return <RetryPanel message="Couldn't load city requests." onRetry={retry} />;
  if (!data) return <p className="admin-loading">Loading…</p>;
  if (data.length === 0) return <p className="admin-muted">No one has asked for a city yet.</p>;
  return (
    <div className="admin-table-wrap">
      <table className="admin-table">
        <thead><tr><th scope="col">City</th><th scope="col">Requests</th><th scope="col">People</th><th scope="col">Latest</th></tr></thead>
        <tbody>
          {data.map((r) => (
            <tr key={r.city}><td>{r.city}</td><td>{r.requests}</td><td>{r.people}</td><td>{new Date(`${r.latest}Z`).toLocaleDateString('en-ZA')}</td></tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function Users({ me }) {
  const { api } = useSession();
  const { reportError, notify } = useToast();
  const [query, setQuery] = useState('');
  const [search, setSearch] = useState('');
  const { data, error, retry, setData } = useLoad(() => api(`/admin/users${search ? `?q=${encodeURIComponent(search)}` : ''}`), [search]);

  async function changeRole(user, role) {
    try {
      const updated = await api(`/admin/users/${user.id}/role`, { method: 'PATCH', body: { role } });
      setData(data.map((u) => (u.id === updated.id ? updated : u)));
      notify(`${updated.username} is now ${updated.role}`, 'success');
    } catch (err) {
      reportError(err, "Couldn't change the role.");
    }
  }

  return (
    <>
      <form className="admin-search" role="search" onSubmit={(e) => { e.preventDefault(); setSearch(query.trim()); }}>
        <label className="sr-only" htmlFor="admin-user-search">Username or email</label>
        <input id="admin-user-search" className="input" value={query} onChange={(e) => setQuery(e.target.value)} placeholder="Username or email" />
        <button className="btn btn--outline" type="submit">Search</button>
      </form>
      {error ? <RetryPanel message="Couldn't load accounts." onRetry={retry} /> : !data ? <p className="admin-loading">Loading…</p> : (
        <div className="admin-table-wrap">
          <table className="admin-table">
            <thead><tr><th scope="col">Username</th><th scope="col">Email</th><th scope="col">Role</th></tr></thead>
            <tbody>
              {data.map((u) => (
                <tr key={u.id}>
                  <td>{u.username}</td>
                  <td>{u.email}</td>
                  <td>
                    {u.username === me ? u.role : (
                      <select className="input admin-role" aria-label={`Role for ${u.username}`} value={u.role} onChange={(e) => changeRole(u, e.target.value)}>
                        <option value="user">user</option>
                        <option value="moderator">moderator</option>
                        <option value="admin">admin</option>
                      </select>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </>
  );
}

function AuditLog() {
  const { api } = useSession();
  const { data, error, retry } = useLoad(() => api('/admin/audit'), []);
  if (error) return <RetryPanel message="Couldn't load the audit log." onRetry={retry} />;
  if (!data) return <p className="admin-loading">Loading…</p>;
  if (data.length === 0) return <p className="admin-muted">No admin changes yet.</p>;
  const show = (v) => (v ? Object.entries(v).map(([k, x]) => `${k}: ${JSON.stringify(x)}`).join(', ') : '–');
  return (
    <div className="admin-table-wrap">
      <table className="admin-table">
        <thead><tr><th scope="col">When</th><th scope="col">Who</th><th scope="col">What</th><th scope="col">Before</th><th scope="col">After</th></tr></thead>
        <tbody>
          {data.map((e) => (
            <tr key={e.id}>
              <td>{new Date(`${e.created_at}Z`).toLocaleString('en-ZA')}</td>
              <td>{e.actor || (e.actor_id ? `#${e.actor_id}` : 'command line')}</td>
              <td>{e.action} {e.target_type} {e.target_id}</td>
              <td>{show(e.before)}</td>
              <td>{show(e.after)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

// Unanswered questions and Plan feedback (#182) ------------------------------

const FEEDBACK_REASONS = {
  closed: 'Closed', too_expensive: 'Too expensive', unsafe: 'Felt unsafe', not_my_vibe: 'Not my vibe', too_far: 'Too far', other: 'Other',
};
const QUESTION_REASONS = { partial: 'Partly answered', no_evidence: 'No facts', rejected: 'Answer refused', system_trouble: 'System trouble' };
const when = (iso) => new Date(`${iso}Z`).toLocaleString('en-ZA');
const query = (params) => new URLSearchParams(Object.entries(params).filter(([, v]) => v !== '' && v != null)).toString();

function CityPick({ value, onChange }) {
  const cities = useCities();
  return (
    <label className="admin-filter">
      <span>City</span>
      <select className="input admin-select" value={value} onChange={(e) => onChange(e.target.value)}>
        <option value="">All cities</option>
        {cities.map((c) => <option key={c.slug} value={c.slug}>{c.name}</option>)}
      </select>
    </label>
  );
}

function PlaceFilter({ place, onClear }) {
  if (!place) return null;
  return (
    <p className="admin-muted admin-filter-note">
      Only {place.name}.{' '}
      <button type="button" className="btn btn--ghost btn--sm" onClick={onClear}>Show all places</button>
    </p>
  );
}

function AnswerQuestion({ question, onDone }) {
  const { api } = useSession();
  const { reportError, notify } = useToast();
  const [text, setText] = useState('');
  const [busy, setBusy] = useState(false);
  async function run(path, body, done) {
    setBusy(true);
    try {
      await api(path, { method: 'POST', body });
      notify(done, 'success');
      onDone(question.id);
    } catch (err) {
      reportError(err, "Couldn't update this question.");
      setBusy(false);
    }
  }
  return (
    <div className="admin-answer">
      {question.place_id != null ? (
        <>
          <label className="admin-answer__label" htmlFor={`note-${question.id}`}>Answer as a note on {question.place_name}</label>
          <textarea id={`note-${question.id}`} className="input" rows={2} maxLength={500} value={text}
            placeholder="A fact you've checked. Chat uses it the next time someone asks about this place."
            onChange={(e) => setText(e.target.value)} />
          <div className="admin-report__actions">
            <button type="button" className="btn btn--primary btn--sm" disabled={busy || text.trim().length < 3}
              onClick={() => run(`/admin/questions/${question.id}/note`, { text: text.trim() }, 'Note saved. Chat will use it from now on.')}>Save note</button>
            <button type="button" className="btn btn--ghost btn--sm" disabled={busy}
              onClick={() => run(`/admin/questions/${question.id}/dismiss`, undefined, 'Dismissed.')}>Dismiss</button>
          </div>
        </>
      ) : (
        <div className="admin-report__actions">
          <span className="admin-muted">Not a place in our list, so there's nothing to add a note to.</span>
          <button type="button" className="btn btn--ghost btn--sm" disabled={busy}
            onClick={() => run(`/admin/questions/${question.id}/dismiss`, undefined, 'Dismissed.')}>Dismiss</button>
        </div>
      )}
    </div>
  );
}

function Questions() {
  const { api } = useSession();
  const [status, setStatus] = useState('open');
  const [city, setCity] = useState('');
  const [place, setPlace] = useState(null);
  const { data, error, retry, setData } = useLoad(
    () => api(`/admin/questions?${query({ status, city, place_id: place?.id })}`), [status, city, place?.id]);
  return (
    <>
      <p className="admin-muted">Questions chat couldn't fully answer. A note you save goes on the place and is used in the next answer about it.</p>
      <div className="admin-filters">
        <div className="chip-row" role="group" aria-label="Which questions">
          {[['open', 'Open'], ['answered', 'Answered'], ['dismissed', 'Dismissed']].map(([key, label]) => (
            <button key={key} type="button" className="chip" aria-pressed={status === key} onClick={() => setStatus(key)}>{label}</button>
          ))}
        </div>
        <CityPick value={city} onChange={setCity} />
      </div>
      <PlaceFilter place={place} onClear={() => setPlace(null)} />
      {error ? <RetryPanel message="Couldn't load the questions." onRetry={retry} /> : !data ? <p className="admin-loading">Loading…</p> : data.length === 0 ? (
        <p className="admin-muted">{status === 'open' ? 'No open questions. They appear here when chat says it doesn\u2019t know.' : 'Nothing here yet.'}</p>
      ) : (
        <ul className="admin-reports">
          {data.map((q) => (
            <li key={q.id} className="card admin-report">
              <div className="admin-report__head">
                {q.place_id != null
                  ? <button type="button" className="admin-link" onClick={() => setPlace({ id: q.place_id, name: q.place_name })}>{q.place_name}</button>
                  : <strong>{q.place_name || 'No place'}</strong>}
                <span className="tag">{QUESTION_REASONS[q.reason] || q.reason}</span>
                <span className="admin-muted">{q.city} · {when(q.created_at)}</span>
              </div>
              <p className="admin-question">“{q.question}”</p>
              {status === 'open' && <AnswerQuestion question={q} onDone={(id) => setData(data.filter((x) => x.id !== id))} />}
            </li>
          ))}
        </ul>
      )}
    </>
  );
}

function FeedbackList() {
  const { api } = useSession();
  const [rating, setRating] = useState('down');
  const [reason, setReason] = useState('');
  const [city, setCity] = useState('');
  const [place, setPlace] = useState(null);
  const { data, error, retry } = useLoad(
    () => api(`/admin/feedback?${query({ rating, reason, city, place_id: place?.id })}`), [rating, reason, city, place?.id]);
  return (
    <>
      <p className="admin-muted">Thumbs up and down on Stops and Plans from the last 30 days. Felt-unsafe reports are also sent to the team straight away.</p>
      <div className="admin-filters">
        <div className="chip-row" role="group" aria-label="Which ratings">
          {[['down', 'Thumbs down'], ['up', 'Thumbs up'], ['', 'All']].map(([key, label]) => (
            <button key={label} type="button" className="chip" aria-pressed={rating === key} onClick={() => setRating(key)}>{label}</button>
          ))}
        </div>
        <label className="admin-filter">
          <span>Reason</span>
          <select className="input admin-select" value={reason} onChange={(e) => setReason(e.target.value)}>
            <option value="">Any reason</option>
            {Object.entries(FEEDBACK_REASONS).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
          </select>
        </label>
        <CityPick value={city} onChange={setCity} />
      </div>
      <PlaceFilter place={place} onClear={() => setPlace(null)} />
      {error ? <RetryPanel message="Couldn't load the feedback." onRetry={retry} /> : !data ? <p className="admin-loading">Loading…</p> : data.length === 0 ? (
        <p className="admin-muted">No feedback here yet.</p>
      ) : (
        <ul className="admin-reports">
          {data.map((f) => (
            <li key={f.id} className="card admin-report">
              <div className="admin-report__head">
                {f.place_id != null
                  ? <button type="button" className="admin-link" onClick={() => setPlace({ id: f.place_id, name: f.place_name || f.stop_title })}>{f.place_name || f.stop_title}</button>
                  : <strong>{f.stop ? f.stop_title || `Stop ${f.stop}` : 'Whole plan'}</strong>}
                <span className="tag">{f.rating === 'down' ? 'Thumbs down' : 'Thumbs up'}</span>
                {f.reasons.map((r) => <span key={r} className={`tag ${r === 'unsafe' ? 'badge badge--closed' : ''}`}>{FEEDBACK_REASONS[r] || r}</span>)}
                <span className="admin-muted">{f.city} · {when(f.updated_at)}</span>
              </div>
              {f.note && <p className="admin-report__details">“{f.note}”</p>}
              {f.trace_id && <p className="admin-muted admin-trace">Trace {f.trace_id}</p>}
            </li>
          ))}
        </ul>
      )}
    </>
  );
}

const VIEWS = { '': Dashboard, moderation: Moderation, 'city-requests': CityRequests, users: Users, audit: AuditLog,
  questions: Questions, feedback: FeedbackList };

export default function AdminPage() {
  const { section = '' } = useParams();
  const { api, signedIn, username } = useSession();
  // Keyed by the account, so a different sign-in is checked afresh.
  const [checked, setChecked] = useState({ account: null, role: null });
  const account = signedIn ? username : null;

  useEffect(() => {
    if (!account) return undefined;
    let live = true;
    api('/auth/me')
      .then((me) => live && setChecked({ account, role: me.role || 'user' }))
      .catch(() => live && setChecked({ account, role: 'user' }));
    return () => { live = false; };
  }, [account, api]);

  if (!account) return <NotFoundPage />;
  if (checked.account !== account) return <p className="admin-loading page">Loading…</p>;
  const role = checked.role;
  const current = SECTIONS.find((s) => s.slug === section);
  if (RANK[role] < RANK.moderator || !current) return <NotFoundPage />;

  const View = VIEWS[section];
  return (
    <div className="admin">
      <nav className="admin-nav" aria-label="Admin">
        <span className="eyebrow">Admin · {role}</span>
        <ul>
          {SECTIONS.map((s) => (
            <li key={s.slug}>
              {allowed(role, s)
                ? <NavLink end to={s.slug ? `/admin/${s.slug}` : '/admin'} className="admin-nav__link">{s.label}</NavLink>
                : <span className="admin-nav__link admin-nav__link--off" aria-disabled="true">{s.label}{s.soon ? ' · soon' : ''}</span>}
            </li>
          ))}
        </ul>
      </nav>
      <section className="admin-main">
        <h1 className="page-title">{current.label}</h1>
        {allowed(role, current) && View ? <View me={username} /> : <p className="admin-muted">This part of the portal isn't built yet.</p>}
      </section>
    </div>
  );
}
