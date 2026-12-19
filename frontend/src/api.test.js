import { afterEach, describe, expect, it, vi } from "vitest";
import { apiRequest } from "./api.js";

describe("apiRequest session transport", () => {
  afterEach(() => vi.restoreAllMocks());

  it("includes the HttpOnly session cookie on authenticated API requests", async () => {
    const fetchMock = vi.spyOn(globalThis, "fetch").mockResolvedValue({
      ok: true,
      status: 200,
      text: async () => JSON.stringify({ ok: true }),
    });

    await apiRequest("/api/bookings/mine");

    expect(fetchMock).toHaveBeenCalledWith(
      expect.any(URL),
      expect.objectContaining({ credentials: "include" }),
    );
  });
});
