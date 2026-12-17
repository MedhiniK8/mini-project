import { afterEach, describe, expect, it, vi } from "vitest";
import { cleanup, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { AuthProvider } from "./auth.jsx";
import { AppRoutes } from "./App.jsx";

function mockResponse(body, status = 200) {
  return {
    ok: status >= 200 && status < 300,
    status,
    json: async () => body,
  };
}

function installDefaultFetch() {
  vi.stubGlobal("fetch", vi.fn((request) => {
    const url = String(request);
    if (url.includes("/api/auth/me")) {
      return Promise.resolve(mockResponse({ detail: "Not logged in." }, 401));
    }
    if (url.includes("/api/sports")) return Promise.resolve(mockResponse([]));
    if (url.includes("/api/equipment")) return Promise.resolve(mockResponse([]));
    if (url.includes("/api/site-info")) {
      return Promise.resolve(mockResponse({ name: "CourtSide" }));
    }
    return Promise.resolve(mockResponse([]));
  }));
}

function renderAt(path) {
  installDefaultFetch();
  return render(
    <MemoryRouter initialEntries={[path]}>
      <AuthProvider><AppRoutes /></AuthProvider>
    </MemoryRouter>,
  );
}

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

describe("application routes", () => {
  it("renders a public home page with account navigation and Explore", async () => {
    renderAt("/");

    expect(screen.getByRole("heading", { name: /make room/i })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Log in" })).toHaveAttribute("href", "/login");
    expect(screen.getByRole("link", { name: "Create account" })).toHaveAttribute("href", "/register");
    expect(screen.getByRole("button", { name: "Explore Sports" })).toBeInTheDocument();
    await waitFor(() => expect(screen.getByText(/no sports are currently configured/i)).toBeInTheDocument());
  });

  it("renders the login split-screen form", () => {
    renderAt("/login");

    expect(screen.getByRole("heading", { name: "Log in" })).toBeInTheDocument();
    expect(screen.getByLabelText("Email")).toBeInTheDocument();
    expect(screen.getByLabelText("Password")).toBeInTheDocument();
  });

  it.each(["/dashboard", "/my-bookings", "/settings"])(
    "protects student route %s and redirects guests to login",
    async (path) => {
      renderAt(path);
      await waitFor(() => expect(screen.getByRole("heading", { name: "Log in" })).toBeInTheDocument());
    },
  );

  it("shows catalog-backed court booking without inventing courts", async () => {
    renderAt("/booking");

    expect(screen.getByRole("heading", { name: "Book a court" })).toBeInTheDocument();
    await waitFor(() => expect(screen.getByText(/no sports are available/i)).toBeInTheDocument());
  });

  it("renders a public About page", () => {
    renderAt("/about");
    expect(screen.getByRole("heading", { name: /more time for the game/i })).toBeInTheDocument();
  });

  it("renders registration without email verification", () => {
    renderAt("/register");
    expect(screen.getByRole("heading", { name: "Create your account" })).toBeInTheDocument();
    expect(screen.getByLabelText("Generated email address")).toHaveAttribute("readonly");
    expect(screen.queryByText(/otp|verification code/i)).not.toBeInTheDocument();
  });
});
