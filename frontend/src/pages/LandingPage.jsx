import { Link } from "react-router-dom";
import BackendStatus from "../components/BackendStatus.jsx";

export default function LandingPage() {
  return (
    <main className="landing">
      <header className="site-header">
        <Link className="wordmark" to="/">CourtSide</Link>
        <nav aria-label="Account navigation">
          <Link className="text-link" to="/login">Log in</Link>
          <Link className="button button-small" to="/register">Register</Link>
        </nav>
      </header>
      <section className="hero">
        <p className="eyebrow">SPORTS VENUE &amp; EQUIPMENT BOOKING</p>
        <h1>Make room<br />for your next game.</h1>
        <p className="hero-copy">
          A student-first place to explore sports venues and plan your time on court.
        </p>
        <div className="hero-actions">
          <Link className="button" to="/register">Get started</Link>
          <Link className="text-link" to="/login">Already a member? Log in</Link>
        </div>
        <BackendStatus />
      </section>
      <footer>Team 05 · Theme 10 · Project skeleton</footer>
    </main>
  );
}
