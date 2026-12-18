import { useEffect, useState } from "react";
import { Link, useLocation } from "react-router-dom";
import { apiRequest } from "../api.js";
import { useAuth } from "../auth.jsx";
import SiteShell from "../components/SiteShell.jsx";

const sportOrder = ["Basketball", "Badminton", "Table Tennis", "Squash", "Volleyball", "Kabaddi"];
const initialEquipmentCounts = {
  Basketball: ["Basketballs", 9],
  Badminton: ["Badminton Equipment Sets", 2],
  "Table Tennis": ["Table Tennis Equipment Sets", 3],
  Squash: ["Squash Equipment Sets", 2],
  Volleyball: ["Volleyballs", 1],
  Kabaddi: ["No equipment", 0],
};

function resourceLabel(sport, number) {
  return sport === "Table Tennis" ? `Table ${number}` : `Court ${number}`;
}

function formatDate(value) {
  return new Intl.DateTimeFormat(undefined, {
    weekday: "long", month: "long", day: "numeric", timeZone: "Asia/Kolkata",
  }).format(new Date(value));
}

function formatTime(value) {
  return new Intl.DateTimeFormat(undefined, {
    hour: "numeric", minute: "2-digit", timeZone: "Asia/Kolkata",
  }).format(new Date(value));
}

export default function LandingPage() {
  const location = useLocation();
  const { user } = useAuth();
  const [sports, setSports] = useState([]);
  const [courtsBySport, setCourtsBySport] = useState({});
  const [equipmentBySport, setEquipmentBySport] = useState({});
  const [catalogState, setCatalogState] = useState("loading");
  const [nextBooking, setNextBooking] = useState(null);
  const [bookingState, setBookingState] = useState(user ? "loading" : "guest");
  const [announcements, setAnnouncements] = useState([]);
  const [announcementState, setAnnouncementState] = useState("loading");

  useEffect(() => {
    let active = true;
    apiRequest("/api/announcements/active")
      .then((items) => {
        if (!active) return;
        setAnnouncements(items);
        setAnnouncementState(items.length ? "ready" : "empty");
      })
      .catch(() => {
        if (!active) return;
        setAnnouncements([]);
        setAnnouncementState("error");
      });
    return () => { active = false; };
  }, []);

  useEffect(() => {
    let active = true;
    Promise.all([
      apiRequest("/api/sports"),
    ]).then(async ([items]) => {
      const ordered = sportOrder.map((name) => items.find((sport) => sport.name === name)).filter(Boolean);
      const courtResults = await Promise.all(ordered.map(async (sport) => {
        try {
          return [sport.sport_id, await apiRequest(`/api/sports/${sport.sport_id}/courts`)];
        } catch {
          return [sport.sport_id, null];
        }
      }));
      const equipmentResults = await Promise.all(ordered.map(async (sport) => {
        try {
          return [sport.sport_id, await apiRequest(`/api/equipment?sport_id=${sport.sport_id}`)];
        } catch {
          return [sport.sport_id, null];
        }
      }));
      if (active) {
        setSports(ordered);
        setCourtsBySport(Object.fromEntries(courtResults));
        setEquipmentBySport(Object.fromEntries(equipmentResults));
        setCatalogState("ready");
      }
    }).catch(() => {
      if (active) setCatalogState("unavailable");
    });
    return () => { active = false; };
  }, []);

  useEffect(() => {
    let active = true;
    if (!user) {
      setNextBooking(null);
      setBookingState("guest");
      return () => { active = false; };
    }
    setBookingState("loading");
    apiRequest("/api/bookings/mine").then((bookings) => {
      if (!active) return;
      const now = Date.now();
      const upcoming = bookings
        .filter((booking) => booking.status === "confirmed" && new Date(booking.end).getTime() > now)
        .sort((a, b) => new Date(a.start) - new Date(b.start))[0];
      setNextBooking(upcoming || null);
      setBookingState("ready");
    }).catch(() => {
      if (active) setBookingState("unavailable");
    });
    return () => { active = false; };
  }, [user]);

  useEffect(() => {
    if (location.hash === "#explore") {
      window.setTimeout(() => document.getElementById("explore")?.scrollIntoView({ behavior: "smooth" }), 0);
    }
  }, [location.hash]);

  function scrollToExplore() {
    document.getElementById("explore")?.scrollIntoView({ behavior: "smooth" });
  }

  return (
    <SiteShell>
      <main>
        {announcementState !== "empty" && (
          <section className="student-announcements" aria-label="Active announcements">
            {announcementState === "loading" && (
              <p className="setup-notice" role="status">Loading announcements…</p>
            )}
            {announcementState === "error" && (
              <p className="global-error" role="alert">
                Announcements could not be loaded. Please try again later.
              </p>
            )}
            {announcementState === "ready" && announcements.map((announcement) => (
              <article className="student-announcement" key={announcement.announcement_id}>
                <strong>Announcement</strong>
                <p>{announcement.content}</p>
              </article>
            ))}
          </section>
        )}
        <section className="hero-banner">
          <div className="hero-image-placeholder" aria-hidden="true" />
          <div className="hero-content">
            <p className="eyebrow">SPORTS VENUE &amp; EQUIPMENT BOOKING</p>
            <h1>Make room<br />for your next game.</h1>
            <p className="hero-copy">Book sports courts and reserve available equipment in one place. Choose your sport, select a free interval and confirm your booking.</p>
            <div className="hero-actions">
              <Link className="button button-accent" to="/booking">Book Court</Link>
              <button className="button button-light" type="button" onClick={scrollToExplore}>Explore Sports</button>
            </div>
          </div>
          <aside className="hero-booking-card" aria-label={user ? "Upcoming booking" : "Start a booking"} aria-live="polite">
            <div className="hero-booking-heading"><p className="eyebrow">{user ? "NEXT MATCH" : "START YOUR BOOKING"}</p>
              {bookingState === "ready" && nextBooking && <span className={`booking-status status-${nextBooking.status}`}>{nextBooking.status}</span>}
            </div>
            {user && bookingState === "loading" && <p role="status">Loading your upcoming booking…</p>}
            {user && bookingState === "unavailable" && <p role="status">Your booking information is temporarily unavailable.</p>}
            {user && bookingState === "ready" && nextBooking && (
              <>
                <h2>{nextBooking.sport} · {resourceLabel(nextBooking.sport, nextBooking.court_number)}</h2>
                <p>{formatDate(nextBooking.start)}</p>
                <p>{formatTime(nextBooking.start)}–{formatTime(nextBooking.end)}</p>
              </>
            )}
            {user && bookingState === "ready" && !nextBooking && <><h2>No upcoming bookings</h2><p>Book a court and get your next game started.</p></>}
            {!user && <><h2>Your next game<br />starts here.</h2><p>Choose a sport, then find a free interval.</p></>}
            <Link className="button button-small" to={user && nextBooking ? "/my-bookings" : "/booking"}>
              {user && nextBooking ? "View My Bookings" : "Book a court"}<span aria-hidden="true">→</span>
            </Link>
          </aside>
        </section>

        <section className="explore-section" id="explore">
          <div className="section-heading">
            <p className="eyebrow">FIND YOUR GAME</p>
            <h2>Explore Sports &amp; Equipment</h2>
            <p>Choose from the sports configured in CourtSide, then view current availability and equipment during booking.</p>
          </div>
          {catalogState === "loading" && <p role="status">Loading sports catalog…</p>}
          {catalogState === "unavailable" && <p className="setup-notice" role="status">Sports catalog is unavailable until the database connection is ready.</p>}
          {catalogState === "ready" && sports.length === 0 && <p className="setup-notice" role="status">No sports are currently configured.</p>}
          <div className="sports-grid">
            {sports.map((sport, index) => {
              const courts = courtsBySport[sport.sport_id];
              const isTable = sport.name === "Table Tennis";
              return (
                <article className="sport-card" key={sport.sport_id}>
                  <div className={`sport-card-art sport-art-${index + 1}`} aria-hidden="true"><span>{sport.name.slice(0, 1)}</span></div>
                  <div className="sport-card-content">
                    <div className="sport-card-heading"><h3>{sport.name}</h3><span>{courts === null ? "Court info unavailable" : `${courts?.length ?? 0} ${isTable ? "tables" : "courts"}`}</span></div>
                    <p>{sport.description}</p>
                    <p className="sport-equipment">{equipmentBySport[sport.sport_id] === null
                      ? "Equipment information unavailable"
                      : (equipmentBySport[sport.sport_id] || []).length
                        ? (equipmentBySport[sport.sport_id] || []).map((item) => item.name).join(" · ")
                        : initialEquipmentCounts[sport.name]?.[0] || "No equipment configured"}</p>
                    <Link className="text-link" to={`/booking?sport_id=${sport.sport_id}`}>View availability <span aria-hidden="true">→</span></Link>
                  </div>
                </article>
              );
            })}
          </div>
        </section>
        <section className="inventory-section" aria-labelledby="inventory-title">
          <div className="inventory-intro">
            <p className="eyebrow">GEAR FOR THE GAME</p>
            <h2 id="inventory-title">Equipment, when you need it.</h2>
            <p>Request equipment during booking. Quantities below are the configured initial facility stock; actual availability is checked for your selected time.</p>
          </div>
          <div className="inventory-list">
            {sports.map((sport, index) => {
              const [label, quantity] = initialEquipmentCounts[sport.name] || ["Equipment information unavailable", null];
              const catalog = equipmentBySport[sport.sport_id];
              return (
                <div className="inventory-row" key={sport.sport_id}>
                  <span className="inventory-number">0{index + 1}</span>
                  <strong>{sport.name}</strong>
                  <span>{catalog === null ? "Catalog unavailable" : (catalog || []).length ? (catalog || []).map((item) => item.name).join(", ") : label}</span>
                  <b>{quantity === null ? "—" : quantity === 0 ? "None" : `${quantity} initially configured`}</b>
                </div>
              );
            })}
          </div>
        </section>
        <section className="features-section" aria-labelledby="features-title">
          <div className="features-heading"><p className="eyebrow">BUILT AROUND YOUR GAME</p><h2 id="features-title">A better way to get on court.</h2></div>
          <div className="feature-list">
            <article><span>01</span><div><h3>Concurrency-Controlled Booking</h3><p>Availability is checked again when you confirm, helping prevent overlapping reservations.</p></div><b aria-hidden="true">↗</b></article>
            <article><span>02</span><div><h3>Equipment Availability</h3><p>Equipment is checked against inventory for the interval you select.</p></div><b aria-hidden="true">↗</b></article>
            <article><span>03</span><div><h3>Easy Booking Management</h3><p>Review your bookings and cancel eligible reservations from one place.</p></div><b aria-hidden="true">↗</b></article>
          </div>
        </section>
        <footer className="site-footer">
          <Link to="/about">About Us</Link>
          <span>CourtSide · Sports venue &amp; equipment booking</span>
          <span>© {new Date().getFullYear()} CourtSide</span>
        </footer>
      </main>
    </SiteShell>
  );
}
