import { NavLink, Outlet, useLocation } from "react-router-dom";
import { useAuth } from "../../auth/context";
import { useNow } from "../../hooks/useNow";
import { ROUTES } from "../../routes";
import { formatLocalClock, formatLocalDate, formatRemaining, formatRole, toLocalIsoDate } from "../../utils/format";
import { Icon, type IconName } from "../ui/Icon";
import { BrandMark } from "./BrandMark";

const NAV_ITEMS: ReadonlyArray<{ to: string; label: string; icon: IconName }> = [
  { to: ROUTES.dashboard, label: "Dashboard", icon: "grid" },
  { to: ROUTES.cases, label: "Case investigations", icon: "folder" },
  { to: ROUTES.intelligence, label: "Fraud intelligence", icon: "gauge" },
  { to: ROUTES.status, label: "System status", icon: "pulse" },
];

function currentSectionLabel(pathname: string): string | null {
  const match = NAV_ITEMS.find((item) => pathname === item.to || pathname.startsWith(`${item.to}/`));
  return match ? match.label : null;
}

function initials(name: string): string {
  const parts = name.trim().split(/\s+/).filter(Boolean);
  return (parts.length > 1 ? `${parts[0]![0]}${parts[parts.length - 1]![0]}` : name.slice(0, 2)).toUpperCase();
}

export function AppShell() {
  const { investigator, expiresAt, logout } = useAuth();
  const location = useLocation();
  const now = useNow(30_000);
  const section = currentSectionLabel(location.pathname);

  return (
    <div className="shell">
      <a className="skip-link" href="#main-content">
        Skip to content
      </a>
      <aside className="shell__sidebar" aria-label="Primary">
        <div className="brand">
          <BrandMark size={34} />
          <div>
            <p className="brand__name">CyberMule X</p>
            <p className="brand__tagline">Investigation Console</p>
          </div>
        </div>
        <nav className="nav" aria-label="Workspace">
          <p className="nav__heading">Workspace</p>
          {NAV_ITEMS.map((item) => (
            <NavLink key={item.to} to={item.to} className={({ isActive }) => (isActive ? "nav__link nav__link--active" : "nav__link")}>
              <Icon name={item.icon} />
              <span>{item.label}</span>
            </NavLink>
          ))}
        </nav>
        <div className="sidebar-notice">
          <Icon name="shield" />
          <p>Synthetic data only. No real banking systems are connected; every response action is simulated.</p>
        </div>
      </aside>

      <div className="shell__main">
        <header className="topbar">
          <div className="topbar__context">
            <p className="topbar__trail">
              <span className="topbar__crumb">CyberMule X</span>
              {section && (
                <>
                  <span className="topbar__sep" aria-hidden="true">/</span>
                  <span className="topbar__section" aria-current="page">{section}</span>
                </>
              )}
            </p>
            <time className="topbar__date" dateTime={toLocalIsoDate(now)}>
              {formatLocalDate(now)}
            </time>
          </div>
          <div className="topbar__session" aria-live="off">
            {expiresAt !== null && (
              <span className="chip chip--session" title="The session ends automatically when the access token expires.">
                <span className="chip__pulse" aria-hidden="true" />
                Session ends {formatLocalClock(expiresAt)}
                <span className="chip__muted"> · {formatRemaining(expiresAt, now)} left</span>
              </span>
            )}
          </div>
          {investigator && (
            <div className="topbar__user">
              <span className="avatar" aria-hidden="true">{initials(investigator.full_name)}</span>
              <span className="topbar__identity">
                <span className="topbar__name">{investigator.full_name}</span>
                <span className="topbar__role">{formatRole(investigator.role)}</span>
              </span>
              <button type="button" className="btn btn--ghost btn--small" onClick={() => logout("You have signed out.")}>
                Sign out
              </button>
            </div>
          )}
        </header>
        <main className="content" id="main-content" tabIndex={-1}>
          {/* Keyed by path so each navigation replays the page-enter transition. */}
          <div className="page" key={location.pathname} data-testid="page-transition">
            <Outlet />
          </div>
        </main>
      </div>
    </div>
  );
}
