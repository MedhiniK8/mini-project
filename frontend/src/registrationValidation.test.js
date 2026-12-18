import { describe, expect, it } from "vitest";
import {
  BRANCH_CODES,
  getUsnDetails,
  validateRegistration,
} from "./registrationValidation.js";

const validValues = {
  full_name: "Mira O'Neil",
  usn: "01FE24BCS212",
  branch: "BCS",
  mobile_number: "9876543210",
  password: "pass word",
  confirm_password: "pass word",
};

describe("registration validation", () => {
  it.each(BRANCH_CODES)("accepts the approved branch code %s, including long codes", (branch) => {
    expect(getUsnDetails(`01fe24${branch.toLowerCase()}001`, 2026)).toEqual({
      normalized: `01fe24${branch.toLowerCase()}001`,
      branch,
    });
  });

  it.each(["23", "24", "25", "26"])("accepts admission year %s for 2026", (year) => {
    expect(getUsnDetails(`01fe${year}bcs001`, 2026)).not.toBeNull();
  });

  it("accepts the minimum and maximum three-digit student numbers", () => {
    expect(getUsnDetails("01fe26bcs001", 2026)).not.toBeNull();
    expect(getUsnDetails("01fe26barc999", 2026)).not.toBeNull();
  });

  it("calculates allowed admission years from the current year", () => {
    expect(getUsnDetails("01fe23barc123", 2027)).toBeNull();
    expect(getUsnDetails("01fe24barc123", 2027)).not.toBeNull();
    expect(getUsnDetails("01fe27barc123", 2027)).not.toBeNull();
  });

  it.each([
    "01fe22bcs212",
    "01fe27bcs212",
    "00fe24bcs212",
    "01fe24xyz212",
    "01fe24bcs000",
    "01fe24bcs21",
    "01fe24bcs1000",
    "01fe24bcs12x",
  ])("rejects malformed or out-of-range USN %s", (usn) => {
    expect(getUsnDetails(usn, 2026)).toBeNull();
  });

  it("normalizes USN and derives its email", () => {
    const result = validateRegistration({ ...validValues, usn: "01FE24BCS212" }, 2026);

    expect(result.normalizedUsn).toBe("01fe24bcs212");
    expect(result.email).toBe("01fe24bcs212@kletech.ac.in");
    expect(result.errors).toEqual({});
  });

  it("trims USN whitespace before generating the institutional email", () => {
    const result = validateRegistration({ ...validValues, usn: " 01FE24BCS212 " }, 2026);

    expect(result.normalizedUsn).toBe("01fe24bcs212");
    expect(result.email).toBe("01fe24bcs212@kletech.ac.in");
    expect(result.errors).toEqual({});
  });

  it("rejects names with whitespace, digits, or unsupported punctuation", () => {
    for (const full_name of ["", " Asha", "Asha ", "Asha  Devi", "Asha2", "Asha@", ".-"]) {
      expect(validateRegistration({ ...validValues, full_name }, 2026).errors.full_name).toBeTruthy();
    }
  });

  it("accepts name length boundaries and rejects out-of-range lengths", () => {
    expect(validateRegistration({ ...validValues, full_name: "Al" }, 2026).errors.full_name).toBeUndefined();
    expect(validateRegistration({ ...validValues, full_name: `A${"b".repeat(99)}` }, 2026).errors.full_name)
      .toBeUndefined();
    expect(validateRegistration({ ...validValues, full_name: "A" }, 2026).errors.full_name).toBeTruthy();
    expect(validateRegistration({ ...validValues, full_name: `A${"b".repeat(100)}` }, 2026).errors.full_name)
      .toBeTruthy();
  });

  it("enforces USN-branch consistency and Indian mobile numbers", () => {
    const wrongBranch = validateRegistration({ ...validValues, branch: "BEE" }, 2026);
    const wrongPhone = validateRegistration({ ...validValues, mobile_number: "1234567890" }, 2026);

    expect(wrongBranch.errors.branch).toMatch(/match/);
    expect(wrongPhone.errors.mobile_number).toMatch(/10-digit/);
  });

  it("requires a branch selection", () => {
    expect(validateRegistration({ ...validValues, branch: "" }, 2026).errors.branch)
      .toBe("Select your branch.");
  });

  it.each(["6", "7", "8", "9"])("accepts a mobile number beginning with %s", (firstDigit) => {
    expect(validateRegistration({ ...validValues, mobile_number: `${firstDigit}123456789` }, 2026)
      .errors.mobile_number).toBeUndefined();
  });

  it.each(["987654321", "98765432101", "98ab543210", "98-6543210", " 9876543210"])(
    "rejects invalid mobile number %s",
    (mobile_number) => {
      expect(validateRegistration({ ...validValues, mobile_number }, 2026).errors.mobile_number).toBeTruthy();
    },
  );

  it("enforces the confirmed password length and matching policy", () => {
    expect(validateRegistration({ ...validValues, password: "1234567" }, 2026).errors.password).toMatch(/8/);
    expect(validateRegistration({ ...validValues, password: "12345678", confirm_password: "12345678" }, 2026)
      .errors.password).toBeUndefined();
    expect(validateRegistration({ ...validValues, password: "this password is longer than eight" }, 2026)
      .errors.password).toBeUndefined();
    expect(validateRegistration({ ...validValues, password: "        " }, 2026).errors.password).toMatch(/whitespace/);
    expect(validateRegistration({ ...validValues, confirm_password: "different" }, 2026)
      .errors.confirm_password).toMatch(/match/);
  });
});
