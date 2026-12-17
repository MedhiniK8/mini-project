import { Link } from "react-router-dom";
import SiteShell from "../components/SiteShell.jsx";

export default function AboutPage() {
  return (
    <SiteShell>
      <main className="content-page about-page">
        <section className="about-hero">
          <div><p className="eyebrow">ABOUT COURTSIDE</p><h1>More time for<br />the game.</h1></div>
          <div className="about-hero-copy"><p>CourtSide brings sports discovery, court availability, booking management and optional equipment requests into one place.</p><Link className="button" to="/booking">Explore Court Booking <span aria-hidden="true">→</span></Link></div>
          <span className="about-mark" aria-hidden="true">CS</span>
        </section>
        <section className="about-details">
          <div><p className="eyebrow">HOW IT WORKS</p><h2>Choose your sport.<br />Find your time.</h2></div>
          <div><p>Availability reflects the facility configuration and current bookings. Choose a free interval, enter your details and review your request before confirming.</p><p>Optional equipment is checked against inventory for the selected interval. Courts that need capacity, schedule or inventory setup are identified in the booking experience instead of showing assumed availability.</p></div>
        </section>
        <div className="about-sport-strip"><span>Basketball</span><span>Badminton</span><span>Table Tennis</span><span>Squash</span><span>Volleyball</span><span>Kabaddi</span></div>
      </main>
    </SiteShell>
  );
}
