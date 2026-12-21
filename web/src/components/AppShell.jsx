import { useEffect, useRef, useState } from 'react';
import { Link } from 'react-router';
import { Compass, Sparkles, History, Heart, LogIn, LogOut, Moon, Sun, SunMoon, Trash2 } from 'lucide-react';
import Logo from './Logo';
import CityPicker from './CityPicker';
import { useLook } from '../state/contexts';

// id is the first part of the tab's path (/history/12 is the History tab).
const TABS = [
  { id: 'discover', path: '/discover', label: 'Discover', Icon: Compass },
  { id: 'plan', path: '/plan', label: 'Plan', Icon: Sparkles },
  { id: 'history', path: '/history', label: 'History', Icon: History },
  { id: 'favorites', path: '/favorites', label: 'Favorites', Icon: Heart },
];

const LOOK_BUTTON = {
  auto: { Icon: SunMoon, now: 'automatic, dark for a Night out', next: 'day' },
  day: { Icon: Sun, now: 'day', next: 'night' },
  night: { Icon: Moon, now: 'night', next: 'automatic' },
};

function LookButton() {
  const { look, cycleLook } = useLook();
  const { Icon, now, next } = LOOK_BUTTON[look];
  const label = `Look: ${now}. Change to ${next}`;
  return (
    <button type="button" className="look-btn" aria-label={label} title={label} onClick={cycleLook}>
      <Icon size={20} aria-hidden="true" />
    </button>
  );
}

function AccountMenu({ username, onLogout, onDeleteAccount }) {
  const [open, setOpen] = useState(false);
  const ref = useRef(null);

  useEffect(() => {
    if (!open) return undefined;
    const onDown = (e) => { if (ref.current && !ref.current.contains(e.target)) setOpen(false); };
    const onKey = (e) => { if (e.key === 'Escape') setOpen(false); };
    document.addEventListener('mousedown', onDown);
    document.addEventListener('keydown', onKey);
    return () => {
      document.removeEventListener('mousedown', onDown);
      document.removeEventListener('keydown', onKey);
    };
  }, [open]);

  return (
    <div className="account" ref={ref}>
      <button
        type="button"
        className="avatar"
        aria-label={`Account: ${username}`}
        aria-haspopup="menu"
        aria-expanded={open}
        onClick={() => setOpen((o) => !o)}
      >
        {(username || '?').charAt(0)}
      </button>
      {open && (
        <div className="menu" role="menu">
          <div className="menu__header">
            <div className="muted" style={{ fontSize: 13 }}>Signed in as</div>
            <div className="menu__name">{username}</div>
          </div>
          <button type="button" role="menuitem" className="menu__item" onClick={() => { setOpen(false); onLogout(); }}>
            <LogOut size={18} aria-hidden="true" /> Log out
          </button>
          <button type="button" role="menuitem" className="menu__item menu__item--danger" onClick={() => { setOpen(false); onDeleteAccount(); }}>
            <Trash2 size={18} aria-hidden="true" /> Delete account
          </button>
        </div>
      )}
    </div>
  );
}

// onNavigate(path). Without a username (signed out) it offers Sign in instead of the account menu.
// cityControl: { city, onCityChange, onRequestCity } for the app-wide city (#166).
export function TopBar({ activeTab, onNavigate, savedCount, username, onLogout, onLogin, cityControl }) {
  return (
    <header className="topbar">
      <div className="topbar__inner">
        <a
          href="/discover"
          className="wordmark"
          onClick={(e) => { e.preventDefault(); onNavigate('/discover'); }}
        >
          <Logo />
        </a>
        {cityControl && (
          <div className="topbar__city">
            <span className="sr-only" id="topbar-city-label">City</span>
            <CityPicker
              value={cityControl.city}
              onChange={cityControl.onCityChange}
              onRequestCity={cityControl.onRequestCity}
              labelledBy="topbar-city-label"
            />
          </div>
        )}
        <nav className="topnav" aria-label="Main">
          {TABS.map(({ id, path, label, Icon }) => (
            <button
              key={id}
              type="button"
              className="topnav__link"
              aria-current={activeTab === id ? 'page' : undefined}
              onClick={() => onNavigate(path)}
            >
              <Icon size={18} aria-hidden="true" />
              {label}
              {id === 'favorites' && savedCount > 0 && <span className="count-badge">{savedCount}</span>}
            </button>
          ))}
        </nav>
        <LookButton />
        {username ? (
          <AccountMenu username={username} onLogout={onLogout} onDeleteAccount={() => onNavigate('/account/delete')} />
        ) : (
          <button type="button" className="btn btn--primary" onClick={onLogin}>
            <LogIn size={18} aria-hidden="true" /> Sign in
          </button>
        )}
      </div>
    </header>
  );
}

export function BottomNav({ activeTab, onNavigate, savedCount }) {
  return (
    <nav className="bottomnav" aria-label="Main">
      {TABS.map(({ id, path, label, Icon }) => (
        <button
          key={id}
          type="button"
          className="bottomnav__link"
          aria-current={activeTab === id ? 'page' : undefined}
          onClick={() => onNavigate(path)}
        >
          <Icon size={22} aria-hidden="true" />
          {label}
          {id === 'favorites' && savedCount > 0 && <span className="bottomnav__badge">{savedCount}</span>}
        </button>
      ))}
    </nav>
  );
}

// The data and guides the app uses (app/data/sources.yaml, ADR 0007).
// tests/test_sources.py checks every source's credit is here.
const DATA_CREDITS = [
  { name: 'Overture Maps Foundation', url: 'https://overturemaps.org/' },
  { name: 'Foursquare', url: 'https://opensource.foursquare.com/os-places/' },
  { name: 'Wikivoyage', url: 'https://en.wikivoyage.org/' },
  { name: 'Wikipedia', url: 'https://en.wikipedia.org/' },
  { name: 'Open-Meteo', url: 'https://open-meteo.com/' },
  { name: 'Google', url: 'https://www.google.com/maps' },
];

export function Footer() {
  return (
    <footer className="footer">
      <div className="footer__inner">
        <Logo className="footer__logo" />
        <span>Plan your day on a budget · © {new Date().getFullYear()}</span>
        <Link to="/account/delete" className="footer__link">Delete your account</Link>
        <p className="footer__credits">
          Data and guides:{' '}
          {DATA_CREDITS.map((credit, index) => (
            <span key={credit.name}>
              <a href={credit.url} target="_blank" rel="noopener noreferrer">{credit.name}</a>
              {index < DATA_CREDITS.length - 1 ? ', ' : ''}
            </span>
          ))}
        </p>
      </div>
    </footer>
  );
}
