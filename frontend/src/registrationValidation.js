export const BRANCH_CODES = [
  "BCS",
  "BCI",
  "BEC",
  "BEE",
  "BME",
  "BCV",
  "BAR",
  "BCA",
  "BBA",
  "BARC",
  "BBT",
];

const USN_PATTERN = new RegExp(
  `^01fe(?<year>[0-9]{2})(?<branch>${[...BRANCH_CODES].sort((a, b) => b.length - a.length).join("|").toLowerCase()})(?<number>[0-9]{3})$`,
  "i",
);

export function normalizeUsn(usn) {
  return usn.trim().toLowerCase();
}

export function getUsnDetails(usn, currentYear = new Date().getFullYear()) {
  const normalized = normalizeUsn(usn);
  const match = USN_PATTERN.exec(normalized);
  if (!match) return null;

  const permittedYearCodes = new Set(
    Array.from({ length: 4 }, (_, offset) =>
      String((currentYear - offset) % 100).padStart(2, "0"),
    ),
  );
  const branch = match.groups.branch.toUpperCase();
  const studentNumber = Number(match.groups.number);

  if (!permittedYearCodes.has(match.groups.year) || studentNumber < 1) return null;
  return { normalized, branch };
}

function isValidName(name) {
  const characters = Array.from(name);
  return (
    characters.length >= 2 &&
    characters.length <= 100 &&
    name === name.trim() &&
    !name.includes("  ") &&
    characters.some((character) => /\p{L}/u.test(character)) &&
    characters.every((character) => /\p{L}/u.test(character) || " -'.".includes(character))
  );
}

export function validateRegistration(values, currentYear = new Date().getFullYear()) {
  const errors = {};
  const name = values.full_name ?? "";
  const usn = values.usn ?? "";
  const branch = values.branch ?? "";
  const mobile = values.mobile_number ?? "";
  const password = values.password ?? "";
  const confirmation = values.confirm_password ?? "";
  const details = getUsnDetails(usn, currentYear);

  if (!isValidName(name)) {
    errors.full_name =
      "Enter a 2–100 character name using letters, spaces, hyphens, apostrophes or periods. Avoid extra spaces.";
  }
  if (!details) {
    errors.usn =
      `Enter a valid USN with an admission year from ${currentYear - 3} through ${currentYear}, ` +
      "an approved branch code and a student number from 001 to 999.";
  }
  if (!branch) {
    errors.branch = "Select your branch.";
  } else if (!BRANCH_CODES.includes(branch)) {
    errors.branch = "Select one of the listed branches.";
  } else if (details && details.branch !== branch) {
    errors.branch = "The selected branch must match the branch code in your USN.";
  }
  if (!/^[6-9]\d{9}$/.test(mobile)) {
    errors.mobile_number =
      "Enter a 10-digit Indian mobile number beginning with 6, 7, 8 or 9.";
  }
  if (!password || password.trim().length === 0) {
    errors.password = "Password cannot be empty or contain only whitespace.";
  } else if (Array.from(password).length < 8) {
    errors.password = "Password must contain at least 8 characters.";
  }
  if (confirmation !== password) {
    errors.confirm_password = "Passwords do not match.";
  }

  return {
    errors,
    normalizedUsn: details?.normalized ?? normalizeUsn(usn),
    email: details ? `${details.normalized}@kletech.ac.in` : "",
  };
}
