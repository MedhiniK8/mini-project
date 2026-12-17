import { useCallback, useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { apiRequest } from "../api.js";
import { useAuth } from "../auth.jsx";
import SiteShell from "../components/SiteShell.jsx";

function classify(booking, now) {
  if (booking.status === "cancelled") return "cancelled";
  if (new Date(booking.end) <= now) return "past";
  if (new Date(booking.start) <= now) return "current";
  return "upcoming";
}

function formatTime(value) {
  return new Intl.DateTimeFormat(undefined, {
    hour: "numeric",
    minute: "2-digit",
    timeZone: "Asia/Kolkata",
  }).format(new Date(value));
}

function formatDate(value) {
  return new Intl.DateTimeFormat(undefined, {
    weekday: "short", day: "numeric", month: "short", year: "numeric", timeZone: "Asia/Kolkata",
  }).format(new Date(value));
}

export default function MyBookingsPage() {
  const { csrfToken } = useAuth();
  const [bookings, setBookings] = useState([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [cancelling, setCancelling] = useState("");
  const [confirmingCancellation, setConfirmingCancellation] = useState("");

  const loadBookings = useCallback(async () => {
    try {
      setBookings(await apiRequest("/api/bookings/mine"));
      setError("");
      return true;
    } catch (requestError) {
      setError(requestError.message);
      return false;
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    loadBookings();
    const timer = window.setInterval(loadBookings, 5000);
    return () => window.clearInterval(timer);
  }, [loadBookings]);

  async function cancel(bookingId) {
    setCancelling(bookingId);
    setConfirmingCancellation("");
    setError("");
    setNotice("");
    try {
      await apiRequest(`/api/bookings/${bookingId}/cancel`, {
        method: "POST",
        csrfToken,
      });
      const refreshed = await loadBookings();
      setNotice(refreshed
        ? "Booking cancelled. Your reservation list has been updated."
        : "Booking cancellation was confirmed, but the list could not be refreshed. Please retry shortly.");
    } catch (requestError) {
      setError(requestError.message);
    } finally {
      setCancelling("");
    }
  }

  const now = new Date();
  const activeCount = bookings.filter((booking) => ["current", "upcoming"].includes(classify(booking, now))).length;
  const cancelledCount = bookings.filter((booking) => classify(booking, now) === "cancelled").length;
  const pastCount = bookings.filter((booking) => classify(booking, now) === "past").length;
  const groups = [
    ["Current & Upcoming", ["current", "upcoming"], "Your next sessions and games in progress."],
    ["Cancelled", ["cancelled"], "Reservations you cancelled."],
    ["Past / Completed", ["past"], "Your previous bookings."],
  ];

  return (
    <SiteShell>
      <main className="content-page bookings-page">
        <div className="page-title"><div><p className="eyebrow">YOUR RESERVATIONS</p><h1>My Bookings</h1><p>Keep track of upcoming games and previous court time.</p></div><Link className="button" to="/booking">Book a court <span aria-hidden="true">→</span></Link></div>
        {error && <p className="form-message form-error" role="alert">{error}</p>}
        {notice && <p className="form-message form-success" role="status">{notice}</p>}
        {loading && <p role="status">Loading your bookings…</p>}
        {!loading && (
          <div className="booking-stats" aria-label="Booking counts">
            <div className="booking-stat"><span>Total bookings</span><strong>{bookings.length}</strong></div>
            <div className="booking-stat"><span>Current &amp; upcoming</span><strong>{activeCount}</strong></div>
            <div className="booking-stat"><span>Cancelled</span><strong>{cancelledCount}</strong></div>
            <div className="booking-stat"><span>Past / completed</span><strong>{pastCount}</strong></div>
          </div>
        )}
        {!loading && bookings.length === 0 && !error && (
          <div className="empty-state"><div><h2>Your next game starts here</h2><p>You don’t have any bookings yet. Choose a sport and find a free time.</p></div><Link className="button" to="/booking">Explore availability</Link></div>
        )}
        {groups.map(([label, keys, description]) => {
          const items = bookings.filter((booking) => keys.includes(classify(booking, now)));
          if (!items.length && bookings.length === 0) return null;
          return (
            <section className="booking-group" key={label}>
              <div className="booking-group-header"><div><h2>{label}</h2><span>{description}</span></div><span>{items.length} {items.length === 1 ? "booking" : "bookings"}</span></div>
              {items.length > 0 ? <div className="booking-list">
                {items.map((booking) => (
                  <article className="booking-card" key={booking.booking_id}>
                    <div className="booking-card-heading">
                      <div>
                        <p className="eyebrow">{booking.reference}</p>
                        <h3>{booking.sport} · {booking.sport === "Table Tennis" ? "Table" : "Court"} {booking.court_number ?? "—"}</h3>
                      </div>
                      <span className={`booking-status status-${booking.status}`}>{booking.status}</span>
                    </div>
                    <dl className="booking-summary">
                      <div><dt>Date</dt><dd>{formatDate(booking.start)}</dd></div>
                      <div><dt>Time</dt><dd>{formatTime(booking.start)}–{formatTime(booking.end)}</dd></div>
                      <div><dt>Duration</dt><dd>{Math.round((new Date(booking.end) - new Date(booking.start)) / 60000)} min</dd></div>
                      <div><dt>Players</dt><dd>{booking.player_count}</dd></div>
                      <div>
                        <dt>Equipment</dt>
                        <dd>
                          {booking.equipment.length
                            ? booking.equipment.map((item) => `${item.name} × ${item.quantity}`).join(", ")
                            : "No equipment"}
                        </dd>
                      </div>
                    </dl>
                    {booking.status === "confirmed" && new Date(booking.start) > now && (
                      confirmingCancellation === booking.booking_id ? (
                        <div className="cancel-confirmation" role="group" aria-label="Confirm booking cancellation">
                          <span>Cancel this booking?</span>
                          <button className="button button-danger" type="button" disabled={cancelling === booking.booking_id} onClick={() => cancel(booking.booking_id)}>{cancelling === booking.booking_id ? "Cancelling…" : "Confirm cancellation"}</button>
                          <button className="button button-outline" type="button" disabled={cancelling === booking.booking_id} onClick={() => setConfirmingCancellation("")}>Keep booking</button>
                        </div>
                      ) : (
                        <button className="button button-danger" type="button" disabled={cancelling === booking.booking_id} onClick={() => setConfirmingCancellation(booking.booking_id)}>Cancel booking</button>
                      )
                    )}
                  </article>
                ))}
              </div> : <div className="empty-state section-empty"><p>No {label.toLowerCase()}.</p></div>}
            </section>
          );
        })}
      </main>
    </SiteShell>
  );
}
