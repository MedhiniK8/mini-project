const API_BASE_URL = import.meta.env.VITE_API_BASE_URL || "http://localhost:8000";

export async function getHealth() {
  const response = await fetch(new URL("/api/health", API_BASE_URL));
  if (!response.ok) {
    throw new Error(`Backend health request failed with HTTP ${response.status}`);
  }
  return response.json();
}

export { API_BASE_URL };
