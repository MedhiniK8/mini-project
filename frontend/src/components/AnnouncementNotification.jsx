import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { apiRequest } from "../api.js";

export function announceReadStatusChanged() {
  window.dispatchEvent(new Event("courtside-announcements-read"));
}

export default function AnnouncementNotification({ account, role, loading = false }) {
  const [items, setItems] = useState([]);
  const [expanded, setExpanded] = useState(false);
  const [failed, setFailed] = useState(false);

  useEffect(() => {
    if (loading) {
      setItems([]);
      return undefined;
    }
    let active = true;
    const endpoint = account ? "/api/announcements/unread" : "/api/announcements/active";
    const load = () => apiRequest(endpoint)
      .then((unread) => {
        if (active) {
          setItems(unread);
          setFailed(false);
        }
      })
      .catch(() => {
        if (active) setFailed(true);
      });
    load();
    window.addEventListener("courtside-announcements-read", load);
    return () => {
      active = false;
      window.removeEventListener("courtside-announcements-read", load);
    };
  }, [account, role, loading]);

  if (loading || failed || items.length === 0) return null;
  const selected = items[0];
  const target = (item) => `/announcements?selected=${encodeURIComponent(item.announcement_id)}`;

  return (
    <section className="announcement-notification" aria-label={account ? "Unread announcements" : "Recent announcements"}>
      <span className="announcement-notification-mark" aria-hidden="true">!</span>
      <div className="announcement-notification-copy">
        <strong>{account ? "New announcement" : "Recent announcement"}</strong>
        <Link to={target(selected)}>{selected.title || selected.content}</Link>
      </div>
      {items.length > 1 && (
        <div className="announcement-notification-menu">
          <button
            className="announcement-expand-button"
            type="button"
            aria-label={expanded
              ? "Hide other announcements"
              : `Show ${items.length - 1} more${account ? " unread" : ""} announcements`}
            aria-expanded={expanded}
            onClick={() => setExpanded((value) => !value)}
          >
            <span aria-hidden="true">{expanded ? "▴" : "▾"}</span>
          </button>
          {expanded && (
            <div className="announcement-notification-dropdown">
              {items.slice(1).map((item) => (
                <Link key={item.announcement_id} to={target(item)} onClick={() => setExpanded(false)}>
                  {item.title || item.content}
                </Link>
              ))}
              <Link className="announcement-view-all" to="/announcements" onClick={() => setExpanded(false)}>
                View all announcements
              </Link>
            </div>
          )}
        </div>
      )}
      <Link className="announcement-notification-view" to="/announcements">View all</Link>
    </section>
  );
}
