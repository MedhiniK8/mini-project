import { Link } from "react-router-dom";
import SiteShell from "../components/SiteShell.jsx";

export default function AboutPage() {
  return (
    <SiteShell>
      <main className="content-page about-page">
        <p className="eyebrow">ABOUT COURTSIDE</p>
        <h1>More time for the game.</h1>
        <p>
          CourtSide is a student-focused sports venue and equipment booking system.
          It brings sports discovery, court availability, booking management, and
          optional equipment requests into one place.
        </p>
        <p>
          Availability is based on facility information configured in the system.
          Courts without operating hours, capacity, or inventory configured are
          shown as needing setup rather than displaying assumed availability.
        </p>
        <Link className="button" to="/booking">Explore Court Booking</Link>
      </main>
    </SiteShell>
  );
}
