import { afterEach, describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { AuthProvider } from "../auth.jsx";
import { AdminAuthProvider } from "../adminAuth.jsx";
import LoginPage from "./LoginPage.jsx";
import BookingPage from "./BookingPage.jsx";

const sportId = "11111111-1111-4111-8111-111111111111";
const courtId = "22222222-2222-4222-8222-222222222222";
const equipmentId = "33333333-3333-4333-8333-333333333333";

function response(body, status = 200) {
  return {
    ok: status >= 200 && status < 300,
    status,
    text: async () => JSON.stringify(body),
  };
}

function rawResponse(body, status = 200) {
  return { ok: status >= 200 && status < 300, status, text: async () => body };
}

function setupFetch({
  withEquipment = false,
  equipmentAvailable = true,
  equipmentRequestFails = false,
  facilityConfigured = true,
  timezone = "UTC",
  intervalDay = 2,
  intervalStart,
  intervalEnd,
  bookingResponses = [],
  calendarResponses = [],
  calendarFailsAfterBooking = false,
  authMeResponse,
} = {}) {
  const now = new Date();
  const todayParts = new Intl.DateTimeFormat("en-CA", {
    timeZone: timezone,
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
  }).formatToParts(now);
  const todayValues = Object.fromEntries(todayParts.map(({ type, value }) => [type, value]));
  const todayString = `${todayValues.year}-${todayValues.month}-${todayValues.day}`;
  const today = new Date(`${todayString}T12:00:00.000Z`);
  const days = Array.from({ length: 7 }, (_, index) => {
    const date = new Date(today);
    date.setUTCDate(today.getUTCDate() + index);
    return date.toISOString().slice(0, 10);
  });
  const start = intervalStart || `${days[intervalDay]}T12:00:00.000Z`;
  const end = intervalEnd || `${days[intervalDay]}T13:00:00.000Z`;
  const calendar = {
    configured: facilityConfigured,
    court_id: courtId,
    sport_id: sportId,
    ...(facilityConfigured ? { timezone } : {}),
    days: facilityConfigured ? days.map((date) => ({
      date,
      configured: true,
      intervals: date === days[intervalDay] ? [{ start, end, status: "FREE" }] : [],
    })) : [],
  };
  let bookingResponseIndex = 0;
  let calendarResponseIndex = 0;
  let bookingWasAttempted = false;
  const fetch = vi.fn(async (request, options = {}) => {
    const url = new URL(String(request));
    if (url.pathname === "/api/auth/me") {
      if (authMeResponse) return authMeResponse;
      return response({
        csrf_token: "test-csrf-token",
        user: { full_name: "Mira Reddy", usn: "01fe26bcs001", email: "student@gmail.com" },
      });
    }
    if (url.pathname === "/api/admin/me") {
      return response({ detail: "Not logged in." }, 401);
    }
    if (url.pathname === "/api/auth/common-login" && options.method === "POST") {
      return response({
        account_type: "student",
        csrf_token: "test-csrf-token",
        user: { full_name: "Mira Reddy", usn: "01fe26bcs001", email: "student@gmail.com" },
      });
    }
    if (url.pathname === "/api/auth/login" && options.method === "POST") {
      return response({
        csrf_token: "test-csrf-token",
        user: { full_name: "Mira Reddy", usn: "01fe26bcs001", email: "student@gmail.com" },
      });
    }
    if (url.pathname === "/api/sports") {
      return response([{
        sport_id: sportId,
        name: "Basketball",
        description: "Team play.",
        configured: facilityConfigured,
        ...(facilityConfigured
          ? { min_players: 1, max_players: 20 }
          : {}),
      }]);
    }
    if (url.pathname === `/api/sports/${sportId}/courts`) {
      return response([{
        court_id: courtId,
        court_number: 1,
        ...(facilityConfigured ? { capacity: 10, timezone } : {}),
        operating_hours: facilityConfigured
          ? Array.from({ length: 7 }, (_, weekday) => ({
            weekday,
            opens_at: "06:00",
            closes_at: "20:00",
          }))
          : [],
        configured: facilityConfigured,
      }]);
    }
    if (url.pathname === "/api/equipment") {
      if (equipmentRequestFails) throw new Error("Equipment catalog is unavailable.");
      return response(withEquipment ? [{ equipment_id: equipmentId, name: "Basketball" }] : []);
    }
    if (url.pathname === `/api/courts/${courtId}/calendar`) {
      if (calendarFailsAfterBooking && bookingWasAttempted) {
        return response({ detail: "Database connection details are private." }, 503);
      }
      const next = calendarResponses[calendarResponseIndex++];
      if (next instanceof Error) throw next;
      if (next) return next;
      return response(calendar);
    }
    if (url.pathname === "/api/bookings/equipment-preview") {
      return response({
        equipment: [{
          equipment_id: equipmentId,
          name: "Basketball",
          requested: 1,
          available: equipmentAvailable ? 1 : 0,
          is_available: equipmentAvailable,
        }],
      });
    }
    if (url.pathname === "/api/bookings" && options.method === "POST") {
      bookingWasAttempted = true;
      const next = bookingResponses[bookingResponseIndex++];
      if (next instanceof Error) throw next;
      if (next?.response) return next.response;
      if (next) return response(next.body, next.status);
      return response({
        booking_id: "44444444-4444-4444-8444-444444444444",
        reference: "SB-ABCDE12345",
        status: "confirmed",
      }, 201);
    }
    return response([]);
  });
  vi.stubGlobal("fetch", fetch);
  return { fetch, day: days[2] };
}

function renderBooking() {
  return render(
    <MemoryRouter initialEntries={["/booking"]}>
      <AuthProvider>
        <AdminAuthProvider>
          <Routes>
            <Route path="/booking" element={<BookingPage />} />
            <Route path="/login" element={<LoginPage />} />
          </Routes>
        </AdminAuthProvider>
      </AuthProvider>
    </MemoryRouter>,
  );
}

async function openBookingDetails() {
  await screen.findAllByRole("tab");
  fireEvent.click(screen.getAllByRole("tab")[2]);
  fireEvent.click(await screen.findByRole("button", { name: /free 12:00 to 13:00/i }));
  return screen.findByRole("heading", { name: "Booking Details" });
}

async function openBookingConfirmation() {
  await openBookingDetails();
  fireEvent.click(screen.getByRole("button", { name: "Next" }));
  return screen.findByRole("heading", { name: "Confirm Booking" });
}

afterEach(() => {
  cleanup();
  window.sessionStorage.clear();
  vi.unstubAllGlobals();
});

describe("booking flow", () => {
  it("uses a separate details and confirmation card and saves only on explicit confirmation", async () => {
    const { fetch, day } = setupFetch();
    renderBooking();

    await screen.findAllByRole("tab");
    fireEvent.click(screen.getAllByRole("tab")[2]);
    fireEvent.click(await screen.findByRole("button", { name: /free 12:00 to 13:00/i }));

    expect(await screen.findByRole("heading", { name: "Booking Details" })).toBeInTheDocument();
    const playerCount = screen.getByRole("spinbutton");
    expect(playerCount).toHaveAttribute("min", "1");
    expect(playerCount).toHaveAttribute("max", "10");
    expect(screen.getByText(/Allowed players for Basketball: 1\s*[–-]\s*10/)).toBeInTheDocument();
    expect(screen.queryByText(/player limits have not been configured/i)).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Next" }));
    expect(await screen.findByRole("heading", { name: "Confirm Booking" })).toBeInTheDocument();
    expect(fetch.mock.calls.some(([request]) => new URL(String(request)).pathname === "/api/bookings")).toBe(false);

    fireEvent.click(screen.getByRole("button", { name: "Confirm Booking" }));
    expect(await screen.findByText("SB-ABCDE12345")).toBeInTheDocument();
    await waitFor(() => {
      expect(fetch.mock.calls.some(([request, options]) => (
        new URL(String(request)).pathname === "/api/bookings" && options.method === "POST"
      ))).toBe(true);
    });
  });

  it("requires explicit consent before continuing without unavailable equipment", async () => {
    setupFetch({ withEquipment: true, equipmentAvailable: false });
    renderBooking();

    await screen.findAllByRole("tab");
    fireEvent.click(screen.getAllByRole("tab")[2]);
    fireEvent.click(await screen.findByRole("button", { name: /free 12:00 to 13:00/i }));
    fireEvent.change(screen.getByLabelText("Basketball quantity"), { target: { value: "1" } });
    fireEvent.click(screen.getByRole("button", { name: "Next" }));

    expect(await screen.findByText(/requested equipment is unavailable/i)).toBeInTheDocument();
    expect(screen.queryByRole("heading", { name: "Confirm Booking" })).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Cancel Booking" }));
    expect(screen.queryByRole("heading", { name: "Booking Details" })).not.toBeInTheDocument();
  });

  it("keeps database-backed sports selectable if the optional equipment catalog fails", async () => {
    setupFetch({ equipmentRequestFails: true });
    renderBooking();

    expect(await screen.findByRole("button", { name: /basketball/i })).toBeInTheDocument();
    await screen.findAllByRole("tab");
    fireEvent.click(screen.getAllByRole("tab")[2]);
    fireEvent.click(await screen.findByRole("button", { name: /free 12:00 to 13:00/i }));
    expect(await screen.findByRole("heading", { name: "Booking Details" })).toBeInTheDocument();
    expect(screen.getByText(/optional equipment could not be loaded/i)).toBeInTheDocument();
    expect(screen.queryByText("No equipment types are configured.")).not.toBeInTheDocument();
  });

  it("reports missing facility timezone instead of waiting indefinitely", async () => {
    setupFetch({ facilityConfigured: false });
    renderBooking();

    expect(await screen.findByText("Court timezone has not been configured.")).toBeInTheDocument();
    expect(screen.getByText("Court operating hours have not been configured.")).toBeInTheDocument();
    expect(screen.getByText(
      "Booking confirmation is unavailable until configuration for court capacity, court timezone, court operating hours, and Basketball player limits is complete.",
    )).toBeInTheDocument();
    expect(screen.queryByText("Loading court timezone…")).not.toBeInTheDocument();
  });

  it("reuses the same idempotency key and payload after an uncertain network failure", async () => {
    const { fetch } = setupFetch({
      bookingResponses: [
        new TypeError("fetch failed"),
        {
          body: {
            booking_id: "44444444-4444-4444-8444-444444444444",
            reference: "SB-ABCDE12345",
            status: "confirmed",
          },
          status: 201,
        },
      ],
    });
    renderBooking();

    await screen.findAllByRole("tab");
    fireEvent.click(screen.getAllByRole("tab")[2]);
    fireEvent.click(await screen.findByRole("button", { name: /free 12:00 to 13:00/i }));
    fireEvent.click(screen.getByRole("button", { name: "Next" }));
    fireEvent.click(await screen.findByRole("button", { name: "Confirm Booking" }));

    expect(await screen.findByRole("button", { name: "Retry Confirmation" })).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Retry Confirmation" }));
    expect(await screen.findByText("SB-ABCDE12345")).toBeInTheDocument();

    const requests = fetch.mock.calls.filter(([request, options]) => (
      new URL(String(request)).pathname === "/api/bookings" && options.method === "POST"
    ));
    expect(requests).toHaveLength(2);
    expect(requests[0][1].headers["Idempotency-Key"]).toBeTruthy();
    expect(requests[1][1].headers["Idempotency-Key"]).toBe(
      requests[0][1].headers["Idempotency-Key"],
    );
    expect(requests[1][1].body).toBe(requests[0][1].body);
  });

  it("restores an unresolved request after a booking page reload", async () => {
    const first = setupFetch({ bookingResponses: [new TypeError("fetch failed")] });
    renderBooking();

    await screen.findAllByRole("tab");
    fireEvent.click(screen.getAllByRole("tab")[2]);
    fireEvent.click(await screen.findByRole("button", { name: /free 12:00 to 13:00/i }));
    fireEvent.click(screen.getByRole("button", { name: "Next" }));
    fireEvent.click(await screen.findByRole("button", { name: "Confirm Booking" }));
    await screen.findByRole("button", { name: "Retry Confirmation" });
    const originalRequest = first.fetch.mock.calls.find(([request, options]) => (
      new URL(String(request)).pathname === "/api/bookings" && options.method === "POST"
    ));

    cleanup();
    const second = setupFetch({
      bookingResponses: [{
        body: {
          booking_id: "44444444-4444-4444-8444-444444444444",
          reference: "SB-ABCDE12345",
          status: "confirmed",
        },
        status: 201,
      }],
    });
    renderBooking();

    expect(await screen.findByRole("button", { name: "Retry Confirmation" })).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Retry Confirmation" }));
    expect(await screen.findByText("SB-ABCDE12345")).toBeInTheDocument();
    const replay = second.fetch.mock.calls.find(([request, options]) => (
      new URL(String(request)).pathname === "/api/bookings" && options.method === "POST"
    ));
    expect(replay[1].headers["Idempotency-Key"]).toBe(
      originalRequest[1].headers["Idempotency-Key"],
    );
    expect(replay[1].body).toBe(originalRequest[1].body);
  });

  it("does not display a cancelled idempotency replay as a successful reservation", async () => {
    setupFetch({
      bookingResponses: [{
        body: {
          booking_id: "44444444-4444-4444-8444-444444444444",
          reference: "SB-ABCDE12345",
          status: "cancelled",
        },
        status: 201,
      }],
    });
    renderBooking();

    await screen.findAllByRole("tab");
    fireEvent.click(screen.getAllByRole("tab")[2]);
    fireEvent.click(await screen.findByRole("button", { name: /free 12:00 to 13:00/i }));
    fireEvent.click(screen.getByRole("button", { name: "Next" }));
    fireEvent.click(await screen.findByRole("button", { name: "Confirm Booking" }));

    expect(await screen.findByText(/already cancelled.*no reservation was created/i)).toBeInTheDocument();
    expect(screen.queryByText("Your court is reserved.")).not.toBeInTheDocument();
    expect(screen.queryByRole("link", { name: "View My Bookings" })).not.toBeInTheDocument();
  });

  it("maps structured booking validation errors to fields and preserves entered values", async () => {
    setupFetch({
      bookingResponses: [{
        body: {
          detail: [{
            loc: ["body", "player_count"],
            msg: "Player count is outside the configured limit.",
            type: "value_error",
          }],
        },
        status: 422,
      }],
    });
    renderBooking();

    await screen.findAllByRole("tab");
    fireEvent.click(screen.getAllByRole("tab")[2]);
    fireEvent.click(await screen.findByRole("button", { name: /free 12:00 to 13:00/i }));
    fireEvent.click(screen.getByRole("button", { name: "Next" }));
    fireEvent.click(await screen.findByRole("button", { name: "Confirm Booking" }));

    expect(await screen.findByRole("heading", { name: "Booking Details" })).toBeInTheDocument();
    const players = screen.getByRole("spinbutton");
    expect(players).toHaveValue(1);
    expect(players).toHaveAttribute("aria-invalid", "true");
    expect(screen.getByText("Player count is outside the configured limit.")).toBeInTheDocument();
  });

  it.each([
    ["court_booked", "This court interval is already booked."],
    ["court_blocked", "This interval is blocked by facility administration."],
    ["court_unavailable", "This time interval is no longer available. Refresh and choose another."],
  ])("shows %s errors inside the confirmation dialog", async (code, message) => {
    setupFetch({
      bookingResponses: [{
        body: { detail: { code, message } },
        status: 409,
      }],
    });
    renderBooking();

    await openBookingConfirmation();
    fireEvent.click(screen.getByRole("button", { name: "Confirm Booking" }));

    const dialog = await screen.findByRole("dialog");
    expect(within(dialog).getByRole("alert")).toHaveTextContent(message);
  });

  it("maps plain player-capacity errors to the player-count input", async () => {
    setupFetch({
      bookingResponses: [{
        body: { detail: "Player count exceeds the selected court's capacity." },
        status: 422,
      }],
    });
    renderBooking();

    await openBookingConfirmation();
    fireEvent.click(screen.getByRole("button", { name: "Confirm Booking" }));

    await screen.findByRole("heading", { name: "Booking Details" });
    const players = screen.getByRole("spinbutton");
    expect(players).toHaveAttribute("aria-invalid", "true");
    expect(players).toHaveAttribute("aria-describedby", "booking-player-count-error");
    expect(within(screen.getByRole("dialog")).getByText(
      "Player count exceeds the selected court's capacity.",
    )).toBeInTheDocument();
  });

  it("maps equipment quantity validation beside the equipment control", async () => {
    setupFetch({
      withEquipment: true,
      bookingResponses: [{
        body: {
          detail: [{
            loc: ["body", "equipment", 0, "quantity"],
            msg: "Input should be a valid integer.",
            type: "int_type",
          }],
        },
        status: 422,
      }],
    });
    renderBooking();

    await openBookingDetails();
    fireEvent.change(screen.getByLabelText("Basketball quantity"), { target: { value: "1.5" } });
    fireEvent.click(screen.getByRole("button", { name: "Next" }));
    fireEvent.click(await screen.findByRole("button", { name: "Confirm Booking" }));

    await screen.findByRole("heading", { name: "Booking Details" });
    const equipmentInput = screen.getByLabelText("Basketball quantity");
    expect(equipmentInput).toHaveAttribute("aria-invalid", "true");
    expect(equipmentInput).toHaveAttribute("aria-describedby", "booking-equipment-error");
    expect(within(screen.getByRole("dialog")).getByText("Input should be a valid integer.")).toBeInTheDocument();
  });

  it("reports booking-window rejections in the open dialog", async () => {
    setupFetch({
      bookingResponses: [{
        body: { detail: "Bookings are limited to the current day and next six days." },
        status: 422,
      }],
    });
    renderBooking();

    await openBookingConfirmation();
    fireEvent.click(screen.getByRole("button", { name: "Confirm Booking" }));

    expect(within(await screen.findByRole("dialog")).getByRole("alert")).toHaveTextContent(
      "Bookings are limited to the current day and next six days.",
    );
  });

  it("offers a court-only retry when equipment becomes unavailable at commit time", async () => {
    const { fetch } = setupFetch({
      withEquipment: true,
      bookingResponses: [
        {
          body: {
            detail: {
              code: "equipment_unavailable",
              message: "Requested equipment is no longer available.",
            },
          },
          status: 409,
        },
        {
          body: {
            booking_id: "44444444-4444-4444-8444-444444444444",
            reference: "SB-ABCDE12345",
            status: "confirmed",
          },
          status: 201,
        },
      ],
    });
    renderBooking();

    await openBookingDetails();
    fireEvent.change(screen.getByLabelText("Basketball quantity"), { target: { value: "1" } });
    fireEvent.click(screen.getByRole("button", { name: "Next" }));
    fireEvent.click(await screen.findByRole("button", { name: "Confirm Booking" }));

    const dialog = await screen.findByRole("dialog");
    expect(within(dialog).getByText(/unavailable for this interval/i)).toBeInTheDocument();
    fireEvent.click(within(dialog).getByRole("button", { name: "Proceed Without Equipment" }));
    fireEvent.click(within(dialog).getByRole("button", { name: "Confirm Booking" }));

    expect(await screen.findByText("SB-ABCDE12345")).toBeInTheDocument();
    const requests = fetch.mock.calls.filter(([request, options]) => (
      new URL(String(request)).pathname === "/api/bookings" && options.method === "POST"
    ));
    expect(JSON.parse(requests[1][1].body).equipment).toEqual([]);
  });

  it("communicates CSRF failures without hiding them behind the confirmation modal", async () => {
    setupFetch({
      bookingResponses: [{
        body: { detail: "The request could not be verified." },
        status: 403,
      }],
    });
    renderBooking();

    await openBookingConfirmation();
    fireEvent.click(screen.getByRole("button", { name: "Confirm Booking" }));

    expect(within(await screen.findByRole("dialog")).getByRole("alert")).toHaveTextContent(
      "The request could not be verified. Refresh the page and try again; if the problem continues, sign in again.",
    );
  });

  it("shows a calendar refresh failure alongside a booking conflict in the modal", async () => {
    setupFetch({
      calendarFailsAfterBooking: true,
      bookingResponses: [{
        body: {
          detail: {
            code: "booking_conflict",
            message: "The court interval was just booked.",
          },
        },
        status: 409,
      }],
    });
    renderBooking();

    await openBookingConfirmation();
    fireEvent.click(screen.getByRole("button", { name: "Confirm Booking" }));

    const dialog = await screen.findByRole("dialog");
    expect(within(dialog).getByText(/court interval was just booked/i)).toBeInTheDocument();
    expect(within(dialog).getByText(/court availability could not be loaded or refreshed/i)).toBeInTheDocument();
  });

  it("handles non-JSON backend failures without exposing response contents", async () => {
    setupFetch({
      bookingResponses: [{
        response: rawResponse("private database connection string", 503),
      }],
    });
    renderBooking();

    await openBookingConfirmation();
    fireEvent.click(screen.getByRole("button", { name: "Confirm Booking" }));

    const dialog = await screen.findByRole("dialog");
    expect(within(dialog).getByText(
      "The booking service is temporarily unavailable. The result may be unknown; retry this same confirmation to check safely.",
    )).toBeInTheDocument();
    expect(within(dialog).queryByText(/private database connection string/i)).not.toBeInTheDocument();
    expect(within(dialog).getByRole("button", { name: "Retry Confirmation" })).toBeInTheDocument();
  });

  it("reports an authentication service failure during session restoration", async () => {
    setupFetch({
      authMeResponse: response({ detail: "Internal server diagnostics." }, 503),
    });
    renderBooking();

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Your session could not be verified. Please retry before booking.",
    );
  });

  it("uses a different idempotency key when the corrected booking payload changes", async () => {
    const { fetch } = setupFetch({
      bookingResponses: [
        {
          body: {
            detail: [{
              loc: ["body", "player_count"],
              msg: "Player count is outside the configured limit.",
              type: "value_error",
            }],
          },
          status: 422,
        },
        {
          body: {
            booking_id: "44444444-4444-4444-8444-444444444444",
            reference: "SB-ABCDE12345",
            status: "confirmed",
          },
          status: 201,
        },
      ],
    });
    renderBooking();

    await screen.findAllByRole("tab");
    fireEvent.click(screen.getAllByRole("tab")[2]);
    fireEvent.click(await screen.findByRole("button", { name: /free 12:00 to 13:00/i }));
    fireEvent.click(screen.getByRole("button", { name: "Next" }));
    fireEvent.click(await screen.findByRole("button", { name: "Confirm Booking" }));
    await screen.findByText("Player count is outside the configured limit.");

    fireEvent.change(screen.getByRole("spinbutton"), { target: { value: "2" } });
    fireEvent.click(screen.getByRole("button", { name: "Next" }));
    fireEvent.click(await screen.findByRole("button", { name: "Confirm Booking" }));
    expect(await screen.findByText("SB-ABCDE12345")).toBeInTheDocument();

    const requests = fetch.mock.calls.filter(([request, options]) => (
      new URL(String(request)).pathname === "/api/bookings" && options.method === "POST"
    ));
    expect(requests[0][1].headers["Idempotency-Key"]).not.toBe(
      requests[1][1].headers["Idempotency-Key"],
    );
    expect(JSON.parse(requests[0][1].body).player_count).not.toBe(
      JSON.parse(requests[1][1].body).player_count,
    );
  });

  it("clears an expired session and resumes the same uncertain request after login", async () => {
    const { fetch } = setupFetch({
      bookingResponses: [
        {
          body: { detail: { code: "session_expired", message: "Your session expired." } },
          status: 401,
        },
        {
          body: {
            booking_id: "44444444-4444-4444-8444-444444444444",
            reference: "SB-ABCDE12345",
            status: "confirmed",
          },
          status: 201,
        },
      ],
    });
    renderBooking();

    await screen.findAllByRole("tab");
    fireEvent.click(screen.getAllByRole("tab")[2]);
    fireEvent.click(await screen.findByRole("button", { name: /free 12:00 to 13:00/i }));
    fireEvent.click(screen.getByRole("button", { name: "Next" }));
    fireEvent.click(await screen.findByRole("button", { name: "Confirm Booking" }));

    expect(await screen.findByRole("heading", { name: "Log in" })).toBeInTheDocument();
    expect(screen.getByRole("status")).toHaveTextContent(
      "Your session expired. Sign in again to continue your booking.",
    );
    const originalRequest = fetch.mock.calls.find(([request, options]) => (
      new URL(String(request)).pathname === "/api/bookings" && options.method === "POST"
    ));
    const originalKey = originalRequest[1].headers["Idempotency-Key"];

    fireEvent.change(screen.getByLabelText("Email"), { target: { value: "student@gmail.com" } });
    fireEvent.change(screen.getByLabelText("Password"), { target: { value: "password" } });
    fireEvent.click(screen.getByRole("button", { name: "Log in" }));

    expect(await screen.findByRole("button", { name: "Retry Confirmation" })).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Retry Confirmation" }));
    expect(await screen.findByText("SB-ABCDE12345")).toBeInTheDocument();
    const bookingRequests = fetch.mock.calls.filter(([request, options]) => (
      new URL(String(request)).pathname === "/api/bookings" && options.method === "POST"
    ));
    expect(bookingRequests[1][1].headers["Idempotency-Key"]).toBe(originalKey);
  });

  it("marks elapsed intervals past and clips a currently-open free interval to a future minute", async () => {
    const now = new Date();
    setupFetch({
      timezone: "Asia/Kolkata",
      intervalDay: 0,
      intervalStart: new Date(now.getTime() - 2 * 60 * 60 * 1000).toISOString(),
      intervalEnd: new Date(now.getTime() - 60 * 60 * 1000).toISOString(),
    });
    renderBooking();

    await screen.findAllByRole("tab");
    fireEvent.click(screen.getAllByRole("tab")[0]);
    expect(await screen.findByText("PAST")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /^Free /i })).not.toBeInTheDocument();
    cleanup();

    const current = new Date();
    setupFetch({
      timezone: "Asia/Kolkata",
      intervalDay: 0,
      intervalStart: new Date(current.getTime() - 30 * 60 * 1000).toISOString(),
      intervalEnd: new Date(current.getTime() + 60 * 60 * 1000).toISOString(),
    });
    renderBooking();

    await screen.findAllByRole("tab");
    fireEvent.click(screen.getAllByRole("tab")[0]);
    const free = await screen.findByRole("button", { name: /^Free /i });
    const displayedStart = free.getAttribute("aria-label").match(/Free (\d{2}:\d{2}) to/)[1];
    const currentTime = new Intl.DateTimeFormat("en-GB", {
      timeZone: "Asia/Kolkata",
      hour: "2-digit",
      minute: "2-digit",
      hourCycle: "h23",
    }).format(new Date());
    expect(displayedStart >= currentTime).toBe(true);
    fireEvent.click(free);
    expect(screen.getAllByText(new RegExp(`${displayedStart}–`)).length).toBeGreaterThan(0);
  });
});
