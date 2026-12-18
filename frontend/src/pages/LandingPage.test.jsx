import { afterEach, describe, expect, it, vi } from "vitest";
import { cleanup, render, screen, waitFor, within } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { AuthProvider } from "../auth.jsx";
import LandingPage from "./LandingPage.jsx";

function response(body, status = 200) {
  return {
    ok: status >= 200 && status < 300,
    status,
    text: async () => JSON.stringify(body),
  };
}

function renderLandingPage(announcementResponse, { sportsResponse } = {}) {
  vi.stubGlobal("fetch", (input) => {
    const url = new URL(String(input));
    if (url.pathname === "/api/auth/me") {
      return Promise.resolve(response({ detail: "Not logged in." }, 401));
    }
    if (url.pathname === "/api/announcements/active") {
      return announcementResponse;
    }
    if (url.pathname === "/api/sports") {
      return sportsResponse || Promise.resolve(response([]));
    }
    return Promise.resolve(response([]));
  });

  return render(
    <MemoryRouter>
      <AuthProvider><LandingPage /></AuthProvider>
    </MemoryRouter>,
  );
}

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

describe("Student announcement loading", () => {
  it("shows loading before rendering active announcements with existing styling", async () => {
    let resolveResponse;
    const pendingResponse = new Promise((resolve) => {
      resolveResponse = resolve;
    });
    renderLandingPage(pendingResponse);

    expect(screen.getByText("Loading announcements…")).toHaveAttribute("role", "status");
    expect(screen.getByRole("region", { name: "Active announcements" })).toBeInTheDocument();
    resolveResponse(response([{
      announcement_id: "announcement-1",
      content: "Court maintenance this weekend.",
    }]));

    const announcement = await screen.findByText("Court maintenance this weekend.");
    expect(announcement.closest("article")).toHaveClass("student-announcement");
  });

  it("renders each active announcement when multiple announcements are available", async () => {
    renderLandingPage(Promise.resolve(response([
      { announcement_id: "announcement-1", content: "Court maintenance this weekend." },
      { announcement_id: "announcement-2", content: "Bookings open for the holiday." },
    ])));

    const section = await screen.findByRole("region", { name: "Active announcements" });
    const cards = await within(section).findAllByRole("article");
    expect(cards).toHaveLength(2);
    expect(within(section).getByText("Court maintenance this weekend.")).toBeInTheDocument();
    expect(within(section).getByText("Bookings open for the holiday.")).toBeInTheDocument();
  });

  it("hides the entire announcements section when there are no active announcements", async () => {
    renderLandingPage(Promise.resolve(response([])));

    await waitFor(() => {
      expect(screen.queryByRole("region", { name: "Active announcements" })).not.toBeInTheDocument();
    });
    expect(screen.queryByText(/no active announcements|no announcements/i)).not.toBeInTheDocument();
  });

  it("shows an error instead of presenting a failed request as an empty result", async () => {
    renderLandingPage(Promise.resolve(response({ detail: "unavailable" }, 503)));

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Announcements could not be loaded.",
    );
    expect(screen.getByRole("region", { name: "Active announcements" })).toBeInTheDocument();
    expect(screen.queryByText(/no active announcements|no announcements/i)).not.toBeInTheDocument();
  });
});

describe("Player Home catalog loading", () => {
  it("shows loading while the sports request is pending, then renders the catalog", async () => {
    let resolveSports;
    const pendingSports = new Promise((resolve) => {
      resolveSports = resolve;
    });
    renderLandingPage(Promise.resolve(response([])), { sportsResponse: pendingSports });

    expect(screen.getByText("Loading sports catalog…")).toHaveAttribute("role", "status");
    resolveSports(response([{
      sport_id: "sport-1",
      name: "Basketball",
      description: "Team play.",
    }]));

    expect(await screen.findByRole("heading", { name: "Basketball" })).toBeInTheDocument();
  });

  it("shows an API error while keeping the Player Home layout visible", async () => {
    renderLandingPage(Promise.resolve(response([])), {
      sportsResponse: Promise.resolve(response({ detail: "unavailable" }, 503)),
    });

    expect(await screen.findByText(/sports catalog is unavailable/i)).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: /make room/i })).toBeInTheDocument();
    expect(document.querySelector(".hero-image-placeholder")).toBeInTheDocument();
  });
});
