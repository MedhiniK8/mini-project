import { afterEach, describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { MemoryRouter, Route, Routes, useLocation } from "react-router-dom";
import { AdminAuthProvider } from "../adminAuth.jsx";
import AdminLayout from "../components/AdminLayout.jsx";
import { AdminBookingsPage, AdminBlockoutsPage, AdminCourtsPage } from "./AdminPages.jsx";

function response(body, status = 200) {
  return {
    ok: status >= 200 && status < 300,
    status,
    text: async () => JSON.stringify(body),
  };
}

function renderAdminPage(Page) {
  return render(
    <MemoryRouter>
      <AdminAuthProvider><Page /></AdminAuthProvider>
    </MemoryRouter>,
  );
}

function AdminLocationProbe() {
  const location = useLocation();
  return <p data-testid="admin-location">{location.pathname}</p>;
}

function renderAdminLayout(path = "/admin") {
  setupAdminFetch();
  return render(
    <MemoryRouter initialEntries={[path]}>
      <AdminAuthProvider>
        <Routes>
          <Route
            path="/admin/*"
            element={<AdminLayout><AdminLocationProbe /></AdminLayout>}
          />
        </Routes>
      </AdminAuthProvider>
    </MemoryRouter>,
  );
}

function setupAdminFetch(overrides = {}) {
  const fetchMock = vi.fn(async (input) => {
    const url = new URL(String(input));
    if (url.pathname === "/api/admin/me") {
      return response({ user: { full_name: "Admin" }, csrf_token: "csrf-test" });
    }
    if (overrides[url.pathname]) return overrides[url.pathname](url);
    if (url.pathname === "/api/admin/sports") {
      return response([{ sport_id: "sport-1", name: "Basketball" }]);
    }
    if (url.pathname === "/api/admin/courts") return response([]);
    if (url.pathname === "/api/admin/bookings") return response([]);
    if (url.pathname === "/api/admin/blockouts") return response([]);
    return response([]);
  });
  vi.stubGlobal("fetch", fetchMock);
  return fetchMock;
}

function setupBlockoutFetch(initialBlocks = []) {
  let blocks = initialBlocks;
  let submittedBlockout;
  const fetchMock = vi.fn(async (input, options = {}) => {
    const url = new URL(String(input));
    if (url.pathname === "/api/admin/me") {
      return response({ user: { full_name: "Admin" }, csrf_token: "csrf-test" });
    }
    if (url.pathname === "/api/admin/sports") {
      return response([{ sport_id: "sport-1", name: "Basketball" }]);
    }
    if (url.pathname === "/api/admin/courts") {
      return response([{
        court_id: "court-1",
        sport_id: "sport-1",
        court_number: "A1",
        active: true,
      }]);
    }
    if (url.pathname === "/api/admin/blockouts" && options.method === "POST") {
      submittedBlockout = JSON.parse(options.body);
      blocks = [{
        blockout_id: "block-1",
        sport: "Basketball",
        court: "A1",
        ...submittedBlockout,
        status: "active",
        created_at: "2030-04-01T00:00:00Z",
      }];
      return response(blocks[0], 201);
    }
    if (url.pathname === "/api/admin/blockouts/block-1/cancel") {
      blocks = blocks.map((item) => ({ ...item, status: "cancelled" }));
      return response(blocks[0]);
    }
    if (url.pathname === "/api/admin/blockouts") return response(blocks);
    return response([]);
  });
  vi.stubGlobal("fetch", fetchMock);
  return { fetchMock, getSubmittedBlockout: () => submittedBlockout };
}

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

describe("Admin page interactions", () => {
  it("keeps the announcement notification bar off AdminLayout pages", async () => {
    renderAdminLayout();

    await screen.findByText("Admin");
    expect(document.querySelector(".announcement-notification")).toBeNull();
  });

  it("opens a closed sidebar and navigates to all seven Admin pages", async () => {
    renderAdminLayout();
    const destinations = [
      ["Home", "/admin"],
      ["Announcements", "/admin/announcements"],
      ["Bookings", "/admin/bookings"],
      ["Block Out", "/admin/blockouts"],
      ["Sports", "/admin/sports"],
      ["Courts", "/admin/courts"],
      ["Equipment", "/admin/equipment"],
    ];
    const openButton = await screen.findByRole("button", { name: "Open admin navigation" });
    expect(openButton).toHaveAttribute("aria-expanded", "false");
    expect(screen.queryByRole("navigation", { name: "Admin navigation" })).not.toBeInTheDocument();

    for (const [label, path] of destinations) {
      fireEvent.click(screen.getByRole("button", { name: "Open admin navigation" }));
      const navigation = await screen.findByRole("navigation", { name: "Admin navigation" });
      const link = within(navigation).getByRole("link", { name: label });
      expect(link).toHaveAttribute("href", path);
      if (path === "/admin") {
        expect(link).toHaveAttribute("aria-current", "page");
        expect(link).toHaveClass("active");
      }

      fireEvent.click(link);
      await waitFor(() => expect(screen.getByTestId("admin-location")).toHaveTextContent(path));
      expect(screen.getByRole("button", { name: "Open admin navigation" }))
        .toHaveAttribute("aria-expanded", "false");
    }

    fireEvent.click(screen.getByRole("button", { name: "Open admin navigation" }));
    fireEvent.click(screen.getByRole("button", { name: "Close admin navigation" }));
    expect(screen.getByRole("button", { name: "Open admin navigation" }))
      .toHaveAttribute("aria-expanded", "false");
  });

  it("closes the sidebar on outside click and Escape, restoring menu-button focus", async () => {
    renderAdminLayout();
    const openButton = await screen.findByRole("button", { name: "Open admin navigation" });
    fireEvent.click(openButton);
    await screen.findByRole("navigation", { name: "Admin navigation" });

    fireEvent.click(screen.getByRole("button", { name: "Close navigation overlay" }));
    expect(openButton).toHaveAttribute("aria-expanded", "false");
    expect(openButton).toHaveFocus();

    fireEvent.click(openButton);
    await screen.findByRole("navigation", { name: "Admin navigation" });
    fireEvent.keyDown(document, { key: "Escape" });

    expect(openButton).toHaveAttribute("aria-expanded", "false");
    expect(openButton).toHaveFocus();
    expect(screen.queryByRole("navigation", { name: "Admin navigation" })).not.toBeInTheDocument();
  });

  it("sends booking date, sport, court, and status filters to the API", async () => {
    const fetchMock = setupAdminFetch({
      "/api/admin/courts": () => response([{
        court_id: "court-1",
        sport_id: "sport-1",
        sport: "Basketball",
        court_name: "North Court",
      }]),
    });
    renderAdminPage(AdminBookingsPage);

    await screen.findByLabelText("Date (Asia/Kolkata)");
    fireEvent.change(screen.getByLabelText("Date (Asia/Kolkata)"), {
      target: { value: "2030-04-03" },
    });
    await screen.findByLabelText("Sport");
    fireEvent.change(screen.getByLabelText("Sport"), {
      target: { value: "sport-1" },
    });
    await screen.findByLabelText("Court");
    fireEvent.change(screen.getByLabelText("Court"), {
      target: { value: "court-1" },
    });
    await screen.findByLabelText("Status");
    fireEvent.change(screen.getByLabelText("Status"), {
      target: { value: "cancelled" },
    });

    await waitFor(() => {
      expect(fetchMock.mock.calls.some(([input]) => {
        const url = new URL(String(input));
        return url.pathname === "/api/admin/bookings"
          && url.searchParams.get("date") === "2030-04-03"
          && url.searchParams.get("sport_id") === "sport-1"
          && url.searchParams.get("court_id") === "court-1"
          && url.searchParams.get("status") === "cancelled";
      })).toBe(true);
    });
  });

  it("creates courts with initial status, timezone, and selected operating hours", async () => {
    let submittedBody;
    const fetchMock = setupAdminFetch({
      "/api/admin/courts": (url) => {
        if (url.search) return response([]);
        if (submittedBody) return response([]);
        return response([]);
      },
    });
    fetchMock.mockImplementation(async (input, options = {}) => {
      const url = new URL(String(input));
      if (url.pathname === "/api/admin/me") {
        return response({ user: { full_name: "Admin" }, csrf_token: "csrf-test" });
      }
      if (url.pathname === "/api/admin/sports") {
        return response([{ sport_id: "sport-1", name: "Basketball" }]);
      }
      if (url.pathname === "/api/admin/courts" && options.method === "POST") {
        submittedBody = JSON.parse(options.body);
        return response({ court_id: "court-1", active: false }, 201);
      }
      if (url.pathname === "/api/admin/courts") return response([]);
      return response([]);
    });
    renderAdminPage(AdminCourtsPage);

    await screen.findByLabelText("Court name");
    fireEvent.change(screen.getByLabelText("Sport"), { target: { value: "sport-1" } });
    fireEvent.change(screen.getByLabelText("Court name"), { target: { value: "North Court" } });
    fireEvent.change(screen.getByLabelText("Court number"), { target: { value: "A1" } });
    fireEvent.change(screen.getByLabelText("Capacity"), { target: { value: "12" } });
    fireEvent.change(screen.getByLabelText("Timezone"), { target: { value: "Asia/Kolkata" } });
    fireEvent.change(screen.getByLabelText("Initial status"), { target: { value: "false" } });
    fireEvent.click(document.querySelector('input[name="enabled_0"]'));
    fireEvent.click(screen.getByRole("button", { name: "Add court" }));

    await waitFor(() => expect(submittedBody).toBeDefined());
    expect(submittedBody).toMatchObject({
      sport_id: "sport-1",
      court_number: "A1",
      court_name: "North Court",
      capacity: 12,
      timezone: "Asia/Kolkata",
      active: false,
      operating_hours: [
        { weekday: 0, opens_at: "09:00", closes_at: "17:00" },
      ],
    });
    expect(fetchMock.mock.calls.some(([input, options]) =>
      new URL(String(input)).pathname === "/api/admin/courts"
      && options.method === "POST",
    )).toBe(true);
  });

  it("shows blockout cancellation API failures", async () => {
    vi.spyOn(window, "confirm").mockReturnValue(true);
    setupAdminFetch({
      "/api/admin/blockouts": (url) => {
        if (url.pathname === "/api/admin/blockouts") {
          return response([{
            blockout_id: "block-1",
            sport: "Basketball",
            court: "1",
            start: "2030-04-03T09:00:00Z",
            end: "2030-04-03T10:00:00Z",
            status: "active",
            created_at: "2030-04-01T00:00:00Z",
          }]);
        }
        return response([]);
      },
    }).mockImplementation(async (input, options = {}) => {
      const url = new URL(String(input));
      if (url.pathname === "/api/admin/me") {
        return response({ user: { full_name: "Admin" }, csrf_token: "csrf-test" });
      }
      if (url.pathname === "/api/admin/blockouts" && options.method === "POST") {
        return response({ detail: "unavailable" }, 503);
      }
      if (url.pathname.endsWith("/cancel")) {
        return response({ detail: "unavailable" }, 503);
      }
      if (url.pathname === "/api/admin/blockouts") {
        return response([{
          blockout_id: "block-1",
          sport: "Basketball",
          court: "1",
          start: "2030-04-03T09:00:00Z",
          end: "2030-04-03T10:00:00Z",
          status: "active",
          created_at: "2030-04-01T00:00:00Z",
        }]);
      }
      if (url.pathname === "/api/admin/sports") return response([{ sport_id: "sport-1", name: "Basketball" }]);
      if (url.pathname === "/api/admin/courts") return response([]);
      return response([]);
    });
    renderAdminPage(AdminBlockoutsPage);

    fireEvent.click(await screen.findByRole("button", { name: "Cancel" }));
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "The service is temporarily unavailable.",
    );
  });

  it("creates a blockout with the selected sport, court, interval, and reason", async () => {
    const { getSubmittedBlockout } = setupBlockoutFetch();
    renderAdminPage(AdminBlockoutsPage);

    fireEvent.change(await screen.findByLabelText("Sport"), {
      target: { value: "sport-1" },
    });
    await screen.findByRole("option", { name: "Court A1" });
    fireEvent.change(screen.getByLabelText("Court"), { target: { value: "court-1" } });
    fireEvent.change(screen.getByLabelText("Start"), {
      target: { value: "2030-04-03T09:00" },
    });
    fireEvent.change(screen.getByLabelText("End"), {
      target: { value: "2030-04-03T10:00" },
    });
    fireEvent.change(screen.getByLabelText("Reason"), {
      target: { value: "Maintenance" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Create blockout" }));

    expect(await screen.findByText("Blockout created.")).toBeInTheDocument();
    expect(getSubmittedBlockout()).toEqual({
      sport_id: "sport-1",
      court_id: "court-1",
      start: new Date("2030-04-03T09:00").toISOString(),
      end: new Date("2030-04-03T10:00").toISOString(),
      reason: "Maintenance",
    });
  });

  it("rejects a blockout whose end is not later than its start", async () => {
    const { fetchMock } = setupBlockoutFetch();
    renderAdminPage(AdminBlockoutsPage);
    await screen.findByLabelText("Start");
    fireEvent.change(screen.getByLabelText("Start"), {
      target: { value: "2030-04-03T09:00" },
    });
    fireEvent.change(screen.getByLabelText("End"), {
      target: { value: "2030-04-03T09:00" },
    });
    fireEvent.submit(screen.getByRole("button", { name: "Create blockout" }).closest("form"));

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "End time must be later than start time.",
    );
    expect(fetchMock.mock.calls.some(([input, options]) =>
      new URL(String(input)).pathname === "/api/admin/blockouts"
      && options.method === "POST",
    )).toBe(false);
  });

  it("cancels and visibly updates an active blockout", async () => {
    vi.spyOn(window, "confirm").mockReturnValue(true);
    setupBlockoutFetch([{
      blockout_id: "block-1",
      sport: "Basketball",
      court: "A1",
      start: "2030-04-03T09:00:00Z",
      end: "2030-04-03T10:00:00Z",
      status: "active",
      reason: "Maintenance",
      created_at: "2030-04-01T00:00:00Z",
    }]);
    renderAdminPage(AdminBlockoutsPage);

    fireEvent.click(await screen.findByRole("button", { name: "Cancel" }));

    expect(await screen.findByText("Blockout cancelled.")).toBeInTheDocument();
    expect(screen.getByText("cancelled")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Cancel" })).not.toBeInTheDocument();
  });

  it("keeps the admin session and page visible when logout fails", async () => {
    setupAdminFetch({
      "/api/admin/logout": () => response({ detail: "unavailable" }, 503),
    });
    render(
      <MemoryRouter initialEntries={["/admin"]}>
        <Routes>
          <Route
            path="/admin"
            element={(
              <AdminAuthProvider>
                <AdminLayout><p>Protected admin content</p></AdminLayout>
              </AdminAuthProvider>
            )}
          />
          <Route path="/login" element={<p>Common login page</p>} />
        </Routes>
      </MemoryRouter>,
    );

    await screen.findByText("Admin");
    fireEvent.click(screen.getByRole("button", { name: "Log out" }));

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "The service is temporarily unavailable.",
    );
    expect(screen.getByText("Protected admin content")).toBeInTheDocument();
    expect(screen.queryByText("Common login page")).not.toBeInTheDocument();
  });
});
