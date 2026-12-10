import { useEffect, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { apiFetch } from "./api/client";
import { getSession } from "./api/auth";
import EventFooter from "./components/EventFooter";
import UserMenu from "./components/UserMenu";
import { applyTheme, isThemeChoice } from "./theme";
import {
  AlertTriangle,
  BarChart2,
  Briefcase,
  Camera,
  ChevronDown,
  FileText,
  History,
  type LucideIcon,
  MessageSquarePlus,
  Network,
  RefreshCw,
  Server,
  Settings as SettingsIcon,
  Sliders,
} from "lucide-react";
import PcdOpsMark from "./assets/PcdOpsMark";
import { BrowserRouter, Link, Navigate, Route, Routes, useLocation, useParams } from "react-router-dom";
import Anomaly from "./pages/Anomaly";
import Capacity from "./pages/Capacity";
import ChangeLog from "./pages/drift/ChangeLog";
import CapacityPlans from "./pages/CapacityPlans";
import Overcommit from "./pages/overcommit/Overcommit";
import Inventory from "./pages/Inventory";
import InventoryDetail from "./pages/inventory/Detail";
import Logs from "./pages/Logs";
import Reclamation from "./pages/reclamation/Reclamation";
import RightSizing from "./pages/rightsizing/RightSizing";
import RightSizingDetail from "./pages/rightsizing/RightSizingDetail";
import Snapshots from "./pages/Snapshots";
import Jobs from "./pages/Jobs";
import Topology from "./pages/Topology";
import Settings from "./pages/settings/Settings";
import Feedback from "./pages/Feedback";
import Preferences from "./pages/Preferences";
import Login from "./pages/Login";
import Setup from "./pages/Setup";

// ── Nav data types ─────────────────────────────────────────────────────────────

type NavChild = { path: string; label: string };
type NavLeaf  = {
  path:      string;
  label:     string;
  icon?:     LucideIcon;
  children?: NavChild[];
};
type NavSection = {
  id:    string;
  label: string;
  icon:  LucideIcon;
  items: NavLeaf[];
};

// ── Navigation sections ────────────────────────────────────────────────────────

const NAV_SECTIONS: NavSection[] = [
  {
    id: "infrastructure", label: "Infrastructure", icon: Server,
    items: [
      { path: "/",         label: "Inventory", icon: Server  },
      { path: "/topology", label: "Topology",  icon: Network },
      { path: "/changes",  label: "Config Changes", icon: History },
    ],
  },
  {
    id: "operations", label: "Operations", icon: RefreshCw,
    items: [
      { path: "/reclamation", label: "Reclamation",     icon: RefreshCw },
      { path: "/capacity",    label: "Capacity Planning", icon: BarChart2,
        children: [{ path: "/capacity/overcommit", label: "Overcommit" },
                   { path: "/capacity/plans", label: "Forecast Plans" }] },
      { path: "/rightsizing", label: "Right-Sizing",    icon: Sliders   },
      { path: "/snapshots",   label: "Snapshots",       icon: Camera    },
      { path: "/jobs",        label: "Automation",      icon: Briefcase },
    ],
  },
  {
    id: "insights", label: "AI Insights", icon: AlertTriangle,
    items: [
      { path: "/anomaly", label: "Anomaly", icon: AlertTriangle },
      { path: "/logs",    label: "Logs",    icon: FileText      },
    ],
  },
];

// ── Helpers ────────────────────────────────────────────────────────────────────

function isPathActive(path: string, pathname: string) {
  // Inventory is "/", and its detail pages live under /inventory/
  return path === "/" ? pathname === "/" || pathname.startsWith("/inventory/") : pathname.startsWith(path);
}

function sectionContainsActive(sec: NavSection, pathname: string) {
  return sec.items.some(item => isPathActive(item.path, pathname));
}

// ── Sidebar ────────────────────────────────────────────────────────────────────

function Sidebar() {
  const loc = useLocation();
  const { data: ver } = useQuery({
    queryKey: ["version"],
    queryFn: () => apiFetch<{ tag: string | null; commit: string }>("/system/version"),
    staleTime: Infinity,
  });
  const versionLabel = ver?.tag ?? (ver?.commit ? ver.commit : null);

  // Start with all sections containing the active path expanded
  const [expanded, setExpanded] = useState<Set<string>>(() => {
    const active = new Set<string>();
    for (const sec of NAV_SECTIONS) {
      if (sectionContainsActive(sec, loc.pathname)) active.add(sec.id);
    }
    return active;
  });

  // Expand section automatically when navigating into it
  useEffect(() => {
    setExpanded(prev => {
      const next = new Set(prev);
      for (const sec of NAV_SECTIONS) {
        if (sectionContainsActive(sec, loc.pathname)) next.add(sec.id);
      }
      return next;
    });
  }, [loc.pathname]);

  const toggle = (id: string) =>
    setExpanded(prev => {
      const next = new Set(prev);
      next.has(id) ? next.delete(id) : next.add(id);
      return next;
    });

  return (
    <nav className="sidebar">
      <div className="sidebar-brand">
        <div className="sidebar-mark"><PcdOpsMark size={36} /></div>
        <div className="brand-stack">
          <span className="brand-name">PCD Ops</span>
          <span className="brand-sub">Platform9</span>
          {versionLabel && <span style={{ fontSize: 10, color: "var(--gray-400)", marginTop: 1 }}>{versionLabel}</span>}
        </div>
      </div>

      <div className="sidebar-scroll">
        {NAV_SECTIONS.map(sec => {
          const isOpen    = expanded.has(sec.id);
          const hasActive = sectionContainsActive(sec, loc.pathname);

          return (
            <div key={sec.id} className="nav-group">
              {/* Section toggle button */}
              <button
                className={`nav-section-btn${hasActive ? " has-active" : ""}`}
                onClick={() => toggle(sec.id)}
              >
                <span className="nav-ico"><sec.icon size={14} /></span>
                <span>{sec.label}</span>
                <ChevronDown size={12} className={`chevron${isOpen ? " open" : ""}`} />
              </button>

              {/* Expanded items */}
              {isOpen && (
                <div className="nav-children">
                  {sec.items.map(item => {
                    const itemActive = isPathActive(item.path, loc.pathname);

                    // Settings-style: no icon → plain nav-child link
                    if (!item.icon) {
                      return (
                        <Link
                          key={item.path}
                          to={item.path}
                          className={`nav-child${itemActive ? " active" : ""}`}
                        >
                          {item.label}
                        </Link>
                      );
                    }

                    // Regular item with icon
                    return (
                      <div key={item.path}>
                        <Link
                          to={item.path}
                          className={`nav-item${itemActive ? " active" : ""}`}
                        >
                          <span className="nav-ico"><item.icon size={14} /></span>
                          <span>{item.label}</span>
                        </Link>
                        {/* Sub-children (e.g. What-If Plans under Capacity) */}
                        {item.children && itemActive && item.children.map(child => (
                          <Link
                            key={child.path}
                            to={child.path}
                            className={`nav-child${loc.pathname === child.path ? " active" : ""}`}
                            style={{ marginLeft: 26 }}
                          >
                            {child.label}
                          </Link>
                        ))}
                      </div>
                    );
                  })}
                </div>
              )}
            </div>
          );
        })}
      </div>

      <div className="sidebar-footer">
        <Link
          to="/settings"
          className={`sidebar-footer-link${loc.pathname.startsWith("/settings") ? " active" : ""}`}
        >
          <SettingsIcon size={14} />
          <span>Settings</span>
        </Link>
        <Link
          to="/feedback"
          className={`sidebar-footer-link${loc.pathname === "/feedback" ? " active" : ""}`}
        >
          <MessageSquarePlus size={14} />
          <span>Feedback</span>
        </Link>
      </div>
    </nav>
  );
}

// ── Shell ──────────────────────────────────────────────────────────────────────

function Shell({ backgroundFailed, user, project }: { backgroundFailed: boolean; user?: string; project?: string }) {
  const loc = useLocation();

  const crumb = (() => {
    if (loc.pathname === "/feedback") return "Feedback";
    if (loc.pathname === "/preferences") return "Preferences";
    if (loc.pathname.startsWith("/settings")) return "Settings";
    for (const sec of NAV_SECTIONS) {
      for (const item of sec.items) {
        // Check sub-children first
        if (item.children) {
          const child = item.children.find(c => c.path === loc.pathname);
          if (child) return `${item.label} / ${child.label}`;
        }
        // Check item itself
        if (isPathActive(item.path, loc.pathname)) return item.label;
      }
    }
    return "PCD Ops";
  })();

  return (
    <div className="shell">
      <header className="topbar">
        <div className="crumbs">
          <span>PCD Ops</span>
          <span className="sep">/</span>
          <span className="here">{crumb}</span>
        </div>
        <div className="topbar-spacer" />
        {user && <UserMenu user={user} project={project} />}
      </header>
      {backgroundFailed && (
        <div role="alert" style={{
          background: "var(--red-light)", color: "var(--red)", padding: "0.6rem 1.25rem",
          fontSize: 13, borderBottom: "1px solid var(--gray-200)",
        }}>
          Background access to PCD stopped working, so collection and scheduled jobs are paused.{" "}
          <Link to="/settings?tab=connection" style={{ color: "inherit", fontWeight: 600 }}>
            Re-authorize it
          </Link>
        </div>
      )}
      <main className="page">
        <Routes>
          <Route path="/"                  element={<Inventory />}       />
          <Route path="/inventory/:kind/:id" element={<InventoryDetail />} />
          <Route path="/topology"          element={<Topology />}        />
          <Route path="/changes"           element={<ChangeLog />}       />
          <Route path="/reclamation"       element={<Reclamation />}     />
          <Route path="/capacity"          element={<Capacity />}        />
          <Route path="/capacity/overcommit" element={<Overcommit />}  />
          <Route path="/capacity/plans"    element={<CapacityPlans />}   />
          <Route path="/rightsizing"       element={<RightSizing />}     />
          <Route path="/rightsizing/:id"   element={<RightSizingDetail />} />
          <Route path="/snapshots"         element={<Snapshots />}       />
          <Route path="/jobs"              element={<Jobs />}            />
          <Route path="/anomaly"           element={<Anomaly />}         />
          <Route path="/logs"              element={<Logs />}            />
          <Route path="/feedback"              element={<Feedback />}            />
          <Route path="/preferences"           element={<Preferences />}         />
          <Route path="/settings"              element={<Settings />}            />
          <Route path="/settings/:tab"         element={<SettingsRedirect />}    />
        </Routes>
      </main>
    </div>
  );
}

/** Old /settings/<page> links land on the matching tab. */
function SettingsRedirect() {
  const { tab = "" } = useParams();
  const id = tab === "updates" ? "software" : tab;
  return <Navigate to={`/settings?tab=${encodeURIComponent(id)}`} replace />;
}

// ── Auth gate ──────────────────────────────────────────────────────────────────

/** Every page needs a PCD login and finished setup (APPLIANCE_STANDARD §7.1, §7.7). */
function AuthGate() {
  const loc = useLocation();
  const { data: session, isError } = useQuery({
    queryKey: ["session"],
    queryFn: getSession,
    refetchInterval: 60_000,
  });
  // The theme saved to the account wins over this browser's copy (another browser may have changed it)
  const savedTheme = session?.theme;
  useEffect(() => { if (isThemeChoice(savedTheme)) applyTheme(savedTheme); }, [savedTheme]);
  if (isError) return <div className="empty"><div className="empty-title">PCD Ops isn't responding</div></div>;
  if (!session) return null;
  if (!session.connection_configured) return <Navigate to="/setup" replace />;
  if (!session.authenticated) {
    return <Navigate to={`/login?next=${encodeURIComponent(loc.pathname + loc.search)}`} replace />;
  }
  if (session.setup_required) return <Navigate to="/setup" replace />;
  return (
    <>
      <div className="app">
        <Sidebar />
        <Shell backgroundFailed={session.background === "failed"} user={session.user} project={session.project} />
      </div>
      <EventFooter />
    </>
  );
}

// ── App ────────────────────────────────────────────────────────────────────────

export default function App() {
  return (
    <BrowserRouter>
      <Routes>
        <Route path="/login" element={<Login />} />
        <Route path="/setup" element={<Setup />} />
        <Route path="*"      element={<AuthGate />} />
      </Routes>
    </BrowserRouter>
  );
}
