import { afterEach, describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { AuthProvider } from "../auth.jsx";
import { AdminAuthProvider } from "../adminAuth.jsx";
import AnnouncementsPage from "./AnnouncementsPage.jsx";

function response(body, status = 200) {
  return { ok: status >= 200 && status < 300, status, text: async () => JSON.stringify(body) };
}

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

describe("Announcements page", () => {
  it("shows read and unread announcements and persists an individual read", async () => {
    const fetchMock = vi.fn((input) => {
      const url = new URL(String(input));
      if (url.pathname === "/api/announcements") return Promise.resolve(response([
        { announcement_id: "new", content: "New court hours", start_at: "2026-12-17T00:00:00Z", is_read: false },
        { announcement_id: "seen", content: "Equipment update", start_at: "2026-12-16T00:00:00Z", is_read: true },
      ]));
      if (url.pathname.endsWith("/new/read")) return Promise.resolve(response({ is_read: true }));
      return Promise.resolve(response([]));
    });
    vi.stubGlobal("fetch", fetchMock);
    render(<MemoryRouter><AuthProvider><AdminAuthProvider><AnnouncementsPage csrfToken="csrf" isAuthenticated /></AdminAuthProvider></AuthProvider></MemoryRouter>);

    const newCard = await screen.findByRole("button", { name: /unread announcement: new court hours/i });
    expect(screen.getByRole("button", { name: /read announcement: equipment update/i })).toBeInTheDocument();
    fireEvent.click(newCard);

    await waitFor(() => expect(fetchMock.mock.calls.some(([input, options]) => (
      new URL(String(input)).pathname === "/api/announcements/new/read"
      && options.method === "POST"
      && options.headers["X-CSRF-Token"] === "csrf"
    ))).toBe(true));
    await waitFor(() => expect(screen.getByRole("button", { name: /read announcement: new court hours/i })).toBeInTheDocument());
  });

  it("marks all announcements read and updates their visible state", async () => {
    vi.stubGlobal("fetch", vi.fn((input) => {
      const url = new URL(String(input));
      if (url.pathname === "/api/announcements") return Promise.resolve(response([
        { announcement_id: "one", content: "Update one", start_at: "2026-12-17T00:00:00Z", is_read: false },
      ]));
      return Promise.resolve(response({ marked_read: 1 }));
    }));
    render(<MemoryRouter><AuthProvider><AdminAuthProvider><AnnouncementsPage csrfToken="csrf" isAuthenticated /></AdminAuthProvider></AuthProvider></MemoryRouter>);

    fireEvent.click(await screen.findByRole("button", { name: "Mark all as read" }));
    expect(await screen.findByRole("button", { name: /read announcement: update one/i })).toBeInTheDocument();
    await waitFor(() => expect(screen.getByRole("button", { name: "Mark all as read" })).toBeDisabled());
  });

  it("lets logged-out visitors read and select public announcements without read actions", async () => {
    const fetchMock = vi.fn((input) => {
      const url = new URL(String(input));
      if (url.pathname === "/api/announcements/public") return Promise.resolve(response([
        {
          announcement_id: "public-1",
          content: "Campus tournament announced",
          start_at: "2026-12-25T09:00:00Z",
          end_at: "2026-12-26T17:00:00Z",
          published_at: "2026-12-19T10:00:00Z",
        },
      ]));
      if (url.pathname === "/api/auth/me" || url.pathname === "/api/admin/me") {
        return Promise.resolve(response({ detail: "Not logged in." }, 401));
      }
      return Promise.resolve(response([]));
    });
    vi.stubGlobal("fetch", fetchMock);
    render(
      <MemoryRouter>
        <AuthProvider><AdminAuthProvider><AnnouncementsPage isAuthenticated={false} /></AdminAuthProvider></AuthProvider>
      </MemoryRouter>,
    );

    const card = await screen.findByRole("button", { name: /public announcement: campus tournament announced/i });
    expect(screen.getByRole("heading", { name: "Announcements" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Mark all as read" })).not.toBeInTheDocument();
    fireEvent.click(card);
    await waitFor(() => expect(card.closest(".announcement-card")).toHaveClass("announcement-card-selected"));
    expect(fetchMock.mock.calls.some(([input]) => (
      new URL(String(input)).pathname.includes("/read")
    ))).toBe(false);
  });
});
