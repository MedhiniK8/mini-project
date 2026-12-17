const API_BASE_URL = import.meta.env.VITE_API_BASE_URL || "http://localhost:8000";

function errorMessage(detail, status) {
  if (status >= 500) return "The service is temporarily unavailable.";
  if (typeof detail === "string") return detail;
  if (typeof detail?.message === "string") return detail.message;
  if (Array.isArray(detail)) {
    const messages = detail.map((issue) => issue?.msg).filter(Boolean);
    if (messages.length) return messages.join(" ");
  }
  if (status === 401) return "Your session has expired. Please log in again.";
  if (status === 403) return "The request could not be verified. Refresh the page and try again.";
  return "The request could not be completed.";
}

export async function getHealth() {
  const response = await fetch(new URL("/api/health", API_BASE_URL));
  if (!response.ok) {
    throw new Error(`Backend health request failed with HTTP ${response.status}`);
  }
  return response.json();
}

export async function apiRequest(path, { method = "GET", body, csrfToken, headers: extraHeaders = {} } = {}) {
  const headers = { ...extraHeaders };
  const options = { method, headers, credentials: "include" };
  if (body !== undefined) {
    headers["Content-Type"] = "application/json";
    options.body = JSON.stringify(body);
  }
  if (csrfToken) headers["X-CSRF-Token"] = csrfToken;

  const response = await fetch(new URL(path, API_BASE_URL), options);
  let result = null;
  let invalidJson = false;
  if (response.status !== 204) {
    if (typeof response.text === "function") {
      const responseText = await response.text();
      invalidJson = !responseText;
      if (responseText) {
        try {
          result = JSON.parse(responseText);
        } catch {
          invalidJson = true;
        }
      }
    } else if (typeof response.json === "function") {
      try {
        result = await response.json();
      } catch {
        invalidJson = true;
      }
    } else {
      invalidJson = true;
    }
  }
  if (!response.ok) {
    const detail = result?.detail;
    const error = new Error(errorMessage(detail, response.status));
    error.status = response.status;
    error.detail = detail;
    throw error;
  }
  if (invalidJson) {
    const error = new Error("The server returned an unreadable response.");
    error.status = response.status;
    error.outcomeUnknown = true;
    throw error;
  }
  return result;
}

export async function registerStudent(payload) {
  const response = await fetch(new URL("/api/auth/register", API_BASE_URL), {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  const body = await response.json();
  if (!response.ok) {
    const error = new Error(
      typeof body.detail === "string" ? body.detail : "Registration could not be completed.",
    );
    error.status = response.status;
    error.detail = body.detail;
    throw error;
  }
  return body;
}

export { API_BASE_URL };
