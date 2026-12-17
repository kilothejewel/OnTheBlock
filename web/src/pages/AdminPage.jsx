import { useCallback, useEffect, useState } from 'react';
import { NavLink, useParams } from 'react-router';
import { RetryPanel } from '../components/Feedback';
import { NotFoundPage } from './Pages';
import { useSession, useToast } from '../state/contexts';

// The admin portal (#177): staff only. The server checks every /admin route
// (#176); this page only decides what to show. Anyone without a moderator or
// admin role sees the ordinary not-found page, so the portal isn't advertised.

const SECTIONS = [
  { slug: '', label: 'Dashboard', role: 'moderator' },
  { slug: 'moderation', label: 'Moderation', soon: true },
  { slug: 'places', label: 'Places', soon: true },
  { slug: 'trending', label: 'Trending', soon: true },
  { slug: 'cities', label: 'Cities', soon: true },
  { slug: 'city-requests', label: 'City requests', role: 'moderator' },
  { slug: 'feedback', label: 'Feedback', soon: true },
  { slug: 'questions', label: 'Questions', soon: true },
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

const VIEWS = { '': Dashboard, 'city-requests': CityRequests, users: Users, audit: AuditLog };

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
