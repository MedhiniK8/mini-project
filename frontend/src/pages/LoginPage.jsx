import { useState } from "react";
import { Link, useLocation, useNavigate } from "react-router-dom";
import { apiRequest } from "../api.js";
import { useAdminAuth } from "../adminAuth.jsx";
import { useAuth } from "../auth.jsx";

export default function LoginPage() {
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const {
    acceptSession: acceptStudentSession,
    clearSession: clearStudentSession,
    authError,
  } = useAuth();
  const {
    acceptSession: acceptAdminSession,
    clearSession: clearAdminSession,
  } = useAdminAuth();
  const location = useLocation();
  const navigate = useNavigate();

  async function submit(event) {
    event.preventDefault();
    setError("");
    setSubmitting(true);
    try {
      const session = await apiRequest("/api/auth/common-login", {
        method: "POST",
        body: { email, password },
      });
      setPassword("");
      const requestedPath = location.state?.from;
      const isInternalPath = typeof requestedPath === "string"
        && requestedPath.startsWith("/")
        && !requestedPath.startsWith("//");
      if (session.account_type === "admin") {
        clearStudentSession();
        acceptAdminSession(session);
        const adminPath = isInternalPath
          && (requestedPath === "/admin" || requestedPath.startsWith("/admin/"))
          ? requestedPath
          : "/admin";
        navigate(adminPath, { replace: true });
      } else if (session.account_type === "student") {
        clearAdminSession();
        acceptStudentSession(session);
        const studentPath = isInternalPath
          && requestedPath !== "/admin"
          && !requestedPath.startsWith("/admin/")
          ? requestedPath
          : "/";
        navigate(studentPath, { replace: true });
      } else {
        throw new Error("The server returned an invalid account role.");
      }
    } catch (loginError) {
      setError(loginError.message);
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <main className="auth-page">
      <header className="auth-header"><Link className="auth-brand" to="/">Court<span>Side</span></Link><span>ACCOUNT ACCESS</span></header>
      <section className="auth-visual" aria-label="Sports booking"><div>
          <p className="eyebrow">SPORTS VENUE &amp; EQUIPMENT BOOKING</p>
          <h1>Good games<br />start here.</h1>
          <p>Sign in to book configured courts, check availability and manage your reservations.</p>
        </div><span className="auth-court-mark" aria-hidden="true">01 <i /> 06</span>
      </section>
      <section className="auth-form-panel">
        <div className="auth-form-content">
          <p className="eyebrow">ACCOUNT LOGIN</p>
          <h2>Log in</h2>
          <p className="auth-intro">Sign in to continue to CourtSide.</p>
          {authError && <p className="form-message form-error" role="alert">{authError}</p>}
          {location.state?.notice && <p className="form-message" role="status">{location.state.notice}</p>}
          <form onSubmit={submit}>
            <label className="form-field">
              <span>Email</span>
              <input
                type="email"
                name="email"
                autoComplete="email"
                value={email}
                onChange={(event) => setEmail(event.target.value)}
                required
              />
            </label>
            <label className="form-field">
              <span>Password</span>
              <input
                type="password"
                name="password"
                autoComplete="current-password"
                value={password}
                onChange={(event) => setPassword(event.target.value)}
                required
              />
            </label>
            {error && <p className="form-message form-error" role="alert">{error}</p>}
            <button className="button auth-submit" type="submit" disabled={submitting}>
              {submitting ? "Signing in…" : "Log in"}
            </button>
          </form>
          <p className="auth-switch">
            New to CourtSide? <Link to="/register">Create an account</Link>
          </p>
          <p className="auth-switch">
            <Link to="/admin/register">Register an administrator</Link>
          </p>
          <Link className="back-home-link" to="/">← Back to CourtSide</Link>
        </div>
      </section>
    </main>
  );
}
