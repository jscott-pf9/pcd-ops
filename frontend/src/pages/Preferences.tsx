// User menu → Preferences: the signed-in user's own choices, saved to their account (they follow
// them to any browser), and who they're signed in as. App-wide settings are on the Settings page.
import { useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Link } from "react-router-dom";
import { apiFetch, errorDetail } from "../api/client";
import { saveTheme, THEME_CHOICES, type ThemeChoice, useThemeChoice } from "../theme";

interface Prefs {
  theme: ThemeChoice;
  account: {
    user: string; user_id: string; project: string; project_id: string; roles: string[];
    auth_url: string; token_expires: string; session_idle_hours: number; session_max_hours: number;
    session_started: number;
  };
}

export default function Preferences() {
  const qc = useQueryClient();
  const { data, error } = useQuery({ queryKey: ["preferences"], queryFn: () => apiFetch<Prefs>("/preferences") });
  const choice = useThemeChoice();
  const [status, setStatus] = useState<string>("");

  async function pick(t: ThemeChoice) {
    setStatus("");
    try {
      await saveTheme(t);
      setStatus("Saved.");
      qc.invalidateQueries({ queryKey: ["preferences"] });
    } catch (e) {
      setStatus(`Not saved: ${errorDetail(e)}`);
    }
  }

  const a = data?.account;
  const ends = a ? new Date(Math.min(
    (a.session_started + a.session_max_hours * 3600) * 1000, Date.parse(a.token_expires))) : null;
  return (
    <div style={{ maxWidth: 820 }}>
      <h1>Preferences</h1>
      <p className="page-subtitle">
        Your own choices. They're saved to your account and follow you to any browser.
        Settings for everyone are on the <Link to="/settings">Settings</Link> page.
      </p>
      {error && <p className="text-danger">{errorDetail(error)}</p>}

      <div className="card" style={{ marginBottom: 16 }}>
        <div className="card-header"><span className="card-title">Appearance</span>
          {status && <span className={status === "Saved." ? "text-success" : "text-danger"} style={{ fontSize: 12 }}>{status}</span>}
        </div>
        <div className="card-body">
          <div className="form-label">Theme</div>
          <div className="pref-choices" role="radiogroup" aria-label="Theme">
            {THEME_CHOICES.map(t => (
              <label key={t.id} className="pref-choice">
                <input type="radio" name="theme" value={t.id} checked={choice === t.id} onChange={() => pick(t.id)} />
                <span className={`pref-swatch pref-swatch-${t.id}`} aria-hidden="true" />
                <span><b>{t.label}</b><span className="form-hint">{t.hint}</span></span>
              </label>
            ))}
          </div>
          <span className="form-hint" style={{ marginTop: 10 }}>The theme buttons in the user menu (top right) save this too.</span>
        </div>
      </div>

      <div className="card">
        <div className="card-header"><span className="card-title">Account</span></div>
        <div className="card-body">
          {a ? (
            <dl className="pref-facts">
              <dt>User</dt><dd><span className="text-mono">{a.user}</span> <span className="text-muted text-mono" style={{ fontSize: 11 }}>{a.user_id}</span></dd>
              <dt>Signed in with</dt><dd>Your PCD (Keystone) account at <span className="text-mono">{a.auth_url}</span></dd>
              <dt>Project</dt><dd>{a.project} <span className="text-muted text-mono" style={{ fontSize: 11 }}>{a.project_id}</span></dd>
              <dt>Roles</dt><dd>{a.roles.join(", ")}</dd>
              <dt>Session</dt><dd>
                Ends after {a.session_idle_hours} hours idle, and by {ends?.toLocaleString()} at the latest
                (PCD's token, or {a.session_max_hours} hours after you signed in).
              </dd>
            </dl>
          ) : <p className="text-muted">Loading…</p>}
          <span className="form-hint" style={{ marginTop: 12 }}>
            Your password is PCD's: change it in PCD. PCD Ops never stores it.
          </span>
        </div>
      </div>
    </div>
  );
}
