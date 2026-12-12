import { afterEach, describe, expect, it, vi } from "vitest";
import { api, loadMobileData } from "./forecast-api";

describe("API transport retries", () => {
  afterEach(() => {
    vi.unstubAllGlobals();
    localStorage.clear();
  });

  it("retries a read once after a transient network failure", async () => {
    const fetchMock = vi
      .fn()
      .mockRejectedValueOnce(new TypeError("Failed to fetch"))
      .mockResolvedValueOnce({
        ok: true,
        status: 200,
        json: async () => [{ id: 1 }],
      });
    vi.stubGlobal("fetch", fetchMock);

    await expect(api<{ id: number }[]>("/banks")).resolves.toEqual([{ id: 1 }]);
    expect(fetchMock).toHaveBeenCalledTimes(2);
  });

  it("does not retry a write after a network failure", async () => {
    const fetchMock = vi.fn().mockRejectedValue(new TypeError("Failed to fetch"));
    vi.stubGlobal("fetch", fetchMock);

    await expect(api("/events", { method: "POST", body: "{}" })).rejects.toThrow("Failed to fetch");
    expect(fetchMock).toHaveBeenCalledTimes(1);
  });

  it("reuses the dashboard forecast for the first hour instead of generating another forecast", async () => {
    localStorage.setItem("tf_mobile_token", "test-token");
    const dashboardForecast = [{
      timestamp: "2026-10-31T12:00:00+01:00",
      predicted_volume: 120,
      baseline_volume: 110,
    }, {
      timestamp: "2026-10-31T13:00:00+01:00",
      predicted_volume: 122,
      baseline_volume: 111,
    }];
    const responses: Record<string, unknown> = {
      "/api/auth/me": { id: 1, email: "user@example.org", full_name: "Test User", role: "bank_admin", bank_id: 1, active: true },
      "/api/dashboard?bank_id=1": { forecast: dashboardForecast, forecast_model: "deploy_final CatBoost", forecast_artifact_cutoff: "2026-10-31T00:00:00+01:00", forecast_input_cutoff: "2026-10-31T12:00:00+01:00" },
      "/api/forecasts/history?limit=48&bank_id=1": [],
      "/api/alerts?bank_id=1": [],
      "/api/calendar/events?bank_id=1": [],
      "/api/events/pending": [],
      "/api/event-categories": [],
      "/api/notifications": [],
    };
    const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
      const body = responses[String(input)];
      if (body === undefined) throw new Error(`Unexpected request: ${String(input)}`);
      return new Response(JSON.stringify(body), { status: 200, headers: { "Content-Type": "application/json" } });
    });
    vi.stubGlobal("fetch", fetchMock);

    const data = await loadMobileData(1);

    expect(data.forecasts["24h"]).toEqual(dashboardForecast);
    expect(data.forecasts["1h"]).toEqual(dashboardForecast.slice(0, 1));
    expect(data.forecastModel).toBe("deploy_final CatBoost");
    const requests = fetchMock.mock.calls.map(([url]) => String(url));
    expect(requests).not.toContain("/api/forecasts?horizon_hours=1&bank_id=1");
    expect(requests).not.toContain("/api/forecasts?horizon_hours=24&bank_id=1");
  });
});
