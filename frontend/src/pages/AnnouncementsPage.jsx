import { useCallback, useEffect, useState } from "react";
import { useSearchParams } from "react-router-dom";
import { apiRequest } from "../api.js";
import SiteShell from "../components/SiteShell.jsx";
import AdminLayout from "../components/AdminLayout.jsx";
import { announceReadStatusChanged } from "../components/AnnouncementNotification.jsx";

function formatPublished(value) {
  return new Intl.DateTimeFormat(undefined, {
    dateStyle: "medium",
    timeStyle: "short",
    timeZone: "Asia/Kolkata",
  }).format(new Date(value));
}

export default function AnnouncementsPage({ csrfToken, isAdmin = false, isAuthenticated = true }) {
  const [items, setItems] = useState([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [saving, setSaving] = useState(false);
  const [searchParams, setSearchParams] = useSearchParams();
  const selectedId = searchParams.get("selected");

  const load = useCallback(async () => {
    try {
      const data = await apiRequest(
        isAuthenticated ? "/api/announcements" : "/api/announcements/public",
      );
      setItems(data);
      setError("");
    } catch (requestError) {
      setError(requestError.message || "Announcements could not be loaded.");
    } finally {
      setLoading(false);
    }
  }, [isAuthenticated]);

  useEffect(() => { load(); }, [load]);

  const markOne = useCallback(async (announcementId) => {
    if (!isAuthenticated) return;
    setSaving(true);
    try {
      await apiRequest(`/api/announcements/${encodeURIComponent(announcementId)}/read`, {
        method: "POST",
        csrfToken,
      });
      setItems((current) => current.map((item) => (
        item.announcement_id === announcementId ? { ...item, is_read: true } : item
      )));
      announceReadStatusChanged();
    } catch (requestError) {
      setError(requestError.message || "Read status could not be saved.");
    } finally {
      setSaving(false);
    }
  }, [csrfToken, isAuthenticated]);

  const markAll = useCallback(async () => {
    if (!isAuthenticated) return;
    setSaving(true);
    try {
      await apiRequest("/api/announcements/read-all", { method: "POST", csrfToken });
      setItems((current) => current.map((item) => ({ ...item, is_read: true })));
      announceReadStatusChanged();
    } catch (requestError) {
      setError(requestError.message || "Read status could not be saved.");
    } finally {
      setSaving(false);
    }
  }, [csrfToken, isAuthenticated]);

  useEffect(() => {
    if (!isAuthenticated || !selectedId || !items.some((item) => item.announcement_id === selectedId && !item.is_read)) return;
    markOne(selectedId);
  }, [isAuthenticated, items, markOne, selectedId]);

  function openAnnouncement(item) {
    if (selectedId) setSearchParams({ selected: item.announcement_id }, { replace: true });
    else setSearchParams({ selected: item.announcement_id });
  }

  const unreadCount = isAuthenticated ? items.filter((item) => !item.is_read).length : 0;
  const page = (
      <main className={`page-content announcements-page${isAdmin ? " announcements-page-admin" : ""}`}>
        <header className="announcements-heading">
          <div>
            <p className="eyebrow">COURTSIDE UPDATES</p>
            <h1>Announcements</h1>
            <p>Recent updates from your campus sports facilities.</p>
          </div>
          {isAuthenticated && (
            <button className="button button-outline" type="button" disabled={saving || unreadCount === 0} onClick={markAll}>
              Mark all as read
            </button>
          )}
        </header>
        {error && <p className="global-error" role="alert">{error}</p>}
        {loading && <p className="setup-notice" role="status">Loading announcements…</p>}
        {!loading && !error && items.length === 0 && (
          <p className="empty-state">There are no currently published announcements.</p>
        )}
        <div className="announcement-list" aria-label="Recent announcements">
          {items.map((item) => {
            const isRead = isAuthenticated && item.is_read;
            const status = isAuthenticated ? (isRead ? "Read" : "Unread") : "Public";
            return (
            <article
              key={item.announcement_id}
              className={`announcement-card${!isRead && isAuthenticated ? " announcement-card-unread" : " announcement-card-read"}${selectedId === item.announcement_id ? " announcement-card-selected" : ""}`}
            >
              <button
                type="button"
                className="announcement-card-action"
                onClick={() => openAnnouncement(item)}
                aria-label={`${status} announcement: ${item.content}`}
              >
                <span className="announcement-card-status">{isAuthenticated ? (isRead ? "Read" : "New") : "Announcement"}</span>
                {item.title && <strong>{item.title}</strong>}
                <span className="announcement-card-content">{item.content}</span>
                <time dateTime={item.published_at || item.start_at}>Published {formatPublished(item.published_at || item.start_at)}</time>
              </button>
            </article>
            );
          })}
        </div>
      </main>
  );
  return isAdmin ? <AdminLayout>{page}</AdminLayout> : <SiteShell>{page}</SiteShell>;
}
