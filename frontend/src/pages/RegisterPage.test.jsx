import { afterEach, describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import RegisterPage from "./RegisterPage.jsx";

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

function renderRegisterPage() {
  return render(<MemoryRouter><RegisterPage /></MemoryRouter>);
}

describe("registration form", () => {
  it("generates a read-only email from the USN", () => {
    renderRegisterPage();
    fireEvent.change(screen.getByLabelText("USN"), { target: { value: "01FE24BARC123" } });

    expect(screen.getByLabelText("Generated email address")).toHaveValue("01fe24barc123@kletech.ac.in");
    expect(screen.getByLabelText("Generated email address")).toHaveAttribute("readonly");
    expect(screen.getByLabelText("Branch").querySelectorAll("option")).toHaveLength(12);
    fireEvent.change(screen.getByLabelText("USN"), { target: { value: "01FE24BCI005" } });
    expect(screen.getByLabelText("Generated email address")).toHaveValue("01fe24bci005@kletech.ac.in");
  });

  it("does not submit invalid values and shows specific password feedback", () => {
    const fetch = vi.fn();
    vi.stubGlobal("fetch", fetch);
    renderRegisterPage();

    fireEvent.change(screen.getByLabelText("Password"), { target: { value: "1234567" } });
    fireEvent.click(screen.getByRole("button", { name: "Continue with email verification" }));

    expect(screen.getByText("Password must contain at least 8 characters.")).toBeInTheDocument();
    expect(fetch).not.toHaveBeenCalled();
  });

  it("submits normalized registration data only after client validation", async () => {
    const fetch = vi.fn().mockResolvedValueOnce({
      ok: true,
      status: 202,
      json: async () => ({
        status: "verification_required",
        challenge_id: "0123456789abcdef01234567",
        expires_in_seconds: 300,
        resend_after_seconds: 60,
      }),
    }).mockResolvedValueOnce({
      ok: true,
      status: 200,
      json: async () => ({ status: "registered", email: "01fe24bcs212@kletech.ac.in" }),
    });
    vi.stubGlobal("fetch", fetch);
    renderRegisterPage();

    fireEvent.change(screen.getByLabelText("Full Name"), { target: { value: "Mira O'Neil" } });
    fireEvent.change(screen.getByLabelText("USN"), { target: { value: "01FE24BCS212" } });
    fireEvent.change(screen.getByLabelText("Branch"), { target: { value: "BCS" } });
    fireEvent.change(screen.getByLabelText("Mobile Number"), { target: { value: "9876543210" } });
    fireEvent.change(screen.getByLabelText("Password"), { target: { value: "long pass" } });
    fireEvent.change(screen.getByLabelText("Confirm Password"), { target: { value: "long pass" } });
    fireEvent.click(screen.getByRole("button", { name: "Continue with email verification" }));

    await waitFor(() => expect(fetch).toHaveBeenCalledOnce());
    const request = JSON.parse(fetch.mock.calls[0][1].body);
    expect(String(fetch.mock.calls[0][0])).toContain("/api/auth/register");
    expect(request).toMatchObject({
      full_name: "Mira O'Neil",
      usn: "01fe24bcs212",
      email: "01fe24bcs212@kletech.ac.in",
      branch: "BCS",
      mobile_number: "9876543210",
      password: "long pass",
      confirm_password: "long pass",
    });

    fireEvent.change(screen.getByLabelText("Email verification code"), {
      target: { value: "123456" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Verify email and register" }));
    await waitFor(() => expect(fetch).toHaveBeenCalledTimes(2));
    expect(String(fetch.mock.calls[1][0])).toContain("/api/auth/register/verify");
    expect(JSON.parse(fetch.mock.calls[1][1].body)).toEqual({
      challenge_id: "0123456789abcdef01234567",
      otp: "123456",
    });
  });

  it("filters OTP input to six digits and exposes the resend countdown", async () => {
    const fetch = vi.fn().mockResolvedValue({
      ok: true,
      status: 202,
      json: async () => ({ challenge_id: "0123456789abcdef01234567", resend_after_seconds: 60 }),
    });
    vi.stubGlobal("fetch", fetch);
    renderRegisterPage();
    fireEvent.change(screen.getByLabelText("Full Name"), { target: { value: "Mira O'Neil" } });
    fireEvent.change(screen.getByLabelText("USN"), { target: { value: "01FE24BCS212" } });
    fireEvent.change(screen.getByLabelText("Branch"), { target: { value: "BCS" } });
    fireEvent.change(screen.getByLabelText("Mobile Number"), { target: { value: "9876543210" } });
    fireEvent.change(screen.getByLabelText("Password"), { target: { value: "long pass" } });
    fireEvent.change(screen.getByLabelText("Confirm Password"), { target: { value: "long pass" } });
    fireEvent.click(screen.getByRole("button", { name: "Continue with email verification" }));
    await waitFor(() => expect(screen.getByLabelText("Email verification code")).toBeInTheDocument());
    const input = screen.getByLabelText("Email verification code");
    fireEvent.change(input, { target: { value: "12a345678" } });
    expect(input).toHaveValue("123456");
    expect(screen.getByRole("button", { name: /resend code in/i })).toBeDisabled();
  });
});
