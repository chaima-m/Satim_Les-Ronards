import type { Alert, Ev, User } from "@/lib/satim-data";
import { Capacitor } from "@capacitor/core";

const configuredApi = import.meta.env.VITE_API_BASE_URL || "http://localhost:8088/api";
// Older preview processes may inject the former API port. The integrated backend
// is exposed on 8088 because 8000 and 8001 are occupied in the local environment.
const nativeApi = configuredApi.replace(
  /^http:\/\/localhost:8001(?=\/|$)/,
  "http://localhost:8088",
);
const localApi = /^https?:\/\/(?:localhost|127\.0\.0\.1)(?=:\d+|\/|$)/.test(nativeApi);
const emulatorApi =
  Capacitor.isNativePlatform() && Capacitor.getPlatform() === "android"
    ? nativeApi.replace(
        /^(https?:\/\/)(localhost|127\.0\.0\.1)(?=:\d+|\/|$)/,
        (_match, scheme) => `${scheme}10.0.2.2`,
      )
    : nativeApi;
const resolvedApi =
  typeof window !== "undefined" &&
  !Capacitor.isNativePlatform() &&
  window.location.hostname !== "localhost" &&
  window.location.hostname !== "127.0.0.1"
    ? emulatorApi.replace("localhost", window.location.hostname)
    : emulatorApi;
const API =
  import.meta.env.DEV && !Capacitor.isNativePlatform() && localApi
    ? "/api"
    : resolvedApi.replace(/\/$/, "");
const TOKEN_KEY = "tf_mobile_token";
type BackendUser = { id: number; email: string; full_name: string; role: "central_admin" | "bank_admin" | "bank_user"; bank_id: number | null; active: boolean };
type ForecastPoint = { timestamp: string; predicted_volume: number; baseline_volume: number; lower_bound?: number; upper_bound?: number; alert_probability?: number; threshold_volume?: number; alert?: boolean; model?: string };
export type MobileBank = { id: number; name: string; code: string; details: Record<string, unknown> };
export type MobileCategory = { name: string; label: string; active: boolean };
export type MobileNotification = { id: number; event_id: number | null; category: string; title: string; event_title: string; message: string; event_status: string | null; resource_type: string | null; resource_id: string | null; created_at: string; read_at: string | null };
export type MobileData = { dashboard: Record<string, unknown>; forecasts: Record<string, ForecastPoint[]>; forecastModel: string; forecastArtifactCutoff: string | null; forecastInputCutoff: string | null; history: { timestamp: string; volume: number }[]; alerts: Alert[]; events: Ev[]; banks: MobileBank[]; categories: MobileCategory[]; notifications: MobileNotification[]; selectedBankId: number | null };

function userShape(u: BackendUser): User { return { id: u.id, bankId: u.bank_id, name: u.full_name, email: u.email, org: u.bank_id === null ? "All banks" : `Bank ${u.bank_id}`, role: u.role === "central_admin" ? "central" : u.role === "bank_admin" ? "bankAdmin" : "bankUser" }; }
async function fetchWithNetworkRetry(url: string, init: RequestInit): Promise<Response> {
  const method = (init.method || "GET").toUpperCase();
  for (let attempt = 0; ; attempt += 1) {
    try {
      return await fetch(url, init);
    } catch (error) {
      if (attempt > 0 || !["GET", "HEAD"].includes(method) || init.signal?.aborted || !(error instanceof TypeError)) throw error;
      await new Promise((resolve) => setTimeout(resolve, 250));
    }
  }
}
export async function api<T>(path: string, init: RequestInit = {}): Promise<T> {
  const token = localStorage.getItem(TOKEN_KEY);
  const response = await fetchWithNetworkRetry(`${API}${path}`, { ...init, headers: { "Content-Type": "application/json", ...(token ? { Authorization: `Bearer ${token}` } : {}), ...init.headers } });
  if (!response.ok) { if (response.status === 401) localStorage.removeItem(TOKEN_KEY); let detail = `Request failed (${response.status})`; try { detail = (await response.json()).detail || detail; } catch {} throw new Error(detail); }
  return response.status === 204 ? undefined as T : response.json() as Promise<T>;
}
export async function login(email: string, password: string): Promise<User> {
  const result = await api<{ access_token: string; user: BackendUser }>("/auth/login", { method: "POST", body: JSON.stringify({ email, password }) });
  localStorage.setItem(TOKEN_KEY, result.access_token); return userShape(result.user);
}
export async function restoreSession(): Promise<User | null> { if (!localStorage.getItem(TOKEN_KEY)) return null; try { return userShape(await api<BackendUser>("/auth/me")); } catch { localStorage.removeItem(TOKEN_KEY); return null; } }
export async function logout() { try { await api("/auth/logout", { method: "POST" }); } finally { localStorage.removeItem(TOKEN_KEY); } }
export async function createEvent(input: Record<string, unknown>) { return api<Record<string, unknown>>("/events", { method: "POST", body: JSON.stringify(input) }); }
export async function updateEvent(id: string, input: Record<string, unknown>) { return api<Record<string, unknown>>(`/events/${encodeURIComponent(id)}`, { method: "PATCH", body: JSON.stringify(input) }); }
export async function deleteEvent(id: string) { return api<void>(`/events/${encodeURIComponent(id)}`, { method: "DELETE" }); }
export async function createBank(input: { name: string; code: string; details: Record<string, unknown> }) { return api<MobileBank>("/banks", { method: "POST", body: JSON.stringify(input) }); }
export async function updateBank(id: number, input: { name: string; code: string; details: Record<string, unknown> }) { return api<MobileBank>(`/banks/${id}`, { method: "PATCH", body: JSON.stringify(input) }); }
export async function deleteBank(id: number) { return api<void>(`/banks/${id}`, { method: "DELETE" }); }
export async function decideEvent(id: string, decision: "approve" | "reject") { return api(`/events/${encodeURIComponent(id)}/${decision}`, { method: "POST" }); }
export type AssistantChatResponse = {
  conversation_id: string;
  answer: string;
  language: string;
  sources: { type: string; description: string }[];
  provider: string;
};
export async function askCopilot(
  message: string,
  bankId: number | null,
  conversationId: string | null,
  context: {
    page: string;
    selected_period?: string;
    chart_title?: string;
    metric?: string;
  },
) {
  return api<AssistantChatResponse>("/assistant/chat", {
    method: "POST",
    body: JSON.stringify({
      message,
      ...(conversationId ? { conversation_id: conversationId } : {}),
      source: "mobile",
      context: { ...context, ...(bankId == null ? {} : { selected_bank_id: bankId }) },
    }),
  });
}
export async function loadAssistantConversation(conversationId: string) {
  return api<{
    conversation_id: string;
    messages: { role: "user" | "assistant"; content: string; language: string; sources: { type: string; description: string }[] }[];
  }>(`/assistant/conversations/${encodeURIComponent(conversationId)}`);
}
export async function loadForecastHorizon(horizon: "168h" | "720h", bankId: number | null): Promise<ForecastPoint[]> {
  const hours = horizon === "168h" ? 168 : 720;
  const bankParam = bankId == null ? "" : `&bank_id=${bankId}`;
  const result = await api<{ data: ForecastPoint[] }>(`/forecasts?horizon_hours=${hours}${bankParam}`);
  return result.data;
}
export async function loadMobileData(requestedBankId?: number): Promise<MobileData> {
  const me = await api<BackendUser>("/auth/me");
  const rawBanks = me.role === "central_admin" ? await api<(Record<string, unknown> & { id: number; name: string; code: string })[]>("/banks") : [];
  const banks: MobileBank[] = rawBanks.map((bank) => {
    const { id, name, code, ...details } = bank;
    return { id: Number(id), name: String(name), code: String(code), details };
  });
  const requested = requestedBankId ?? (Number(localStorage.getItem("tf_mobile_bank_id")) || null);
  const selectedBankId = me.role === "central_admin" ? (requested != null && banks.some((bank) => bank.id === requested) ? requested : banks[0]?.id ?? null) : me.bank_id;
  if (me.role === "central_admin" && selectedBankId) localStorage.setItem("tf_mobile_bank_id", String(selectedBankId));
  const bankQuery = selectedBankId == null ? "" : `?bank_id=${selectedBankId}`;
  const bankParam = selectedBankId == null ? "" : `&bank_id=${selectedBankId}`;
  const reviewPath = me.role === "bank_user" ? "/events/submissions" : "/events/pending";
  const [dashboard, ...rest] = await Promise.all([api<Record<string, unknown>>(`/dashboard${bankQuery}`), api<{ data: ForecastPoint[] }>(`/forecasts?horizon_hours=1${bankParam}`), api<{ timestamp: string; volume: number }[]>(`/forecasts/history?limit=48${bankParam}`), api<Record<string, unknown>[]>(`/alerts${bankQuery}`), api<Record<string, unknown>[]>(`/calendar/events${bankQuery}`), api<Record<string, unknown>[]>(reviewPath), api<MobileCategory[]>("/event-categories"), api<MobileNotification[]>("/notifications")]);
  const [f1, history, rawAlerts, calendarEvents, reviewEvents, categories, notifications] = rest as [
    { data: ForecastPoint[]; selected_model?: string; model?: string; training_data_cutoff?: string | null; input_data_cutoff?: string | null },
    { timestamp: string; volume: number }[],
    Record<string, unknown>[],
    Record<string, unknown>[],
    Record<string, unknown>[],
    MobileCategory[],
    MobileNotification[],
  ];
  const f24 = Array.isArray(dashboard.forecast) ? dashboard.forecast as ForecastPoint[] : [];
  const rawEvents = [...new Map([...calendarEvents, ...reviewEvents].map((event) => [String(event.id), event])).values()];
  const alerts: Alert[] = rawAlerts.map((a) => { const m = a.metrics as Record<string, unknown> || {}; const severity = String(a.severity); return { id: String(a.id), severity: severity === "critical" || severity === "high" ? "critical" : severity === "medium" ? "warning" : "info", title: String(a.title), description: String(a.explanation), horizon: `+${m.forecast_horizon_hours || "?"}h`, volume: m.expected_volume == null ? "—" : `${Number(m.expected_volume).toLocaleString()} tx`, reason: String(a.explanation), action: String(m.suggested_action || "Review alert details."), time: String(a.created_at || ""), org: `Bank ${a.bank_id}`, status: String(a.status || "open"), channel: String(m.channel || "all"), alertProbability: m.alert_probability == null ? undefined : Number(m.alert_probability), lowerBound: m.lower_bound == null ? undefined : Number(m.lower_bound), upperBound: m.upper_bound == null ? undefined : Number(m.upper_bound), capacity: m.capacity_tx_per_hour == null ? undefined : Number(m.capacity_tx_per_hour), capacityRiskEstimate: Boolean(m.capacity_risk_estimate) }; });
  const events: Ev[] = rawEvents.map((e) => { const start = new Date(String(e.starts_at)); const impact = String(e.impact_level || "medium").toLowerCase(); const backendStatus = String(e.status || "proposed"); return { id: String(e.id), title: String(e.title), category: String(e.category), date: start.toLocaleString(), day: start.getDate(), status: ["approved", "confirmed"].includes(backendStatus) ? "confirmed" : backendStatus === "estimated" ? "estimated" : "proposed", backendStatus, impact: impact === "high" ? "high" : impact === "low" ? "low" : "medium", channels: Array.isArray(e.channels) ? e.channels.map(String) : [], scope: String(e.scope || "Bank"), description: String(e.description || ""), org: e.bank_id == null ? "National" : `Bank ${e.bank_id}`, bankId: typeof e.bank_id === "number" ? e.bank_id : null, createdBy: typeof e.created_by === "number" ? e.created_by : null, visibility: String(e.visibility || "published"), source: String(e.source || "declared"), startsAt: String(e.starts_at), endsAt: String(e.ends_at) }; });
  return { dashboard, forecasts: { "1h": f1.data, "24h": f24, "168h": [], "720h": [] }, forecastModel: String(dashboard.forecast_model || f24[0]?.model || "Selected backend model"), forecastArtifactCutoff: typeof dashboard.forecast_artifact_cutoff === "string" ? dashboard.forecast_artifact_cutoff : null, forecastInputCutoff: typeof dashboard.forecast_input_cutoff === "string" ? dashboard.forecast_input_cutoff : null, history, alerts, events, banks, categories, notifications, selectedBankId };
}
