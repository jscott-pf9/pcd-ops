import { useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Navigate, useNavigate, useSearchParams } from "react-router-dom";
import { AlertCircle, ArrowRight, Eye, EyeOff, Lock, User } from "lucide-react";
import { getSession, login } from "../api/auth";
import { errorDetail, safeNext } from "../api/client";
import PcdOpsMark from "../assets/PcdOpsMark";

/** The dark "neon" sign-in frame (as in PCD VDI): the PCD Ops mark beside the card on the
 *  login page, the card alone for setup. Always dark, whatever the theme. */
export function AuthPage({ title, eyebrow = "Platform9 Private Cloud Director", sub, hero = false,
  width = 420, children }: {
  title: string; eyebrow?: string; sub?: string; hero?: boolean; width?: number; children: React.ReactNode;
}) {
  return (
    <div className="login-body">
      <div className="login-bg" aria-hidden="true">
        <span className="login-orb login-orb-a" />
        <span className="login-orb login-orb-b" />
        <span className="login-grid" />
      </div>
      <main className={`login-shell${hero ? "" : " single"}`}
        style={hero ? undefined : { gridTemplateColumns: `minmax(0, ${width}px)` }}>
        {hero && (
          <section className="login-hero" aria-label="PCD Ops">
            <div className="login-mark"><PcdOpsMark size={132} /></div>
            <div className="login-wordmark">PCD Ops</div>
            <p className="login-tagline">
              Day-to-day operations for Private Cloud Director: capacity, right-sizing,
              reclamation and what changed.
            </p>
            <div className="login-pills" aria-hidden="true">
              <span>Inventory</span><span>Capacity</span><span>Right-Sizing</span><span>Reclamation</span>
            </div>
          </section>
        )}
        <section className="login-panel" aria-labelledby="login-heading">
          <div className="login-card">
            {!hero && <div style={{ marginBottom: 14 }}><PcdOpsMark size={40} /></div>}
            <div className="login-eyebrow">{eyebrow}</div>
            <h1 className="login-heading" id="login-heading">{title}</h1>
            {sub && <p className="login-sub">{sub}</p>}
            <div style={{ marginTop: sub ? 0 : 18 }}>{children}</div>
          </div>
          <div className="login-foot">Platform9 · PCD Ops</div>
        </section>
      </main>
    </div>
  );
}

export default function Login() {
  const [params] = useSearchParams();
  const navigate = useNavigate();
  const qc = useQueryClient();
  const next = safeNext(params.get("next"));
  const { data: session } = useQuery({ queryKey: ["session"], queryFn: getSession });
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [domain, setDomain] = useState("Default");
  const [editDomain, setEditDomain] = useState(false);
  const [reveal, setReveal] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  if (session?.authenticated) return <Navigate to={next} replace />;
  if (session && !session.connection_configured) return <Navigate to="/setup" replace />;

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError("");
    try {
      const res = await login(username, password, domain.trim() || "Default");
      setPassword("");
      await qc.invalidateQueries();
      navigate(res.setup_required ? "/setup" : next, { replace: true });
    } catch (err) {
      setError(errorDetail(err));
    } finally {
      setBusy(false);
    }
  }

  return (
    <AuthPage hero title="Welcome back" sub="Sign in with your PCD account.">
      {error && (
        <div className="login-error" role="alert">
          <AlertCircle size={16} aria-hidden="true" /><span>{error}</span>
        </div>
      )}
      <form className="login-form" onSubmit={submit}>
        <label className="login-field">
          <span className="login-label">Username</span>
          <span className="login-input-wrap">
            <User aria-hidden="true" />
            <input className="login-input" autoComplete="username" autoFocus required spellCheck={false}
              autoCapitalize="none" value={username} onChange={e => setUsername(e.target.value)} />
          </span>
        </label>
        <label className="login-field">
          <span className="login-label">Password</span>
          <span className="login-input-wrap">
            <Lock aria-hidden="true" />
            <input className="login-input" type={reveal ? "text" : "password"} autoComplete="current-password"
              required value={password} onChange={e => setPassword(e.target.value)} />
            <button className="login-reveal" type="button" aria-pressed={reveal}
              aria-label={reveal ? "Hide password" : "Show password"} onClick={() => setReveal(r => !r)}>
              {reveal ? <EyeOff aria-hidden="true" /> : <Eye aria-hidden="true" />}
            </button>
          </span>
        </label>
        {editDomain ? (
          <label className="login-field">
            <span className="login-label">Domain</span>
            <span className="login-input-wrap">
              <input className="login-input" style={{ paddingLeft: 14 }} autoFocus spellCheck={false}
                value={domain} onChange={e => setDomain(e.target.value)} />
            </span>
          </label>
        ) : (
          <div className="login-domain">
            Domain: <strong>{domain || "Default"}</strong> ·{" "}
            <button type="button" className="login-link" onClick={() => setEditDomain(true)}>change</button>
          </div>
        )}
        <button className={`login-submit${busy ? " is-loading" : ""}`} type="submit" disabled={busy}>
          <span>{busy ? "Signing in…" : "Sign in"}</span>
          <ArrowRight aria-hidden="true" />
        </button>
      </form>
      <p className="login-note">You need the admin role in the project PCD Ops was installed into.</p>
    </AuthPage>
  );
}
