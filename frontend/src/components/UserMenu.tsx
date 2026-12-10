// Top right: who is signed in, the theme, Preferences and Sign out (as in PCD VDI).
import { useEffect, useRef, useState } from "react";
import { Link } from "react-router-dom";
import { ChevronDown, LogOut, SlidersHorizontal } from "lucide-react";
import { logout } from "../api/auth";
import { saveTheme, THEME_CHOICES, useThemeChoice } from "../theme";

export default function UserMenu({ user, project }: { user: string; project?: string }) {
  const [open, setOpen] = useState(false);
  const ref = useRef<HTMLDivElement>(null);
  const btn = useRef<HTMLButtonElement>(null);
  const choice = useThemeChoice();

  // Close on a click outside, or Escape (focus back on the button)
  useEffect(() => {
    if (!open) return;
    const click = (e: MouseEvent) => { if (!ref.current?.contains(e.target as Node)) setOpen(false); };
    const key = (e: KeyboardEvent) => { if (e.key === "Escape") { setOpen(false); btn.current?.focus(); } };
    document.addEventListener("mousedown", click);
    document.addEventListener("keydown", key);
    return () => { document.removeEventListener("mousedown", click); document.removeEventListener("keydown", key); };
  }, [open]);

  const initial = (user[0] ?? "?").toUpperCase();
  return (
    <div ref={ref} className={`user-menu${open ? " open" : ""}`}>
      <button ref={btn} type="button" className="user-menu-btn" aria-haspopup="menu" aria-expanded={open}
        aria-label={`Account menu for ${user}`} onClick={() => setOpen(o => !o)}>
        <span className="user-avatar" aria-hidden="true">{initial}</span>
        <span className="user-menu-name">{user}</span>
        <ChevronDown size={14} className="user-menu-chev" aria-hidden="true" />
      </button>
      {open && (
        <div className="user-menu-panel" role="menu">
          <div className="um-head">
            <span className="user-avatar" aria-hidden="true">{initial}</span>
            <div style={{ minWidth: 0 }}>
              <div className="um-name">{user}</div>
              <div className="um-role">PCD admin{project ? ` · ${project}` : ""}</div>
            </div>
          </div>
          <div className="um-section">
            <div className="um-label" id="um-theme-label">Theme</div>
            <div className="seg" role="radiogroup" aria-labelledby="um-theme-label">
              {THEME_CHOICES.map(t => (
                <button key={t.id} type="button" role="radio" aria-checked={choice === t.id} title={t.hint}
                  onClick={() => { saveTheme(t.id).catch(() => { /* applied here; saving can retry later */ }); }}>
                  {t.label}
                </button>
              ))}
            </div>
          </div>
          <div className="um-list">
            <Link className="um-item" role="menuitem" to="/preferences" onClick={() => setOpen(false)}>
              <SlidersHorizontal size={16} aria-hidden="true" /> Preferences
            </Link>
          </div>
          <div className="um-list um-foot">
            <button className="um-item" role="menuitem" type="button"
              onClick={() => logout().finally(() => window.location.assign("/login"))}>
              <LogOut size={16} aria-hidden="true" /> Sign out
            </button>
          </div>
        </div>
      )}
    </div>
  );
}
