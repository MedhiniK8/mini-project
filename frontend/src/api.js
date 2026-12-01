const API_BASE_URL = import.meta.env.VITE_API_BASE_URL || "http://localhost:8000";

export async function getHealth() {
  const response = await fetch(new URL("/api/health", API_BASE_URL));
  if (!response.ok) {
    throw new Error(`Backend health request failed with HTTP ${response.status}`);
  }
  return response.json();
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
