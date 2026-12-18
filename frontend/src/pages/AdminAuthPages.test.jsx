import { afterEach, describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { AdminAuthProvider } from "../adminAuth.jsx";
import { AdminRegisterPage } from "./AdminAuthPages.jsx";

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

function jsonResponse(status, body) {
  return {
    ok: status >= 200 && status < 300,
    status,
    text: async () => JSON.stringify(body),
  };
}

describe("admin registration OTP", () => {
  it("checks the secret at registration start and sends only challenge ID and OTP at verification", async () => {
    const fetch = vi.fn((url) => {
      const path = String(url);
      if (path.endsWith("/api/admin/me")) {
        return Promise.resolve(jsonResponse(401, { detail: "Not logged in" }));
      }
      if (path.endsWith("/api/admin/register")) {
        return Promise.resolve(jsonResponse(202, {
          status: "verification_required",
          challenge_id: "0123456789abcdef01234567",
          expires_in_seconds: 300,
          resend_after_seconds: 60,
        }));
      }
      if (path.endsWith("/api/admin/register/verify")) {
        return Promise.resolve(jsonResponse(200, {
          user: {
            id: "admin-1",
            full_name: "Admin User",
            email: "admin@example.com",
            mobile_number: "9876543210",
            account_type: "admin",
          },
          csrf_token: "csrf-test",
        }));
      }
      throw new Error(`Unexpected request: ${path}`);
    });
    vi.stubGlobal("fetch", fetch);

    render(
      <MemoryRouter>
        <AdminAuthProvider><AdminRegisterPage /></AdminAuthProvider>
      </MemoryRouter>,
    );
    fireEvent.change(screen.getByLabelText("Full Name"), { target: { value: "Admin User" } });
    fireEvent.change(screen.getByLabelText("Email"), { target: { value: "Admin@Example.com" } });
    fireEvent.change(screen.getByLabelText("Mobile Number"), { target: { value: "9876543210" } });
    fireEvent.change(screen.getByLabelText("Password"), { target: { value: "SecureAdmin123" } });
    fireEvent.change(screen.getByLabelText("Confirm Password"), { target: { value: "SecureAdmin123" } });
    fireEvent.change(screen.getByLabelText("Admin Registration Secret"), { target: { value: "secret-value" } });
    fireEvent.click(screen.getByRole("button", { name: "Continue with email verification" }));

    await waitFor(() => expect(screen.getByLabelText("Email verification code")).toBeInTheDocument());
    const startRequest = fetch.mock.calls.find(([url]) => String(url).endsWith("/api/admin/register"));
    expect(JSON.parse(startRequest[1].body)).toMatchObject({
      email: "admin@example.com",
      registration_secret: "secret-value",
    });
    expect(screen.getByText(/expires in 5 minutes/i)).toBeInTheDocument();

    fireEvent.change(screen.getByLabelText("Email verification code"), { target: { value: "123456" } });
    fireEvent.click(screen.getByRole("button", { name: "Verify email and create admin account" }));
    await waitFor(() => expect(
      fetch.mock.calls.some(([url]) => String(url).endsWith("/api/admin/register/verify")),
    ).toBe(true));
    const verifyRequest = fetch.mock.calls.find(([url]) => String(url).endsWith("/api/admin/register/verify"));
    expect(JSON.parse(verifyRequest[1].body)).toEqual({
      challenge_id: "0123456789abcdef01234567",
      otp: "123456",
    });
  });
});
