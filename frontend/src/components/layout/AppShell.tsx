import { useEffect, useRef } from "react";
import { NavLink, Outlet, useLocation } from "react-router-dom";
import { useAuth } from "../../auth/context";
import { useNow } from "../../hooks/useNow";
import { ROUTES } from "../../routes";
import { formatLocalClock, formatLocalDate, formatRemaining, formatRole, toLocalIsoDate } from "../../utils/format";
import type { Permission } from "../../api/types";
import { Icon, type IconName } from "../ui/Icon";
import { BrandMark } from "./BrandMark";

interface NavItem {
  to: string;
  label: string;
  icon: IconName;
  /** Shown only with this permission (the API enforces it regardless). */
  permission?: Permission;
}

const NAV_ITEMS: ReadonlyArray<NavItem> = [
  { to: ROUTES.dashboard, label: "Dashboard", icon: "grid" },
  { to: ROUTES.cases, label: "Case investigations", icon: "folder" },
  { to: ROUTES.intelligence, label: "Fraud intelligence", icon: "gauge" },
  { to: ROUTES.models, label: "Model intelligence", icon: "layers" },
  { to: ROUTES.status, label: "System status", icon: "pulse" },
];

const ACCOUNT_ITEMS: ReadonlyArray<NavItem> = [
  { to: ROUTES.account, label: "Account security", icon: "lock" },
  { to: ROUTES.admin, label: "Administration", icon: "users", permission: "users:manage" },
];

function currentSectionLabel(pathname: string): string | null {
  const match = [...NAV_ITEMS, ...ACCOUNT_ITEMS].find((item) => pathname === item.to || pathname.startsWith(`${item.to}/`));
  return match ? match.label : null;
}

function navLinks(items: ReadonlyArray<NavItem>) {
  return items.map((item) => (
    <NavLink key={item.to} to={item.to} className={({ isActive }) => (isActive ? "nav__link nav__link--active" : "nav__link")}>
      <Icon name={item.icon} />
      <span>{item.label}</span>
    </NavLink>
  ));
}

function initials(name: string): string {
  const parts = name.trim().split(/\s+/).filter(Boolean);
  return (parts.length > 1 ? `${parts[0]![0]}${parts[parts.length - 1]![0]}` : name.slice(0, 2)).toUpperCase();
}

export function AppShell() {
  const { investigator, expiresAt, logout } = useAuth();
  const location = useLocation();
  const navRef = useRef<HTMLElement>(null);
  // On narrow screens the nav scrolls sideways: keep the current section in view after navigating.
  useEffect(() => {
    navRef.current?.querySelector<HTMLElement>(".nav__link--active")?.scrollIntoView?.({ block: "nearest", inline: "nearest" });
  }, [location.pathname]);
  const now = useNow(30_000);
  const section = currentSectionLabel(location.pathname);
  const permissions = investigator?.permissions ?? [];
  const restricted = Boolean(investigator?.restriction);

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
        <nav className="nav" aria-label="Workspace" ref={navRef}>
          {!restricted && (
            <>
              <p className="nav__heading">Workspace</p>
              {navLinks(NAV_ITEMS)}
            </>
          )}
          <p className="nav__heading">Account</p>
          {navLinks(ACCOUNT_ITEMS.filter((item) => !item.permission || (!restricted && permissions.includes(item.permission))))}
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
