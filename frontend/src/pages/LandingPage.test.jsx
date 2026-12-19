import { afterEach, describe, expect, it, vi } from "vitest";
import { cleanup, render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { AuthProvider } from "../auth.jsx";
import { AdminAuthProvider } from "../adminAuth.jsx";
import LandingPage from "./LandingPage.jsx";

function response(body, status = 200) {
  return {
    ok: status >= 200 && status < 300,
    status,
    text: async () => JSON.stringify(body),
  };
}

function renderLandingPage({ sportsResponse, announcementsResponse } = {}) {
  vi.stubGlobal("fetch", (input) => {
    const url = new URL(String(input));
    if (url.pathname === "/api/auth/me") {
      return Promise.resolve(response({ detail: "Not logged in." }, 401));
    }
    if (url.pathname === "/api/sports") {
      return sportsResponse || Promise.resolve(response([]));
    }
    if (url.pathname === "/api/announcements/active") {
      return announcementsResponse || Promise.resolve(response([]));
    }
    return Promise.resolve(response([]));
  });

  return render(
    <MemoryRouter>
      <AuthProvider><AdminAuthProvider><LandingPage /></AdminAuthProvider></AuthProvider>
    </MemoryRouter>,
  );
}

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

describe("Player Home catalog loading", () => {
  it("shows the public announcement bar on Home for logged-out visitors", async () => {
    renderLandingPage({
      announcementsResponse: Promise.resolve(response([{
        announcement_id: "public-home",
        content: "Gym hours updated",
        start_at: "2026-12-17T00:00:00Z",
        end_at: "2026-12-24T00:00:00Z",
        published_at: "2026-12-17T00:00:00Z",
      }])),
    });

    expect(await screen.findByRole("link", { name: "Gym hours updated" })).toHaveAttribute(
      "href", "/announcements?selected=public-home",
    );
    expect(screen.getByRole("region", { name: "Recent announcements" })).toBeInTheDocument();
  });

  it("shows loading while the sports request is pending, then renders the catalog", async () => {
    let resolveSports;
    const pendingSports = new Promise((resolve) => {
      resolveSports = resolve;
    });
    renderLandingPage({ sportsResponse: pendingSports });

    expect(screen.getByText("Loading sports catalog…")).toHaveAttribute("role", "status");
    resolveSports(response([{
      sport_id: "sport-1",
      name: "Basketball",
      description: "Team play.",
    }]));

    expect(await screen.findByRole("heading", { name: "Basketball" })).toBeInTheDocument();
  });

  it("shows an API error while keeping the Player Home layout visible", async () => {
    renderLandingPage({
      sportsResponse: Promise.resolve(response({ detail: "unavailable" }, 503)),
    });

    expect(await screen.findByText(/sports catalog is unavailable/i)).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: /make room/i })).toBeInTheDocument();
    expect(document.querySelector(".hero-image-placeholder")).toBeInTheDocument();
  });
});
