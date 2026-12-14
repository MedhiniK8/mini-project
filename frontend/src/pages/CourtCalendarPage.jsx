import { useEffect, useState } from "react";
import { Link, useParams } from "react-router-dom";
import { apiRequest } from "../api.js";
import SiteShell from "../components/SiteShell.jsx";

export default function CourtCalendarPage() {
  const { courtId } = useParams();
  const [calendar, setCalendar] = useState(null);
  const [error, setError] = useState("");

  useEffect(() => {
    let active = true;
    apiRequest(`/api/courts/${courtId}/calendar`)
      .then((result) => {
        if (active) setCalendar(result);
      })
      .catch((requestError) => {
        if (active) setError(requestError.message);
      });
    return () => {
      active = false;
    };
  }, [courtId]);

  return (
    <SiteShell>
      <main className="content-page">
        <p className="eyebrow">COURT AVAILABILITY</p>
        <h1>Court Calendar</h1>
        {error && <p className="form-message form-error" role="alert">{error}</p>}
        {!calendar && !error && <p role="status">Loading court availability…</p>}
        {calendar && !calendar.configured && (
          <p className="setup-notice">This court's operating hours need to be configured.</p>
        )}
        {calendar?.configured && (
          <>
            <p>Times shown in {calendar.timezone}.</p>
            <div className="calendar-week-list">
              {calendar.days.map((day) => (
                <section key={day.date} className="booking-group">
                  <h2>{day.date}</h2>
                  {!day.configured && <p className="setup-notice">Operating hours not configured.</p>}
                  {day.configured && day.intervals.map((item) => (
                    <div className={`calendar-interval interval-${item.status.toLowerCase().replace("_", "-")}`} key={`${item.start}-${item.end}`}>
                      <span>{new Intl.DateTimeFormat(undefined, { timeZone: calendar.timezone, timeStyle: "short" }).format(new Date(item.start))}–{new Intl.DateTimeFormat(undefined, { timeZone: calendar.timezone, timeStyle: "short" }).format(new Date(item.end))}</span>
                      <strong>{item.status.replace("_", " ")}</strong>
                    </div>
                  ))}
                </section>
              ))}
            </div>
            <Link className="button" to={`/booking?sport_id=${calendar.sport_id}&court_id=${calendar.court_id}`}>
              Book this court
            </Link>
          </>
        )}
      </main>
    </SiteShell>
  );
}
