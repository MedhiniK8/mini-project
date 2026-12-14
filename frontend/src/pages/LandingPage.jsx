import { useEffect, useState } from "react";
import { Link, useLocation } from "react-router-dom";
import { apiRequest } from "../api.js";
import SiteShell from "../components/SiteShell.jsx";

export default function LandingPage() {
  const location = useLocation();
  const [sports, setSports] = useState([]);
  const [catalogState, setCatalogState] = useState("loading");

  useEffect(() => {
    let active = true;
    apiRequest("/api/sports")
      .then((items) => {
        if (active) {
          setSports(items);
          setCatalogState("ready");
        }
      })
      .catch(() => {
        if (active) setCatalogState("unavailable");
      });
    return () => {
      active = false;
    };
  }, []);

  useEffect(() => {
    if (location.hash === "#explore") {
      window.setTimeout(
        () => document.getElementById("explore")?.scrollIntoView({ behavior: "smooth" }),
        0,
      );
    }
  }, [location.hash]);

  const order = ["Basketball", "Badminton", "Table Tennis", "Squash", "Volleyball", "Kabaddi"];
  const orderedSports = order
    .map((name) => sports.find((sport) => sport.name === name))
    .filter(Boolean);

  function scrollToExplore() {
    document.getElementById("explore")?.scrollIntoView({ behavior: "smooth" });
  }

  return (
    <SiteShell>
      <main>
        <section className="hero-banner">
          <div className="hero-image-placeholder" aria-hidden="true" />
          <div className="hero-content">
            <p className="eyebrow">SPORTS VENUE &amp; EQUIPMENT BOOKING</p>
            <h1>Make room<br />for your next game.</h1>
            <p className="hero-copy">Find your court. Bring your team. Play your game.</p>
            <div className="hero-actions">
              <button className="button button-light" type="button" onClick={scrollToExplore}>Explore</button>
              <Link className="button button-accent" to="/booking">Book Court Now</Link>
            </div>
          </div>
          <div className="hero-caption">A place for every game, every day.</div>
        </section>
        <section className="explore-section" id="explore">
          <div className="section-heading">
            <p className="eyebrow">FIND YOUR GAME</p>
            <h2>Explore sports</h2>
            <p>Choose a sport to see the courts and availability configured for it.</p>
          </div>
          {catalogState === "loading" && <p role="status">Loading sports catalog…</p>}
          {catalogState === "unavailable" && (
            <p className="setup-notice" role="status">
              Sports catalog is unavailable until the database connection is ready.
            </p>
          )}
          {catalogState === "ready" && orderedSports.length === 0 && (
            <p className="setup-notice" role="status">No sports are currently configured.</p>
          )}
          <div className="sports-pairs">
            {Array.from({ length: Math.ceil(orderedSports.length / 2) }, (_, pairIndex) => {
              const pair = orderedSports.slice(pairIndex * 2, pairIndex * 2 + 2);
              return (
                <div className="sport-pair" key={pair.map((sport) => sport.sport_id).join("-")}>
                  {pair.map((sport, index) => (
                    <article className={`sport-tile sport-tile-${index + 1}`} key={sport.sport_id}>
                      <div className="sport-image-placeholder" aria-hidden="true">
                        <span>{sport.name.slice(0, 1)}</span>
                      </div>
                      <div className="sport-tile-content">
                        <h3>{sport.name}</h3>
                        <p>{sport.description}</p>
                        <Link className="button button-small" to={`/booking?sport_id=${sport.sport_id}`}>
                          Book Now
                        </Link>
                      </div>
                    </article>
                  ))}
                </div>
              );
            })}
          </div>
        </section>
        <footer className="site-footer">
          <Link to="/about">About Us</Link>
          <span>CourtSide · Student sports booking</span>
        </footer>
      </main>
    </SiteShell>
  );
}
