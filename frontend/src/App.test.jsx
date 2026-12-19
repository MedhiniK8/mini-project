import { afterEach, describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { AuthProvider } from "./auth.jsx";
import { AppRoutes } from "./App.jsx";
import { AdminAuthProvider } from "./adminAuth.jsx";

function mockResponse(body, status = 200) {
  return {
    ok: status >= 200 && status < 300,
    status,
    json: async () => body,
  };
}

function installDefaultFetch(overrides = {}) {
  const fetchMock = vi.fn((request, options = {}) => {
    const url = new URL(String(request));
    if (overrides[url.pathname]) {
      return Promise.resolve(overrides[url.pathname](url, options));
    }
    if (url.pathname === "/api/auth/me") {
      return Promise.resolve(mockResponse({ detail: "Not logged in." }, 401));
    }
    if (url.pathname === "/api/admin/me") {
      return Promise.resolve(mockResponse({ detail: "Not logged in." }, 401));
    }
    if (url.pathname === "/api/sports") return Promise.resolve(mockResponse([]));
    if (url.pathname === "/api/equipment") return Promise.resolve(mockResponse([]));
    if (url.pathname === "/api/site-info") {
      return Promise.resolve(mockResponse({ name: "CourtSide" }));
    }
    return Promise.resolve(mockResponse([]));
  });
  vi.stubGlobal("fetch", fetchMock);
  return fetchMock;
}

function renderAt(path, fetchOverrides = {}) {
  const fetchMock = installDefaultFetch(fetchOverrides);
  const view = render(
    <MemoryRouter initialEntries={[path]}>
      <AuthProvider>
        <AdminAuthProvider><AppRoutes /></AdminAuthProvider>
      </AuthProvider>
    </MemoryRouter>,
  );
  return { ...view, fetchMock };
}

function renderAdminAt(path) {
  installDefaultFetch();
  return render(
    <MemoryRouter initialEntries={[path]}>
      <AuthProvider>
        <AdminAuthProvider><AppRoutes /></AdminAuthProvider>
      </AuthProvider>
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

  it("renders a common login form without a role selector", () => {
    renderAt("/login");

    expect(screen.getByRole("heading", { name: "Log in" })).toBeInTheDocument();
    expect(screen.getByLabelText("Email")).toBeInTheDocument();
    expect(screen.getByLabelText("Password")).toBeInTheDocument();
    expect(screen.queryByLabelText(/role|account type/i)).not.toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Register an administrator" }))
      .toHaveAttribute("href", "/admin/register");
  });

  it("authenticates a Student and loads Player Home data immediately", async () => {
    const { fetchMock } = renderAt("/login", {
      "/api/auth/common-login": () => mockResponse({
        account_type: "student",
        user: {
          full_name: "Asha Reddy",
          usn: "01fe26bcs001",
          email: "asha@example.com",
          branch: "BCS",
          mobile_number: "9876543210",
        },
        csrf_token: "student-csrf",
      }),
      "/api/announcements/unread": () => mockResponse([{
        announcement_id: "announcement-1",
        content: "Court maintenance this weekend.",
        is_read: false,
      }]),
      "/api/sports": () => mockResponse([{
        sport_id: "sport-1",
        name: "Basketball",
        description: "Team play.",
      }]),
      "/api/sports/sport-1/courts": () => mockResponse([{
        court_id: "court-1",
        court_number: "A1",
      }]),
      "/api/equipment": () => mockResponse([{ equipment_id: "equipment-1", name: "Basketballs" }]),
      "/api/bookings/mine": () => mockResponse([]),
    });

    expect(await screen.findByRole("button", { name: "Log in" })).toBeInTheDocument();
    fireEvent.change(screen.getByLabelText("Email"), { target: { value: "asha@example.com" } });
    fireEvent.change(screen.getByLabelText("Password"), { target: { value: "StudentPass123" } });
    fireEvent.click(screen.getByRole("button", { name: "Log in" }));

    expect(await screen.findByRole("heading", { name: /make room/i })).toBeInTheDocument();
    expect(screen.getByText("Asha Reddy")).toBeInTheDocument();
    expect(await screen.findByRole("link", { name: "Court maintenance this weekend." })).toHaveAttribute(
      "href", "/announcements?selected=announcement-1",
    );
    expect(await screen.findByRole("heading", { name: "Basketball" })).toBeInTheDocument();
    expect(document.querySelector(".hero-image-placeholder")).toBeInTheDocument();

    const requestPaths = fetchMock.mock.calls.map(([request]) => new URL(String(request)).pathname);
    for (const path of [
      "/api/announcements/unread",
      "/api/sports",
      "/api/sports/sport-1/courts",
      "/api/equipment",
      "/api/bookings/mine",
    ]) {
      expect(requestPaths.filter((requestPath) => requestPath === path)).toHaveLength(1);
    }
  });

  it("restores an authenticated Player on Home after a browser refresh", async () => {
    renderAt("/", {
      "/api/auth/me": () => mockResponse({
        user: {
          full_name: "Asha Reddy",
          usn: "01fe26bcs001",
          email: "asha@example.com",
          branch: "BCS",
          mobile_number: "9876543210",
        },
        csrf_token: "student-csrf",
      }),
      "/api/announcements/active": () => mockResponse([]),
      "/api/sports": () => mockResponse([]),
      "/api/bookings/mine": () => mockResponse([]),
    });

    expect(await screen.findByRole("heading", { name: /make room/i })).toBeInTheDocument();
    expect(await screen.findByRole("link", { name: /Asha Reddy/i })).toBeInTheDocument();
    expect(await screen.findByText(/no sports are currently configured/i)).toBeInTheDocument();
  });

  it("loads Home again after navigating away and returning", async () => {
    const { fetchMock } = renderAt("/", {
      "/api/auth/me": () => mockResponse({
        user: {
          full_name: "Asha Reddy",
          usn: "01fe26bcs001",
          email: "asha@example.com",
          branch: "BCS",
          mobile_number: "9876543210",
        },
        csrf_token: "student-csrf",
      }),
      "/api/announcements/active": () => mockResponse([]),
      "/api/sports": () => mockResponse([]),
      "/api/bookings/mine": () => mockResponse([]),
    });

    expect(await screen.findByText(/no sports are currently configured/i)).toBeInTheDocument();
    const navigation = screen.getByRole("navigation", { name: "Main navigation" });
    fireEvent.click(within(navigation).getByRole("link", { name: "About Us" }));
    expect(await screen.findByRole("heading", { name: /more time for the game/i }))
      .toBeInTheDocument();

    fireEvent.click(within(screen.getByRole("navigation", { name: "Main navigation" }))
      .getByRole("link", { name: "Home" }));
    expect(await screen.findByText(/no sports are currently configured/i)).toBeInTheDocument();
    expect(fetchMock.mock.calls.filter(([request]) => (
      new URL(String(request)).pathname === "/api/sports"
    ))).toHaveLength(2);
  });

  it("authenticates an Admin and redirects to the Admin dashboard", async () => {
    const adminSession = {
      account_type: "admin",
      user: {
        id: "admin-id",
        full_name: "Court Admin",
        email: "admin@example.com",
        mobile_number: "9876543210",
        account_type: "admin",
      },
      csrf_token: "admin-csrf",
    };
    renderAt("/login", {
      "/api/auth/common-login": () => mockResponse(adminSession),
    });

    await screen.findByRole("button", { name: "Log in" });
    fireEvent.change(screen.getByLabelText("Email"), { target: { value: "admin@example.com" } });
    fireEvent.change(screen.getByLabelText("Password"), { target: { value: "AdminPass123" } });
    fireEvent.click(screen.getByRole("button", { name: "Log in" }));

    expect(await screen.findByRole("heading", { name: "Admin Home" })).toBeInTheDocument();
    expect(screen.getByText("Court Admin")).toBeInTheDocument();
  });

  it("does not let stale identity checks overwrite the newly authenticated role", async () => {
    let resolveStudentIdentity;
    let resolveAdminIdentity;
    const adminSession = {
      account_type: "admin",
      user: {
        id: "admin-id",
        full_name: "Court Admin",
        email: "admin@example.com",
        mobile_number: "9876543210",
        account_type: "admin",
      },
      csrf_token: "admin-csrf",
    };
    renderAt("/login", {
      "/api/auth/me": () => new Promise((resolve) => { resolveStudentIdentity = resolve; }),
      "/api/admin/me": () => new Promise((resolve) => { resolveAdminIdentity = resolve; }),
      "/api/auth/common-login": () => mockResponse(adminSession),
    });

    fireEvent.change(await screen.findByLabelText("Email"), {
      target: { value: "admin@example.com" },
    });
    fireEvent.change(screen.getByLabelText("Password"), {
      target: { value: "AdminPass123" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Log in" }));
    expect(await screen.findByRole("heading", { name: "Admin Home" })).toBeInTheDocument();

    resolveStudentIdentity(mockResponse({ detail: "Not logged in." }, 401));
    resolveAdminIdentity(mockResponse({ detail: "Not logged in." }, 401));
    await waitFor(() => expect(screen.getByText("Court Admin")).toBeInTheDocument());
    expect(screen.queryByRole("heading", { name: "Log in" })).not.toBeInTheDocument();
  });

  it("shows a common login error and remains on the login page for invalid credentials", async () => {
    renderAt("/login", {
      "/api/auth/common-login": () => mockResponse(
        { detail: "Email or password is incorrect." },
        401,
      ),
    });

    fireEvent.change(await screen.findByLabelText("Email"), {
      target: { value: "wrong@example.com" },
    });
    fireEvent.change(screen.getByLabelText("Password"), { target: { value: "wrong" } });
    fireEvent.click(screen.getByRole("button", { name: "Log in" }));

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Email or password is incorrect.",
    );
    expect(screen.getByRole("heading", { name: "Log in" })).toBeInTheDocument();
  });

  it("redirects the former Admin login URL to the common login page", async () => {
    renderAdminAt("/admin/login");

    expect(await screen.findByRole("heading", { name: "Log in" })).toBeInTheDocument();
    expect(screen.queryByRole("heading", { name: "Admin login" })).not.toBeInTheDocument();
  });

  it("keeps a Student session out of protected Admin routes", async () => {
    renderAt("/admin/courts", {
      "/api/auth/me": () => mockResponse({
        user: {
          full_name: "Asha Reddy",
          usn: "01fe26bcs001",
          email: "asha@example.com",
          branch: "BCS",
          mobile_number: "9876543210",
        },
        csrf_token: "student-csrf",
      }),
      "/api/admin/me": () => mockResponse({ detail: "Administrator access required." }, 403),
    });

    expect(await screen.findByRole("heading", { name: "Log in" })).toBeInTheDocument();
    expect(screen.queryByText("Admin Home")).not.toBeInTheDocument();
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

  it("opens the public announcements page for logged-out visitors", async () => {
    renderAt("/announcements?selected=public-1", {
      "/api/announcements/public": () => mockResponse([{
        announcement_id: "public-1",
        content: "Public campus update",
        start_at: "2026-12-17T00:00:00Z",
        end_at: "2026-12-24T00:00:00Z",
        published_at: "2026-12-17T00:00:00Z",
      }]),
    });

    expect(await screen.findByRole("heading", { name: "Announcements" })).toBeInTheDocument();
    expect(await screen.findByRole("button", { name: /public announcement: public campus update/i }))
      .toHaveClass("announcement-card-action");
    expect(screen.getByRole("link", { name: "Log in" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Mark all as read" })).not.toBeInTheDocument();
  });

  it("renders registration without email verification", () => {
    renderAt("/register");
    expect(screen.getByRole("heading", { name: "Create your account" })).toBeInTheDocument();
    expect(screen.getByLabelText("Generated email address")).toHaveAttribute("readonly");
    expect(screen.queryByText(/otp|verification code/i)).not.toBeInTheDocument();
  });

  it("requires the complete registration identity and secret fields", async () => {
    renderAdminAt("/admin/register");

    expect(await screen.findByRole("heading", { name: "Register" })).toBeInTheDocument();
    for (const label of [
      "Full Name",
      "Email",
      "Mobile Number",
      "Password",
      "Confirm Password",
      "Admin Registration Secret",
    ]) {
      expect(screen.getByLabelText(label)).toBeRequired();
    }
    expect(screen.getByRole("link", { name: "Log in" })).toHaveAttribute("href", "/login");
  });
});
