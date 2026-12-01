import { afterEach, describe, expect, it, vi } from "vitest";
import { cleanup, render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { AppRoutes } from "./App.jsx";

function renderAt(path) {
  return render(
    <MemoryRouter initialEntries={[path]}>
      <AppRoutes />
    </MemoryRouter>,
  );
}

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

describe("application routes", () => {
  it("renders the landing page and account navigation", () => {
    vi.stubGlobal("fetch", vi.fn(() => new Promise(() => {})));
    renderAt("/");

    expect(screen.getByRole("heading", { name: /make room/i })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Log in" })).toHaveAttribute("href", "/login");
    expect(screen.getByRole("link", { name: "Register" })).toHaveAttribute("href", "/register");
  });

  it.each([
    ["/login", "Log in"],
    ["/dashboard", "Student dashboard"],
    ["/courts/court-123/calendar", "Court calendar: court-123"],
    ["/booking", "Booking"],
    ["/my-bookings", "My bookings"],
  ])("renders planned route %s without claiming booking success", (path, title) => {
    renderAt(path);

    expect(screen.getByRole("heading", { name: title })).toBeInTheDocument();
    expect(screen.getByText(/planned — not implemented/i)).toBeInTheDocument();
    expect(screen.queryByText(/booking confirmed/i)).not.toBeInTheDocument();
  });

  it("renders a working registration form without an email-verification page", () => {
    renderAt("/register");
    expect(screen.getByRole("heading", { name: "Create your account" })).toBeInTheDocument();
    expect(screen.getByLabelText("Generated email address")).toHaveAttribute("readonly");
  });

  it("redirects the old email-verification URL to registration", () => {
    renderAt("/verify-email");
    expect(screen.getByRole("heading", { name: "Create your account" })).toBeInTheDocument();
  });
});
