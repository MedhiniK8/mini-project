import { useState } from "react";
import { Link, useLocation, useNavigate } from "react-router-dom";
import { useAuth } from "../auth.jsx";

export default function LoginPage() {
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const { login, authError } = useAuth();
  const location = useLocation();
  const navigate = useNavigate();

  async function submit(event) {
    event.preventDefault();
    setError("");
    setSubmitting(true);
    try {
      await login(email, password);
      setPassword("");
      const requestedPath = location.state?.from;
      navigate(
        typeof requestedPath === "string" && requestedPath.startsWith("/")
          ? requestedPath
          : "/my-bookings",
        { replace: true },
      );
    } catch (loginError) {
      setError(loginError.message);
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <main className="auth-page">
      <section className="auth-visual" aria-label="Sports booking">
        <Link className="auth-brand" to="/">CourtSide</Link>
        <div>
          <p className="eyebrow">SPORTS VENUE &amp; EQUIPMENT BOOKING</p>
          <h1>Make room<br />for your next game.</h1>
          <p>Your next game starts with the right court.</p>
        </div>
      </section>
      <section className="auth-form-panel">
        <div className="auth-form-content">
          <p className="eyebrow">STUDENT ACCOUNT</p>
          <h2>Log in</h2>
          <p className="auth-intro">Sign in to manage your bookings.</p>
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
          <Link className="back-home-link" to="/">Back to Home</Link>
        </div>
      </section>
    </main>
  );
}
