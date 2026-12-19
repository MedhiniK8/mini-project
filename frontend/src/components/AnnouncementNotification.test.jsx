import { afterEach, describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import AnnouncementNotification from "./AnnouncementNotification.jsx";

function response(body, status = 200) {
  return { ok: status >= 200 && status < 300, status, text: async () => JSON.stringify(body) };
}

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

describe("announcement notification bar", () => {
  it("shows a single unread announcement directly and links to its selected page item", async () => {
    vi.stubGlobal("fetch", vi.fn(() => Promise.resolve(response([
      { announcement_id: "one", content: "Court maintenance", is_read: false },
    ]))));
    render(<MemoryRouter><AnnouncementNotification account={{ _id: "student-1" }} role="student" /></MemoryRouter>);

    const link = await screen.findByRole("link", { name: "Court maintenance" });
    expect(link).toHaveAttribute("href", "/announcements?selected=one");
    expect(screen.queryByRole("button", { name: /show .* more unread/i })).not.toBeInTheDocument();
  });

  it("offers a dropdown for additional unread announcements", async () => {
    vi.stubGlobal("fetch", vi.fn(() => Promise.resolve(response([
      { announcement_id: "one", content: "First update", is_read: false },
      { announcement_id: "two", content: "Second update", is_read: false },
    ]))));
    render(<MemoryRouter><AnnouncementNotification account={{ _id: "student-1" }} role="student" /></MemoryRouter>);

    const expand = await screen.findByRole("button", { name: "Show 1 more unread announcements" });
    fireEvent.click(expand);
    expect(await screen.findByRole("link", { name: "Second update" })).toHaveAttribute(
      "href", "/announcements?selected=two",
    );
  });

  it("hides when the authenticated user has no unread announcements", async () => {
    vi.stubGlobal("fetch", vi.fn(() => Promise.resolve(response([]))));
    const { container } = render(<MemoryRouter><AnnouncementNotification account={{ _id: "student-1" }} role="student" /></MemoryRouter>);
    await new Promise((resolve) => setTimeout(resolve, 0));
    expect(container.querySelector(".announcement-notification")).toBeNull();
  });

  it("removes a Home notification immediately when read status changes", async () => {
    let hasUnread = true;
    vi.stubGlobal("fetch", vi.fn(() => Promise.resolve(response(hasUnread ? [
      { announcement_id: "one", content: "Court maintenance", is_read: false },
    ] : []))));
    const { container } = render(
      <MemoryRouter><AnnouncementNotification account={{ _id: "student-1" }} role="student" /></MemoryRouter>,
    );

    expect(await screen.findByRole("link", { name: "Court maintenance" })).toBeInTheDocument();
    hasUnread = false;
    window.dispatchEvent(new Event("courtside-announcements-read"));

    await waitFor(() => expect(container.querySelector(".announcement-notification")).toBeNull());
  });

  it("shows public announcements to logged-out visitors", async () => {
    const fetchMock = vi.fn(() => Promise.resolve(response([
      { announcement_id: "public-1", content: "Open court hours" },
      { announcement_id: "public-2", content: "New equipment available" },
    ])));
    vi.stubGlobal("fetch", fetchMock);
    render(<MemoryRouter><AnnouncementNotification account={null} /></MemoryRouter>);

    expect(await screen.findByRole("link", { name: "Open court hours" })).toHaveAttribute(
      "href", "/announcements?selected=public-1",
    );
    expect(screen.getByRole("region", { name: "Recent announcements" })).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Show 1 more announcements" }));
    expect(await screen.findByRole("link", { name: "New equipment available" })).toHaveAttribute(
      "href", "/announcements?selected=public-2",
    );
    expect(new URL(String(fetchMock.mock.calls[0][0])).pathname).toBe("/api/announcements/active");
  });
});
