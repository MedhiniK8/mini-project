import { useCallback, useEffect, useState } from "react";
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
    dateStyle: "medium",
    timeStyle: "short",
  }).format(new Date(value));
}

export default function MyBookingsPage() {
  const { csrfToken } = useAuth();
  const [bookings, setBookings] = useState([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [cancelling, setCancelling] = useState("");

  const loadBookings = useCallback(async () => {
    try {
      setBookings(await apiRequest("/api/bookings/mine"));
      setError("");
    } catch (requestError) {
      setError(requestError.message);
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
    setError("");
    try {
      await apiRequest(`/api/bookings/${bookingId}/cancel`, {
        method: "POST",
        csrfToken,
      });
      await loadBookings();
    } catch (requestError) {
      setError(requestError.message);
    } finally {
      setCancelling("");
    }
  }

  const now = new Date();
  const groups = [
    ["Upcoming", "upcoming"],
    ["Current", "current"],
    ["Past", "past"],
    ["Cancelled", "cancelled"],
  ];

  return (
    <SiteShell>
      <main className="content-page bookings-page">
        <p className="eyebrow">YOUR COURTSIDE ACTIVITY</p>
        <h1>My Bookings</h1>
        {error && <p className="form-message form-error" role="alert">{error}</p>}
        {loading && <p role="status">Loading your bookings…</p>}
        {!loading && bookings.length === 0 && (
          <div className="empty-state">
            <h2>No bookings yet</h2>
            <p>Your confirmed court reservations will appear here.</p>
          </div>
        )}
        {groups.map(([label, key]) => {
          const items = bookings.filter((booking) => classify(booking, now) === key);
          if (!items.length) return null;
          return (
            <section className="booking-group" key={key}>
              <h2>{label}</h2>
              <div className="booking-list">
                {items.map((booking) => (
                  <article className="booking-card" key={booking.booking_id}>
                    <div className="booking-card-heading">
                      <div>
                        <p className="eyebrow">{booking.reference}</p>
                        <h3>{booking.sport} · Court {booking.court_number ?? "—"}</h3>
                      </div>
                      <span className={`booking-status status-${booking.status}`}>{booking.status}</span>
                    </div>
                    <dl className="booking-summary">
                      <div><dt>From</dt><dd>{formatTime(booking.start)}</dd></div>
                      <div><dt>Until</dt><dd>{formatTime(booking.end)}</dd></div>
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
                      <button
                        className="button button-danger"
                        type="button"
                        disabled={cancelling === booking.booking_id}
                        onClick={() => cancel(booking.booking_id)}
                      >
                        {cancelling === booking.booking_id ? "Cancelling…" : "Cancel booking"}
                      </button>
                    )}
                  </article>
                ))}
              </div>
            </section>
          );
        })}
      </main>
    </SiteShell>
  );
}
