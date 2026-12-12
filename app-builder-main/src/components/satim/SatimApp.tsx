import { useEffect, useMemo, useState, type ReactNode } from "react";
import {
  Area, ComposedChart, Line, ResponsiveContainer, Tooltip, XAxis, YAxis, CartesianGrid,
} from "recharts";
import {
  LayoutGrid, TrendingUp, CalendarDays, Bell, Sparkles, ChevronLeft, ChevronRight, Plus, LogOut,
  AlertTriangle, AlertOctagon, Info, Send, ShieldCheck, Clock, Activity, CheckCircle2, User as UserIcon,
} from "lucide-react";
import {
  ROLE_LABEL, fmt,
  type Alert, type Ev, type Horizon, type Impact, type Point, type Severity, type User,
} from "@/lib/satim-data";
import { login as backendLogin, restoreSession, logout as backendLogout, loadMobileData, loadForecastHorizon, createEvent, updateEvent, deleteEvent, decideEvent, askCopilot, loadAssistantConversation, api, createBank, updateBank, deleteBank, type AssistantChatResponse, type MobileBank, type MobileCategory, type MobileData, type MobileNotification } from "@/lib/forecast-api";

type Tab = "overview" | "forecasts" | "events" | "alerts" | "assistant";
type View =
  | { kind: "tab" } | { kind: "notifications" } | { kind: "declare"; draft?: Partial<Draft>; eventId?: string } | { kind: "event"; ev: Ev }
  | { kind: "alert"; alert: Alert } | { kind: "profile" } | { kind: "banks" };
type Draft = { title: string; category: string; description: string; start: string; end: string; channels: string[]; scope: string; impact: Impact; visibility: string };
type Submission = Draft & { id: string; status: "pending" | "approved" | "rejected" };
const algiersDateTimeInput = (stamp: Date) => {
  const parts = new Intl.DateTimeFormat("en-GB", { timeZone: "Africa/Algiers", year: "numeric", month: "2-digit", day: "2-digit", hour: "2-digit", minute: "2-digit", hourCycle: "h23" })
    .formatToParts(stamp).reduce<Record<string, string>>((result, part) => ({ ...result, [part.type]: part.value }), {});
  return `${parts.year}-${parts.month}-${parts.day}T${parts.hour}:${parts.minute}`;
};
const algiersDateTime = (value: string) => new Date(`${value}:00+01:00`);

function Logo({ small }: { small?: boolean }) {
  return (
    <div className="flex items-center gap-2">
      <div className={`grid place-items-center rounded-lg bg-primary text-primary-foreground font-black ${small ? "h-8 w-8 text-sm" : "h-14 w-14 text-2xl"}`}>S</div>
      <div className="leading-tight">
        <div className={`font-extrabold tracking-tight text-foreground ${small ? "text-base" : "text-2xl"}`}>SATIM</div>
        <div className={`font-medium text-muted-foreground ${small ? "text-[10px]" : "text-xs"}`}>Transaction Forecast</div>
      </div>
    </div>
  );
}

const Card = ({ children, className = "", onClick }: { children: ReactNode; className?: string; onClick?: () => void }) => (
  <div onClick={onClick} className={`rounded-2xl border border-border bg-card p-4 shadow-card ${onClick ? "cursor-pointer active:scale-[0.99] transition" : ""} ${className}`}>{children}</div>
);
const sevStyle: Record<Severity, { cls: string; icon: typeof Info; label: string }> = {
  critical: { cls: "bg-critical/10 text-critical border-critical/30", icon: AlertOctagon, label: "Critical" },
  warning: { cls: "bg-warning/10 text-warning border-warning/30", icon: AlertTriangle, label: "Warning" },
  info: { cls: "bg-info/10 text-info border-info/30", icon: Info, label: "Info" },
};
const impactCls: Record<Impact, string> = { low: "bg-success/10 text-success", medium: "bg-warning/10 text-warning", high: "bg-critical/10 text-critical" };
const Pill = ({ className, children }: { className: string; children: ReactNode }) => (
  <span className={`inline-flex items-center rounded-full px-2 py-0.5 text-[11px] font-semibold capitalize ${className}`}>{children}</span>
);

function ForecastChart({ height = 180, points = [] }: { height?: number; points?: Point[] }) {
  const data = useMemo(() => points.map((p) => ({ ...p, band: p.low !== undefined && p.high !== undefined ? [p.low, p.high] : undefined })), [points]);
  return (
    <div style={{ height }}>
      <ResponsiveContainer width="100%" height="100%">
        <ComposedChart data={data} margin={{ top: 8, right: 4, left: -18, bottom: 0 }}>
          <CartesianGrid stroke="var(--border)" vertical={false} />
          <XAxis dataKey="t" tick={{ fontSize: 10, fill: "var(--muted-foreground)" }} interval="preserveStartEnd" minTickGap={24} />
          <YAxis tick={{ fontSize: 10, fill: "var(--muted-foreground)" }} tickFormatter={(v: number) => `${Math.round(v / 1000)}k`} />
          <Tooltip contentStyle={{ borderRadius: 12, fontSize: 12, border: "1px solid var(--border)" }} formatter={(v) => (Array.isArray(v) ? `${fmt(Number(v[0]))} – ${fmt(Number(v[1]))}` : fmt(Number(v)))} />
          <Area dataKey="band" name="Uncertainty range" stroke="none" fill="var(--primary)" fillOpacity={0.12} />
          <Line dataKey="observed" name="Observed" stroke="var(--foreground)" strokeWidth={2} dot={false} />
          <Line dataKey="forecast" name="Forecast" stroke="var(--primary)" strokeWidth={2} strokeDasharray="5 4" dot={false} />
        </ComposedChart>
      </ResponsiveContainer>
    </div>
  );
}
const Legend = () => (
  <div className="mt-2 flex flex-wrap gap-3 text-[11px] text-muted-foreground">
    <span className="flex items-center gap-1"><span className="h-0.5 w-4 bg-foreground" />Observed</span>
    <span className="flex items-center gap-1"><span className="h-0.5 w-4 border-t-2 border-dashed border-primary" />Forecast</span>
    <span className="flex items-center gap-1"><span className="h-2 w-4 rounded-sm bg-primary/15" />Uncertainty</span>
  </div>
);

function Header({ title, onBack, right }: { title: string; onBack?: () => void; right?: ReactNode }) {
  return (
    <div className="sticky top-0 z-10 flex items-center gap-2 border-b border-border bg-background/95 px-4 py-3 backdrop-blur">
      {onBack && <button aria-label="Back" onClick={onBack} className="-ml-1 rounded-full p-1 hover:bg-muted"><ChevronLeft className="h-5 w-5" /></button>}
      <h1 className="flex-1 text-lg font-bold">{title}</h1>
      {right}
    </div>
  );
}

/* ---------------- Login ---------------- */
function Login({ onLogin }: { onLogin: (u: User) => void }) {
  const [email, setEmail] = useState("");
  const [pw, setPw] = useState("");
  const [err, setErr] = useState("");
  const [busy, setBusy] = useState(false);
  const submit = async () => {
    setErr(""); setBusy(true);
    try { onLogin(await backendLogin(email.trim(), pw)); } catch (e) { setErr(e instanceof Error ? e.message : "Unable to sign in."); } finally { setBusy(false); }
  };
  return (
    <div className="flex min-h-full flex-col px-6 pb-8 pt-16">
      <Logo />
      <h2 className="mt-12 text-2xl font-bold">Sign in</h2>
      <p className="mt-1 text-sm text-muted-foreground">Monitor and anticipate payment transaction volumes.</p>
      <label className="mt-8 text-xs font-semibold text-muted-foreground" htmlFor="email">Email</label>
      <input id="email" value={email} onChange={(e) => setEmail(e.target.value)} className="mt-1 rounded-xl border border-input bg-card px-4 py-3 text-sm outline-hidden focus:border-primary" />
      <label className="mt-4 text-xs font-semibold text-muted-foreground" htmlFor="pw">Password</label>
      <input id="pw" type="password" value={pw} onChange={(e) => setPw(e.target.value)} className="mt-1 rounded-xl border border-input bg-card px-4 py-3 text-sm outline-hidden focus:border-primary" />
      {err && <p className="mt-2 text-sm text-critical">{err}</p>}
      <button disabled={busy} onClick={() => void submit()} className="mt-6 rounded-xl bg-primary py-3.5 font-semibold text-primary-foreground shadow-elegant hover:bg-primary/90 disabled:opacity-60">{busy ? "Signing in…" : "Log in"}</button>
      <p className="mt-4 text-xs text-muted-foreground">Use your Transaction Forecast platform account.</p>
      <p className="mt-auto pt-8 text-center text-[11px] text-muted-foreground">© 2026 SATIM · Secure access</p>
    </div>
  );
}

/* ---------------- Screens ---------------- */
function Overview({ user, data, banks, selectedBankId, setSelectedBankId, go, openEvent, openAlert, setTab, alerts, events }: {
  user: User; data: MobileData; banks: { id: number; name: string }[]; selectedBankId: number | null; setSelectedBankId: (id: number) => void; go: (v: View) => void; openEvent: (e: Ev) => void; openAlert: (a: Alert) => void; setTab: (t: Tab) => void; alerts: Alert[]; events: Ev[];
}) {
  const history: Point[] = data.history.slice(-24).map((item) => ({
    t: new Intl.DateTimeFormat("en-GB", { timeZone: "Africa/Algiers", day: "2-digit", hour: "2-digit", minute: "2-digit" }).format(new Date(item.timestamp)),
    observed: item.volume,
  }));
  const forecast = data.forecasts["24h"] ?? [];
  const forecastPoints: Point[] = forecast.map((item) => ({
    t: new Intl.DateTimeFormat("en-GB", { timeZone: "Africa/Algiers", day: "2-digit", hour: "2-digit", minute: "2-digit" }).format(new Date(item.timestamp)),
    forecast: item.predicted_volume,
    low: item.lower_bound,
    high: item.upper_bound,
  }));
  const forecastVolume = forecast.reduce((total, item) => total + item.predicted_volume, 0);
  const peak = forecast.reduce<(typeof forecast)[number] | null>((highest, item) => !highest || item.predicted_volume > highest.predicted_volume ? item : highest, null);
  const pendingCount = user.role === "bankUser" ? 0 : Math.max(
    events.filter((event) => event.backendStatus === "pending" || event.backendStatus === "submitted").length,
    data.notifications.filter((notification) => notification.category === "event_review" && !notification.read_at).length,
  );
  return (
    <div className="space-y-4 p-4">
      <div className="rounded-2xl bg-primary p-4 text-primary-foreground shadow-elegant">
        <h2 className="mt-1 text-xl font-bold">Hello, {user.name.split(" ")[0]}</h2>
        <p className="text-xs opacity-80">{user.org} · {ROLE_LABEL[user.role]}</p>
        {user.role === "central" ? (
            <select aria-label="Bank scope for forecasts" value={selectedBankId ?? ""} onChange={(e) => setSelectedBankId(Number(e.target.value))} className="mt-3 w-full rounded-lg bg-primary-foreground/15 px-3 py-2 text-sm">
            {banks.map((b) => <option key={b.id} value={b.id} className="text-foreground">{b.name}</option>)}
          </select>
        ) : <div className="mt-3 rounded-lg bg-primary-foreground/15 px-3 py-2 text-sm">Scope: {user.org} only</div>}
      </div>
      <div className="grid grid-cols-2 gap-3">
        <Card><p className="text-xs text-muted-foreground">Predicted volume (24h)</p><p className="mt-1 text-xl font-bold">{fmt(Math.round(forecastVolume))}</p><p className="text-xs text-muted-foreground">Backend forecast</p></Card>
        <Card><p className="text-xs text-muted-foreground">Observed history</p><p className="mt-1 text-xl font-bold">{fmt(Number(data.dashboard.transaction_volume || 0))}</p><p className="text-xs text-muted-foreground">Supplied transaction history</p></Card>
        <Card><p className="text-xs text-muted-foreground">Next expected peak</p><p className="mt-1 text-sm font-bold">{peak ? new Intl.DateTimeFormat("en-GB", { timeZone: "Africa/Algiers", dateStyle: "medium", timeStyle: "short" }).format(new Date(peak.timestamp)) : "Unavailable"}</p><p className="text-xs text-muted-foreground">{peak ? `${fmt(Math.round(peak.predicted_volume))} transactions` : "Forecast unavailable"}</p></Card>
        <Card onClick={() => setTab("alerts")}><p className="text-xs text-muted-foreground">Active alerts</p><p className="mt-1 text-xl font-bold text-critical">{alerts.filter((a) => !["resolved", "dismissed"].includes(String(a.status))).length}</p><p className="text-xs text-muted-foreground">tap to review</p></Card>
      </div>
      <Card>
        <div className="flex items-center justify-between"><h3 className="font-semibold">Historical vs forecast · 24h</h3><button onClick={() => setTab("forecasts")} className="text-xs font-semibold text-primary">Details</button></div>
        <ForecastChart height={160} points={[...history, ...forecastPoints]} /><Legend />
      </Card>
      <div className="grid grid-cols-2 gap-3">
        <button onClick={() => setTab("forecasts")} className="flex items-center justify-center gap-2 rounded-xl border border-border bg-card py-3 text-sm font-semibold"><TrendingUp className="h-4 w-4 text-primary" />Forecasts</button>
        <button onClick={() => go({ kind: "declare" })} className="flex items-center justify-center gap-2 rounded-xl bg-primary py-3 text-sm font-semibold text-primary-foreground"><Plus className="h-4 w-4" />Declare event</button>
      </div>
      <Section title="Upcoming events" action={() => setTab("events")}>
        {events.slice(0, 3).map((e) => <EventRow key={e.id} e={e} onClick={() => openEvent(e)} />)}
      </Section>
      {pendingCount > 0 && <Card onClick={() => setTab("events")}><p className="font-semibold">{pendingCount} event{pendingCount === 1 ? "" : "s"} awaiting review</p><p className="text-xs text-muted-foreground">Open Events to review submissions for your organization.</p></Card>}
      <Section title="Recent critical alerts" action={() => setTab("alerts")}>
        {alerts.filter((a) => a.severity === "critical").map((a) => <AlertRow key={a.id} a={a} onClick={() => openAlert(a)} />)}
      </Section>
    </div>
  );
}
const Section = ({ title, action, children }: { title: string; action?: () => void; children: ReactNode }) => (
  <div>
    <div className="mb-2 flex items-center justify-between"><h3 className="font-semibold">{title}</h3>{action && <button onClick={action} className="text-xs font-semibold text-primary">View all</button>}</div>
    <div className="space-y-2">{children}</div>
  </div>
);
function EventRow({ e, onClick }: { e: Ev; onClick: () => void }) {
  return (
    <Card onClick={onClick} className="flex items-center gap-3 p-3">
      <div className="grid h-11 w-11 shrink-0 place-items-center rounded-xl bg-accent text-sm font-bold text-primary">{e.day > 31 ? 1 : e.day}</div>
      <div className="min-w-0 flex-1"><p className="truncate text-sm font-semibold">{e.title}</p><p className="truncate text-xs text-muted-foreground">{e.category} · {e.date}</p></div>
      <Pill className={impactCls[e.impact]}>{e.impact}</Pill>
    </Card>
  );
}
function AlertRow({ a, onClick }: { a: Alert; onClick: () => void }) {
  const s = sevStyle[a.severity];
  return (
    <Card onClick={onClick} className={`flex gap-3 border-l-4 p-3 ${s.cls.split(" ").find((c) => c.startsWith("border-"))}`}>
      <s.icon className={`mt-0.5 h-5 w-5 shrink-0 ${s.cls.split(" ").find((c) => c.startsWith("text-"))}`} />
      <div className="min-w-0 flex-1">
        <div className="flex items-start justify-between gap-2"><p className="text-sm font-semibold">{a.title}</p><span className="shrink-0 text-[10px] text-muted-foreground">{a.horizon}</span></div>
        <p className="text-xs text-muted-foreground">{a.description}</p>
        <p className="mt-1 text-[10px] text-muted-foreground">{a.time}</p>
      </div>
    </Card>
  );
}

function Forecasts({ user, data, horizon, setHorizon, loadingForecastHorizon }: { user: User; data: MobileData; horizon: Horizon; setHorizon: (horizon: Horizon) => void; loadingForecastHorizon: Horizon | null }) {
  const h = horizon;
  const forecast = data.forecasts[h] ?? [];
  const waitingForHorizon = loadingForecastHorizon === h && forecast.length === 0;
  const actualPoints: Point[] = data.history.slice(-24).map((item) => ({
    t: new Intl.DateTimeFormat("en-GB", { timeZone: "Africa/Algiers", day: "2-digit", hour: "2-digit", minute: "2-digit" }).format(new Date(item.timestamp)),
    observed: item.volume,
  }));
  const forecastPoints: Point[] = forecast.map((item) => ({
    t: new Intl.DateTimeFormat("en-GB", { timeZone: "Africa/Algiers", day: "2-digit", hour: "2-digit", minute: "2-digit" }).format(new Date(item.timestamp)),
    forecast: item.predicted_volume,
    low: item.lower_bound,
    high: item.upper_bound,
  }));
  const predictedVolume = forecast.reduce((total, item) => total + item.predicted_volume, 0);
  const lowerBound = forecast.reduce((total, item) => total + (item.lower_bound ?? item.predicted_volume), 0);
  const upperBound = forecast.reduce((total, item) => total + (item.upper_bound ?? item.predicted_volume), 0);
  const peak = forecast.reduce<(typeof forecast)[number] | null>((highest, item) => !highest || item.predicted_volume > highest.predicted_volume ? item : highest, null);
  return (
    <div className="space-y-4 p-4">
      <div className="grid grid-cols-4 rounded-xl bg-muted p-1">
        {(["1h", "24h", "168h", "720h"] as Horizon[]).map((x) => (
          <button key={x} onClick={() => setHorizon(x)} className={`rounded-lg py-2 text-sm font-semibold ${h === x ? "bg-secondary-foreground text-background shadow" : "text-muted-foreground"}`}>+{x}</button>
        ))}
      </div>
      <div className="grid grid-cols-2 gap-3">
        <Card><p className="text-xs text-muted-foreground">Estimated volume</p><p className="mt-1 text-lg font-bold">{waitingForHorizon ? "…" : fmt(Math.round(predictedVolume))}</p><p className="text-xs text-muted-foreground">{waitingForHorizon ? "Loading forecast…" : `Model estimate across ${forecast.length} hour(s)`}</p></Card>
        <Card><p className="text-xs text-muted-foreground">Estimated range</p><p className="mt-1 text-lg font-bold">{waitingForHorizon ? "…" : `${fmt(Math.round(lowerBound))}–${fmt(Math.round(upperBound))}`}</p><p className="text-xs text-muted-foreground">Uncertainty bounds; actual outcomes may differ</p></Card>
      </div>
      <p className="px-1 text-xs text-muted-foreground">Frozen model artifact data through {data.forecastArtifactCutoff ? new Date(data.forecastArtifactCutoff).toLocaleDateString("en-GB", { timeZone: "Africa/Algiers" }) : "unavailable"}; current database input through {data.forecastInputCutoff ? new Date(data.forecastInputCutoff).toLocaleString("en-GB", { timeZone: "Africa/Algiers" }) : "unavailable"}. Forecasts are estimates, not guarantees.</p>
      <Card>
        <div className="flex items-center justify-between"><h3 className="font-semibold">Forecast +{h}</h3><span className="text-xs text-muted-foreground">{data.forecastModel}</span></div>
        {forecast.length ? <ForecastChart height={220} points={[...actualPoints, ...forecastPoints]} /> : <p className="py-8 text-center text-sm text-muted-foreground">{waitingForHorizon ? "Loading extended forecast…" : "No forecast data is available for this bank."}</p>}<Legend />
      </Card>
      <Card>
        <h3 className="font-semibold">Estimated peak period</h3>
        <div className="mt-2 divide-y divide-border text-sm">
          <div className="flex justify-between py-2"><span>Estimated peak time</span><span className="font-semibold">{peak ? new Intl.DateTimeFormat("en-GB", { timeZone: "Africa/Algiers", dateStyle: "medium", timeStyle: "short" }).format(new Date(peak.timestamp)) : "Unavailable"}</span></div>
          <div className="flex justify-between py-2"><span>Peak volume</span><span className="font-semibold">{peak ? fmt(Math.round(peak.predicted_volume)) : "—"}</span></div>
          <div className="flex justify-between py-2"><span>Organization</span><span className="font-semibold">{user.org}</span></div>
        </div>
      </Card>
    </div>
  );
}

function Events({ go, openEvent, events }: { go: (v: View) => void; openEvent: (e: Ev) => void; events: Ev[] }) {
  const [sel, setSel] = useState<number | null>(null);
  const [month, setMonth] = useState(() => {
    const now = new Date();
    return new Date(now.getFullYear(), now.getMonth(), 1);
  });
  const year = month.getFullYear();
  const monthIndex = month.getMonth();
  const firstDow = (new Date(year, monthIndex, 1).getDay() + 6) % 7;
  const days = Array.from({ length: new Date(year, monthIndex + 1, 0).getDate() }, (_, i) => i + 1);
  const dateParts = (event: Ev): Record<string, string> | null => {
    if (!event.startsAt) return null;
    return new Intl.DateTimeFormat("en-CA", {
      timeZone: "Africa/Algiers", year: "numeric", month: "2-digit", day: "2-digit",
    }).formatToParts(new Date(event.startsAt)).reduce<Record<string, string>>((result, part) => ({ ...result, [part.type]: part.value }), {});
  };
  const monthEvents = events.filter((event) => {
    const parts = dateParts(event);
    return parts !== null && Number(parts.year) === year && Number(parts.month) === monthIndex + 1;
  });
  const byDay = (d: number) => monthEvents.filter((event) => Number(dateParts(event)?.day) === d);
  const list = sel == null ? monthEvents : byDay(sel);
  return (
    <div className="space-y-4 p-4">
      <Card>
        <div className="mb-3 flex items-center justify-between"><button aria-label="Previous month" onClick={() => { setSel(null); setMonth(new Date(year, monthIndex - 1, 1)); }} className="rounded-full p-1 hover:bg-muted"><ChevronLeft className="h-4 w-4 text-muted-foreground" /></button><h3 className="font-semibold">{new Intl.DateTimeFormat("en", { month: "long", year: "numeric" }).format(month)}</h3><button aria-label="Next month" onClick={() => { setSel(null); setMonth(new Date(year, monthIndex + 1, 1)); }} className="rounded-full p-1 hover:bg-muted"><ChevronRight className="h-4 w-4 text-muted-foreground" /></button></div>
        <div className="grid grid-cols-7 gap-1 text-center text-[11px] text-muted-foreground">{["M", "T", "W", "T", "F", "S", "S"].map((d, i) => <span key={i}>{d}</span>)}</div>
        <div className="mt-1 grid grid-cols-7 gap-1 text-center text-sm">
          {Array.from({ length: firstDow }).map((_, i) => <span key={`b${i}`} />)}
          {days.map((d) => {
            const evs = byDay(d);
            return (
              <button key={d} onClick={() => setSel(sel === d ? null : d)} className={`relative aspect-square rounded-lg ${sel === d ? "bg-primary text-primary-foreground" : "hover:bg-muted"}`}>
                {d}
                {evs.length > 0 && <span className={`absolute bottom-1 left-1/2 h-1.5 w-1.5 -translate-x-1/2 rounded-full ${sel === d ? "bg-primary-foreground" : evs.some((e) => e.impact === "high") ? "bg-critical" : "bg-warning"}`} />}
              </button>
            );
          })}
        </div>
      </Card>
      <button onClick={() => go({ kind: "declare" })} className="flex w-full items-center justify-center gap-2 rounded-xl bg-primary py-3.5 font-semibold text-primary-foreground shadow-elegant"><Plus className="h-5 w-5" />Declare an Event</button>
      <Section title={sel ? `Events on ${new Intl.DateTimeFormat("en", { month: "short", timeZone: "Africa/Algiers" }).format(new Date(year, monthIndex, sel))} ${sel}` : "Upcoming events"}>
        {list.length === 0 ? <p className="py-6 text-center text-sm text-muted-foreground">No events on this day.</p> : list.map((e) => <EventRow key={e.id} e={e} onClick={() => openEvent(e)} />)}
      </Section>
    </div>
  );
}

const defaultStart = algiersDateTimeInput(new Date(Date.now() + 24 * 60 * 60 * 1000));
const emptyDraft: Draft = { title: "", category: "", description: "", start: defaultStart, end: algiersDateTimeInput(new Date(algiersDateTime(defaultStart).getTime() + 60 * 60 * 1000)), channels: [], scope: "", impact: "medium", visibility: "published" };
function Declare({ user, categories, channels, initial, eventId, onBack, onSubmit, submissions }: { user: User; categories: MobileCategory[]; channels: string[]; initial?: Partial<Draft>; eventId?: string; onBack: () => void; onSubmit: (d: Draft, eventId?: string) => Promise<void>; submissions: Submission[] }) {
  const activeCategories = categories.filter((category) => category.active || category.name === initial?.category);
  const [d, setD] = useState<Draft>({ ...emptyDraft, category: activeCategories.find((category) => category.active)?.name ?? "", scope: user.org, ...initial });
  const [done, setDone] = useState(false);
  const [submitError, setSubmitError] = useState("");
  const [saving, setSaving] = useState(false);
  const set = <K extends keyof Draft>(k: K, v: Draft[K]) => setD((p) => ({ ...p, [k]: v }));
  const valid = d.title.trim().length > 2 && d.channels.length > 0 && activeCategories.some((category) => category.name === d.category);
  const field = "mt-1 w-full rounded-xl border border-input bg-card px-3 py-2.5 text-sm";
  if (done) return (
    <div>
      <Header title="Submitted" onBack={onBack} />
      <div className="space-y-4 p-4">
        <Card className="text-center"><CheckCircle2 className="mx-auto h-12 w-12 text-success" /><h3 className="mt-2 font-bold">{eventId ? "Event updated" : user.role === "bankAdmin" || user.role === "central" ? "Event published" : "Sent for validation"}</h3><p className="mt-1 text-sm text-muted-foreground">{user.role === "bankUser" ? "Your event stays out of shared calendars and forecasts until approved." : "The event is saved with the permissions of your role."}</p></Card>
        <Section title="My declarations">
          {submissions.map((s) => (
            <Card key={s.id} className="flex items-center justify-between p-3"><div><p className="text-sm font-semibold">{s.title}</p><p className="text-xs text-muted-foreground">{s.category}</p></div>
              <Pill className={s.status === "approved" ? "bg-success/10 text-success" : s.status === "rejected" ? "bg-critical/10 text-critical" : "bg-warning/10 text-warning"}>{s.status}</Pill></Card>
          ))}
        </Section>
      </div>
    </div>
  );
  return (
    <div>
      <Header title="Declare an Event" onBack={onBack} />
      <div className="space-y-3 p-4">
        <div className="flex gap-2 rounded-xl bg-info/10 p-3 text-xs text-info"><ShieldCheck className="h-4 w-4 shrink-0" />{user.role === "bankAdmin" ? "Bank administrator events are published immediately within this bank." : "Your event is sent to your bank administrator for review. Pending events stay out of the calendar and forecasts."}</div>
        <label className="block text-xs font-semibold text-muted-foreground">Event title<input className={field} value={d.title} onChange={(e) => set("title", e.target.value)} placeholder="e.g. Ramadan e-commerce campaign" /></label>
        <label className="block text-xs font-semibold text-muted-foreground">Category<select className={field} value={d.category} onChange={(e) => set("category", e.target.value)} required><option value="">{activeCategories.length ? "Select a category" : "No active event categories"}</option>{activeCategories.map((category) => <option key={category.name} value={category.name}>{category.label}</option>)}</select></label>
        <label className="block text-xs font-semibold text-muted-foreground">Description<textarea rows={3} className={field} value={d.description} onChange={(e) => set("description", e.target.value)} /></label>
        <div className="grid grid-cols-2 gap-2">
          <label className="block text-xs font-semibold text-muted-foreground">Start<input type="datetime-local" className={field} value={d.start} onChange={(e) => set("start", e.target.value)} /></label>
          <label className="block text-xs font-semibold text-muted-foreground">End<input type="datetime-local" className={field} value={d.end} onChange={(e) => set("end", e.target.value)} /></label>
        </div>
        <div><p className="text-xs font-semibold text-muted-foreground">Affected payment channels</p>
          <div className="mt-1 flex flex-wrap gap-2">{channels.map((c) => {
            const on = d.channels.includes(c);
            return <button key={c} onClick={() => set("channels", on ? d.channels.filter((x) => x !== c) : [...d.channels, c])} className={`rounded-full border px-3 py-1.5 text-xs font-medium ${on ? "border-primary bg-primary text-primary-foreground" : "border-input bg-card"}`}>{c}</button>;
          })}</div></div>
        <label className="block text-xs font-semibold text-muted-foreground">Scope<input className={field} value={d.scope} onChange={(e) => set("scope", e.target.value)} /></label>
        {user.role !== "central" && <label className="block text-xs font-semibold text-muted-foreground">Visibility<select className={field} value={d.visibility} onChange={(e) => set("visibility", e.target.value)}><option value="published">Published to authorized calendar</option><option value="organization_only">Only my organization</option></select></label>}
        <div><p className="text-xs font-semibold text-muted-foreground">Expected impact</p>
          <div className="mt-1 grid grid-cols-3 gap-2">{(["low", "medium", "high"] as Impact[]).map((i) => <button key={i} onClick={() => set("impact", i)} className={`rounded-lg border py-2 text-sm font-semibold capitalize ${d.impact === i ? "border-primary bg-accent text-primary" : "border-input bg-card"}`}>{i}</button>)}</div></div>
        {submitError && <p role="alert" className="text-sm text-critical">{submitError}</p>}
        <button disabled={!valid || saving} onClick={() => { setSaving(true); setSubmitError(""); void onSubmit(d, eventId).then(() => setDone(true)).catch((e: unknown) => setSubmitError(e instanceof Error ? e.message : "Could not submit event.")).finally(() => setSaving(false)); }} className="mt-2 w-full rounded-xl bg-primary py-3.5 font-semibold text-primary-foreground disabled:opacity-40">{saving ? "Saving…" : eventId ? "Save changes" : user.role === "bankAdmin" ? "Publish bank event" : user.role === "central" ? "Publish global event" : "Submit for bank review"}</button>
        {!activeCategories.length && <p className="text-center text-xs text-critical">No active event categories are configured.</p>}
        {!channels.length && <p className="text-center text-xs text-critical">No transaction channels are available for this organization.</p>}
        {!valid && activeCategories.length > 0 && channels.length > 0 && <p className="text-center text-xs text-muted-foreground">Add a title, category, and at least one channel.</p>}
      </div>
    </div>
  );
}

function Alerts({ openAlert, alerts }: { openAlert: (a: Alert) => void; alerts: Alert[] }) {
  const [f, setF] = useState<Severity | "all">("all");
  const list = alerts.filter((a) => f === "all" || a.severity === f);
  return (
    <div className="space-y-4 p-4">
      <div className="flex gap-2 overflow-x-auto">
        {(["all", "critical", "warning", "info"] as const).map((s) => (
          <button key={s} onClick={() => setF(s)} className={`shrink-0 rounded-full border px-3 py-1.5 text-xs font-semibold capitalize ${f === s ? "border-primary bg-primary text-primary-foreground" : "border-input bg-card"}`}>
            {s} ({s === "all" ? alerts.length : alerts.filter((a) => a.severity === s).length})
          </button>
        ))}
      </div>
      {list.length === 0 ? <p className="py-10 text-center text-sm text-muted-foreground">No alerts in this category.</p> : list.map((a) => <AlertRow key={a.id} a={a} onClick={() => openAlert(a)} />)}
    </div>
  );
}

function NotificationCenter({ notifications, error, onBack, onOpen }: {
  notifications: MobileNotification[];
  error?: string;
  onBack: () => void;
  onOpen: (notification: MobileNotification) => void;
}) {
  return (
    <div>
      <Header title="Notifications" onBack={onBack} />
      <div className="space-y-3 p-4">
        {error && <p role="alert" className="rounded-lg bg-critical/10 p-3 text-sm text-critical">{error}</p>}
        {notifications.length === 0 ? <p className="py-10 text-center text-sm text-muted-foreground">No notifications are available.</p> : notifications.map((notification) => (
          <Card key={notification.id} onClick={() => onOpen(notification)} className={!notification.read_at ? "border-primary/50" : ""}>
            <div className="flex items-start justify-between gap-2">
              <p className="text-sm font-semibold">{notification.title}</p>
              {!notification.read_at && <Pill className="bg-primary/10 text-primary">Unread</Pill>}
            </div>
            <p className="mt-1 text-xs text-muted-foreground">{notification.message}</p>
            <p className="mt-2 text-[10px] capitalize text-muted-foreground">{notification.category.replace(/_/g, " ")} · {new Date(notification.created_at).toLocaleString()}</p>
          </Card>
        ))}
      </div>
    </div>
  );
}

/* ---------------- Assistant ---------------- */
type Msg = { role: "user" | "assistant"; text: string; language?: string; sources?: { type: string; description: string }[] };
const SUGGESTIONS = [
  "What is the next expected transaction peak?",
  "Why is transaction volume expected to increase tomorrow?",
  "Which upcoming events may affect payment activity?",
  "Summarize today's active alerts.",
  "Compare the next 24 hours with the usual transaction volume.",
];
function Md({ text }: { text: string }) {
  return <>{text.split("\n").map((line, i) => <p key={i} className="min-h-2">{line.split(/(\*\*[^*]+\*\*)/).map((p, j) => p.startsWith("**") ? <strong key={j}>{p.slice(2, -2)}</strong> : p)}</p>)}</>;
}
function Assistant({ onAsk }: { onAsk: (message: string, conversationId: string | null) => Promise<AssistantChatResponse> }) {
  const [msgs, setMsgs] = useState<Msg[]>([{ role: "assistant", text: "Hello! I'm the SATIM operational assistant. I explain forecasts, alerts and events — I never publish events, approve declarations or change forecasts." }]);
  const [input, setInput] = useState("");
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const [conversationId, setConversationId] = useState<string | null>(null);
  const [restoring, setRestoring] = useState(false);
  useEffect(() => {
    const savedId = localStorage.getItem("tf_mobile_assistant_conversation_id");
    if (!savedId) return;
    setConversationId(savedId);
    setRestoring(true);
    let active = true;
    void loadAssistantConversation(savedId).then((history) => {
      if (active) setMsgs(history.messages.map((message) => ({
        role: message.role,
        text: message.content,
        language: message.language,
        sources: message.sources,
      })));
    }).catch(() => {
      localStorage.removeItem("tf_mobile_assistant_conversation_id");
      if (active) setConversationId(null);
    }).finally(() => {
      if (active) setRestoring(false);
    });
    return () => { active = false; };
  }, []);
  const ask = async (q: string) => {
    const message = q.trim();
    if (!message || loading) return;
    setMsgs((current) => [...current, { role: "user", text: message }]);
    setInput("");
    setError("");
    setLoading(true);
    try {
      const response = await onAsk(message, conversationId);
      setConversationId(response.conversation_id);
      localStorage.setItem("tf_mobile_assistant_conversation_id", response.conversation_id);
      setMsgs((current) => [...current, {
        role: "assistant",
        text: response.answer,
        language: response.language,
        sources: response.sources,
      }]);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Unable to contact the assistant.");
    } finally {
      setLoading(false);
    }
  };
  return (
    <div className="flex min-h-full flex-col">
      <div className="flex items-center justify-between px-4 pt-3">
        <p className="text-xs text-muted-foreground">Arabic · Français · English</p>
        <button className="text-xs font-semibold text-primary" onClick={() => {
          localStorage.removeItem("tf_mobile_assistant_conversation_id");
          setConversationId(null);
          setMsgs([]);
          setError("");
        }}>New conversation</button>
      </div>
      <div className="flex-1 space-y-3 p-4">
        {msgs.map((m, i) => (
          <div key={i} className={`flex ${m.role === "user" ? "justify-end" : ""}`}>
            <div dir={m.language === "ar" ? "rtl" : "auto"} lang={m.language || undefined} className={`max-w-[85%] space-y-1 rounded-2xl px-3.5 py-2.5 text-sm ${m.role === "user" ? "rounded-br-sm bg-primary text-primary-foreground" : "rounded-bl-sm border border-border bg-card"}`}>
              <Md text={m.text} />
              {!!m.sources?.length && <p className="pt-1 text-[10px] text-muted-foreground">Sources: {m.sources.map((source) => source.description).join("; ")}</p>}
            </div>
          </div>
        ))}
        {(loading || restoring) && <p role="status" className="text-sm text-muted-foreground">{restoring ? "Loading conversation…" : "Retrieving authorized data…"}</p>}
        {error && <p role="alert" className="text-sm text-critical">{error}</p>}
        {msgs.length <= 1 && <div className="space-y-2 pt-2">{SUGGESTIONS.map((s) => <button key={s} disabled={loading || restoring} onClick={() => void ask(s)} className="block w-full rounded-xl border border-border bg-card px-3 py-2.5 text-left text-sm hover:border-primary disabled:opacity-50">{s}</button>)}</div>}
      </div>
      <div className="sticky bottom-0 flex gap-2 border-t border-border bg-background p-3">
        <input aria-label="Message" value={input} onChange={(e) => setInput(e.target.value)} onKeyDown={(e) => e.key === "Enter" && void ask(input)} placeholder="Ask about forecasts, alerts, events…" className="flex-1 rounded-full border border-input bg-card px-4 py-2.5 text-sm" />
        <button aria-label="Send" disabled={loading || restoring} onClick={() => void ask(input)} className="grid h-10 w-10 place-items-center rounded-full bg-primary text-primary-foreground disabled:opacity-50"><Send className="h-4 w-4" /></button>
      </div>
    </div>
  );
}

/* ---------------- Details ---------------- */
const Row = ({ k, v }: { k: string; v: ReactNode }) => <div className="flex justify-between gap-4 py-2 text-sm"><span className="text-muted-foreground">{k}</span><span className="text-right font-medium">{v}</span></div>;
function EventDetail({ e, user, onBack, onDecision, onEdit, onDelete, forecastPoints }: { e: Ev; user: User; onBack: () => void; onDecision?: (decision: "approve" | "reject") => void; onEdit?: () => void; onDelete?: () => void; forecastPoints: Point[] }) {
  const pending = e.backendStatus === "pending" || e.backendStatus === "submitted";
  const isFuture = !e.startsAt || new Date(e.startsAt).getTime() >= Date.now();
  const canEdit = e.source !== "dataset" && isFuture && (user.role === "central" || (user.role === "bankAdmin" && e.bankId === user.bankId) || (user.role === "bankUser" && e.createdBy === user.id && pending));
  const canDelete = e.source !== "dataset" && isFuture && (user.role === "central" || (user.role === "bankAdmin" && e.bankId === user.bankId) || (user.role === "bankUser" && e.createdBy === user.id && pending));
  return (
    <div><Header title="Event details" onBack={onBack} />
      <div className="space-y-4 p-4">
        <Card><div className="flex gap-2"><Pill className={impactCls[e.impact]}>{e.impact} impact</Pill><Pill className="bg-muted text-muted-foreground">{e.backendStatus || e.status}</Pill></div>
          <h2 className="mt-2 text-lg font-bold">{e.title}</h2><p className="mt-1 text-sm text-muted-foreground">{e.description}</p></Card>
        <Card className="divide-y divide-border py-2"><Row k="Category" v={e.category} /><Row k="Period" v={e.date} /><Row k="Channels" v={e.channels.join(", ")} /><Row k="Scope" v={e.scope} /><Row k="Responsible org." v={e.org} /></Card>
        {pending && onDecision && <Card><h3 className="font-semibold">Event review</h3><p className="mt-1 text-sm text-muted-foreground">This submission is visible only to authorized reviewers and does not affect forecasts until approved.</p><div className="mt-3 grid grid-cols-2 gap-2"><button onClick={() => onDecision("approve")} className="rounded-lg bg-success py-2 text-sm font-semibold text-white">Approve & publish</button><button onClick={() => onDecision("reject")} className="rounded-lg border border-input py-2 text-sm font-semibold">Reject</button></div></Card>}
        {(canEdit || canDelete) && <Card className="flex gap-2">{canEdit && <button onClick={onEdit} className="flex-1 rounded-lg border border-input py-2 text-sm font-semibold">Edit event</button>}{canDelete && <button onClick={onDelete} className="flex-1 rounded-lg border border-critical/40 py-2 text-sm font-semibold text-critical">Delete event</button>}</Card>}
        <Card><h3 className="font-semibold">Related forecast · +168h</h3>{forecastPoints.length ? <ForecastChart height={170} points={forecastPoints} /> : <p className="py-6 text-center text-sm text-muted-foreground">No forecast data is available for this organization.</p>}<Legend /></Card>
        <Card><h3 className="font-semibold">Suggested actions</h3><ul className="mt-2 list-disc space-y-1 pl-5 text-sm"><li>Confirm monitoring coverage during the event period.</li><li>Check partner banks' readiness for affected channels.</li></ul></Card>
      </div></div>
  );
}
function AlertDetail({ a, onBack, forecastPoints }: { a: Alert; onBack: () => void; forecastPoints: Point[] }) {
  const s = sevStyle[a.severity];
  return (
    <div><Header title="Alert details" onBack={onBack} />
      <div className="space-y-4 p-4">
        <Card className={`border ${s.cls}`}><div className="flex items-center gap-2"><s.icon className="h-5 w-5" /><span className="text-xs font-bold uppercase">{s.label}</span></div>
          <h2 className="mt-2 text-lg font-bold text-foreground">{a.title}</h2><p className="mt-1 text-sm text-foreground/80">{a.description}</p></Card>
        <Card className="divide-y divide-border py-2"><Row k="Horizon" v={a.horizon} /><Row k="Payment channel" v={a.channel || "all"} /><Row k="Estimated volume" v={a.volume} /><Row k="Uncertainty range" v={a.lowerBound == null || a.upperBound == null ? "Unavailable" : `${fmt(Math.round(a.lowerBound))}–${fmt(Math.round(a.upperBound))}`} /><Row k="Alert probability" v={a.alertProbability == null ? "Unavailable" : `${(a.alertProbability * 100).toFixed(1)}% estimate`} /><Row k="Configured capacity" v={a.capacity == null ? "Unavailable" : `${fmt(a.capacity)} txns/hr`} /><Row k="Capacity risk estimate" v={a.capacityRiskEstimate ? "Upper uncertainty bound exceeds configured capacity" : "Not flagged"} /><Row k="Related event" v={a.event ?? "—"} /><Row k="Date" v={a.time} /><Row k="Organization" v={a.org} /></Card>
        <Card><h3 className="font-semibold">Reason</h3><p className="mt-1 text-sm text-muted-foreground">{a.reason}</p></Card>
        <Card><h3 className="font-semibold">Related forecast</h3>{forecastPoints.length ? <ForecastChart height={170} points={forecastPoints} /> : <p className="py-6 text-center text-sm text-muted-foreground">No forecast data is available for this organization.</p>}<Legend /></Card>
        <Card className="bg-accent"><h3 className="flex items-center gap-2 font-semibold"><Activity className="h-4 w-4 text-primary" />Suggested verification</h3><p className="mt-1 text-sm">{a.action}</p></Card>
        <p className="text-center text-[11px] text-muted-foreground">These are model-generated estimates; capacity risk compares the uncertainty upper bound with configured capacity and is not confirmed overload.</p>
      </div></div>
  );
}
function Profile({ user, onBack, onLogout, onManageBanks }: { user: User; onBack: () => void; onLogout: () => void; onManageBanks: () => void }) {
  return (
    <div><Header title="Profile" onBack={onBack} />
      <div className="space-y-4 p-4">
        <Card className="text-center"><div className="mx-auto grid h-16 w-16 place-items-center rounded-full bg-primary text-xl font-bold text-primary-foreground">{user.name.split(" ").map((p) => p[0]).join("")}</div>
          <h2 className="mt-2 font-bold">{user.name}</h2><p className="text-sm text-muted-foreground">{user.email}</p></Card>
        <Card className="divide-y divide-border py-2"><Row k="Organization" v={user.org} /><Row k="Role" v={ROLE_LABEL[user.role]} /><Row k="Timezone" v="Africa/Algiers (UTC+01:00)" /><Row k="Notifications" v="Critical & warning" /></Card>
        <Card><h3 className="font-semibold">Permissions</h3><ul className="mt-2 space-y-1 text-sm text-muted-foreground">
          {user.role === "central" && <><li>• Consolidated and authorized bank-level data</li><li>• Validate event declarations</li><li>• Platform settings</li></>}
          {user.role === "bankAdmin" && <><li>• {user.org} forecasts only</li><li>• Manage {user.org} users</li><li>• Declare and track events</li></>}
          {user.role === "bankUser" && <><li>• {user.org} information only</li><li>• Declare events and track validation</li><li>• Receive relevant alerts</li></>}
        </ul></Card>
        {user.role === "central" && <button onClick={onManageBanks} className="w-full rounded-xl border border-input py-3 font-semibold">Manage banks</button>}
        <button onClick={onLogout} className="flex w-full items-center justify-center gap-2 rounded-xl border border-critical/40 py-3 font-semibold text-critical"><LogOut className="h-4 w-4" />Log out</button>
      </div></div>
  );
}

function BankManagement({ banks, onBack, onChanged }: { banks: MobileBank[]; onBack: () => void; onChanged: () => Promise<void> }) {
  const [editing, setEditing] = useState<MobileBank | null>(null);
  const [name, setName] = useState("");
  const [code, setCode] = useState("");
  const [details, setDetails] = useState("{}");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const reset = () => { setEditing(null); setName(""); setCode(""); setDetails("{}"); setError(""); };
  const edit = (bank: MobileBank) => { setEditing(bank); setName(bank.name); setCode(bank.code); setDetails(JSON.stringify(bank.details, null, 2)); setError(""); };
  const save = async () => {
    let parsedDetails: unknown;
    try {
      parsedDetails = JSON.parse(details);
      if (!parsedDetails || Array.isArray(parsedDetails) || typeof parsedDetails !== "object") throw new Error("Details must be a JSON object.");
    } catch (e) { setError(e instanceof Error ? e.message : "Details must be valid JSON."); return; }
    setBusy(true); setError("");
    try {
      const input = { name, code, details: parsedDetails as Record<string, unknown> };
      if (editing) await updateBank(editing.id, input);
      else await createBank(input);
      await onChanged();
      reset();
    } catch (e) { setError(e instanceof Error ? e.message : "Unable to save bank."); }
    finally { setBusy(false); }
  };
  const remove = async (bank: MobileBank) => {
    if (!window.confirm(`Delete ${bank.name}? This action cannot be undone.`)) return;
    setBusy(true); setError("");
    try { await deleteBank(bank.id); await onChanged(); if (editing?.id === bank.id) reset(); }
    catch (e) { setError(e instanceof Error ? e.message : "Unable to delete bank."); }
    finally { setBusy(false); }
  };
  return (
    <div><Header title="Manage banks" onBack={onBack} />
      <div className="space-y-4 p-4">
        {error && <p role="alert" className="rounded-lg bg-critical/10 p-3 text-sm text-critical">{error}</p>}
        <Card><h2 className="font-semibold">{editing ? "Edit bank" : "Add bank"}</h2>
          <div className="mt-3 space-y-2">
            <input aria-label="Bank name" value={name} onChange={(e) => setName(e.target.value)} placeholder="Bank name" className="w-full rounded-lg border border-input bg-background px-3 py-2 text-sm" />
            <input aria-label="Bank code" value={code} onChange={(e) => setCode(e.target.value)} placeholder="Unique code" className="w-full rounded-lg border border-input bg-background px-3 py-2 text-sm" />
            <textarea aria-label="Bank details JSON" value={details} onChange={(e) => setDetails(e.target.value)} rows={4} className="w-full rounded-lg border border-input bg-background px-3 py-2 font-mono text-xs" />
            <div className="flex gap-2"><button disabled={busy || !name.trim() || !code.trim()} onClick={() => void save()} className="flex-1 rounded-lg bg-primary py-2 text-sm font-semibold text-primary-foreground disabled:opacity-50">{busy ? "Saving…" : editing ? "Save changes" : "Create bank"}</button>{editing && <button disabled={busy} onClick={reset} className="rounded-lg border border-input px-3 text-sm">Cancel</button>}</div>
          </div>
        </Card>
        {banks.map((bank) => <Card key={bank.id} className="flex items-center justify-between gap-3"><div className="min-w-0"><p className="truncate font-semibold">{bank.name}</p><p className="text-xs text-muted-foreground">{bank.code}</p></div><div className="flex shrink-0 gap-2"><button disabled={busy} onClick={() => edit(bank)} className="rounded-lg border border-input px-3 py-2 text-xs font-semibold">Edit</button><button disabled={busy} onClick={() => void remove(bank)} className="rounded-lg border border-critical/40 px-3 py-2 text-xs font-semibold text-critical">Delete</button></div></Card>)}
      </div>
    </div>
  );
}

/* ---------------- Shell ---------------- */
const TABS: { id: Tab; label: string; icon: typeof Info }[] = [
  { id: "overview", label: "Overview", icon: LayoutGrid }, { id: "forecasts", label: "Forecasts", icon: TrendingUp },
  { id: "events", label: "Events", icon: CalendarDays }, { id: "alerts", label: "Alerts", icon: Bell }, { id: "assistant", label: "Assistant", icon: Sparkles },
];
export function SatimApp() {
  const [user, setUser] = useState<User | null>(null);
  const [data, setData] = useState<MobileData | null>(null);
  const [loadError, setLoadError] = useState("");
  const [refreshing, setRefreshing] = useState(false);
  const [loadingExtendedForecasts, setLoadingExtendedForecasts] = useState(false);
  const [tab, setTab] = useState<Tab>("overview");
  const [forecastHorizon, setForecastHorizon] = useState<Horizon>("24h");
  const [view, setView] = useState<View>({ kind: "tab" });
  const [selectedBankId, setSelectedBankId] = useState<number | null>(null);
  useEffect(() => {
    let live = true;
    void restoreSession().then((restoredUser) => {
      if (!live) return;
      if (restoredUser?.bankId != null) setSelectedBankId(restoredUser.bankId);
      setUser(restoredUser);
    });
    return () => { live = false; };
  }, []);
  useEffect(() => {
    if (!user) return;
    let live = true;
    const refresh = async () => { setRefreshing(true); try { const result = await loadMobileData(selectedBankId ?? undefined); if (live) { setData(result); setLoadError(""); } } catch (e) { if (live) setLoadError(e instanceof Error ? e.message : "Unable to load supervision data."); } finally { if (live) setRefreshing(false); } };
    void refresh(); const timer = window.setInterval(() => void refresh(), 300_000);
    return () => { live = false; window.clearInterval(timer); };
  }, [user, selectedBankId]);
  const loadedBankId = data?.selectedBankId;
  const activeBankId = selectedBankId ?? loadedBankId ?? user?.bankId ?? null;
  const activeForecastHorizon: Horizon | null = tab === "forecasts"
    ? forecastHorizon
    : view.kind === "event"
      ? "168h"
      : view.kind === "alert"
        ? view.alert.horizon === "+1h" ? "1h" : view.alert.horizon === "+24h" ? "24h" : view.alert.horizon === "+720h" ? "720h" : "168h"
        : null;
  const activeForecastCount = activeForecastHorizon ? data?.forecasts[activeForecastHorizon].length ?? 0 : 0;
  useEffect(() => {
    if (!user || loadedBankId == null || !activeForecastHorizon
      || (activeForecastHorizon !== "168h" && activeForecastHorizon !== "720h")
      || activeForecastCount > 0) return;
    let live = true;
    setLoadingExtendedForecasts(true);
    void loadForecastHorizon(activeForecastHorizon, loadedBankId)
      .then((forecast) => {
        if (live) setData((current) => current && current.selectedBankId === loadedBankId
          ? { ...current, forecasts: { ...current.forecasts, [activeForecastHorizon]: forecast } }
          : current);
      })
      .catch((e) => {
        if (live) setLoadError(e instanceof Error ? e.message : "Unable to load extended forecasts.");
      })
      .finally(() => {
        if (live) setLoadingExtendedForecasts(false);
      });
    return () => { live = false; };
  }, [user, loadedBankId, activeForecastHorizon, activeForecastCount]);
  useEffect(() => {
    if (!user) return;
    let live = true;
    const refreshNotifications = async () => {
      try {
        const notifications = await api<MobileNotification[]>("/notifications");
        if (live) setData((current) => current ? { ...current, notifications } : current);
      } catch (e) {
        if (live) setLoadError(e instanceof Error ? e.message : "Unable to load event notifications.");
      }
    };
    void refreshNotifications();
    const timer = window.setInterval(() => void refreshNotifications(), 15_000);
    return () => { live = false; window.clearInterval(timer); };
  }, [user]);
  if (!user) return <Frame><Login onLogin={(u) => { if (u.bankId != null) setSelectedBankId(u.bankId); setUser(u); setTab("overview"); setView({ kind: "tab" }); }} /></Frame>;
  // Banks see only their own and national events/alerts.
  const events = data?.events ?? [];
  const alerts = data?.alerts ?? [];
  const pendingCount = user.role === "bankUser" ? 0 : Math.max(
    events.filter((event) => event.backendStatus === "pending" || event.backendStatus === "submitted").length,
    data?.notifications.filter((notification) => notification.category === "event_review" && !notification.read_at).length ?? 0,
  );
  const unreadNotificationCount = data?.notifications.filter((notification) => !notification.read_at).length ?? 0;
  const availableChannels = Array.isArray(data?.dashboard.channel_mix)
    ? (data.dashboard.channel_mix as { name?: unknown }[]).map((channel) => String(channel.name || "")).filter(Boolean)
    : [];
  const forecastPoints = (horizon: Horizon): Point[] => (data?.forecasts[horizon] ?? []).map((point) => ({
    t: new Intl.DateTimeFormat("en-GB", { timeZone: "Africa/Algiers", day: "2-digit", hour: "2-digit", minute: "2-digit" }).format(new Date(point.timestamp)),
    forecast: point.predicted_volume,
    low: point.lower_bound,
    high: point.upper_bound,
  }));
  const submissions: Submission[] = events.filter((event) => event.createdBy === user.id).map((event) => ({
    id: event.id,
    title: event.title,
    category: event.category,
    status: event.backendStatus === "approved" ? "approved" : event.backendStatus === "rejected" ? "rejected" : "pending",
    description: event.description,
    start: event.startsAt ? algiersDateTimeInput(new Date(event.startsAt)) : defaultStart,
    end: event.endsAt ? algiersDateTimeInput(new Date(event.endsAt)) : defaultStart,
    channels: event.channels,
    scope: event.scope,
    impact: event.impact,
    visibility: event.visibility || "published",
  }));
  const back = () => setView({ kind: "tab" });
  const openEvent = (ev: Ev) => setView({ kind: "event", ev });
  const openAlert = (alert: Alert) => setView({ kind: "alert", alert });
  const openNotification = async (notification: MobileNotification) => {
    try {
      if (!notification.read_at) {
        await api(`/notifications/${notification.id}/read`, { method: "POST" });
        setData((current) => current ? {
          ...current,
          notifications: current.notifications.map((item) => item.id === notification.id
            ? { ...item, read_at: new Date().toISOString() }
            : item),
        } : current);
      }
    } catch (e) {
      setLoadError(e instanceof Error ? e.message : "Unable to update notification status.");
      return;
    }
    if (notification.resource_type === "event") {
      const event = events.find((item) => item.id === notification.resource_id);
      if (event) setView({ kind: "event", ev: event });
      else { setTab("events"); setView({ kind: "tab" }); }
    } else if (notification.resource_type === "alert") {
      const alert = alerts.find((item) => item.id === notification.resource_id);
      if (alert) setView({ kind: "alert", alert });
      else { setTab("alerts"); setView({ kind: "tab" }); }
    } else {
      setView({ kind: "tab" });
    }
  };
  let body: ReactNode;
  if (view.kind === "declare") body = <Declare user={user} categories={data?.categories ?? []} channels={availableChannels} {...(view.draft ? { initial: view.draft } : {})} {...(view.eventId ? { eventId: view.eventId } : {})} onBack={back} submissions={submissions} onSubmit={async (draft, eventId) => {
    const startsAt = algiersDateTime(draft.start), endsAt = algiersDateTime(draft.end);
    if (startsAt.getTime() < Date.now()) throw new Error("Events must start in the future.");
    if (endsAt <= startsAt) throw new Error("Event end date and time must be later than its start date and time.");
    const input = { title: draft.title, category: draft.category, description: draft.description, starts_at: draft.start, ends_at: draft.end, channels: draft.channels, scope: draft.scope, impact_level: draft.impact, expected_uplift_pct: 0, visibility: draft.visibility };
    if (eventId) await updateEvent(eventId, input);
    else await createEvent(input);
    setData(await loadMobileData(activeBankId ?? undefined));
  }} />;
  else if (view.kind === "event") body = <EventDetail e={view.ev} user={user} onBack={back} forecastPoints={forecastPoints("168h")}
    {...(user.role !== "bankUser" ? { onDecision: async (decision: "approve" | "reject") => { await decideEvent(view.ev.id, decision); setData(await loadMobileData(activeBankId ?? undefined)); back(); } } : {})}
    {...(view.ev.source !== "dataset" ? { onEdit: () => setView({ kind: "declare", eventId: view.ev.id, draft: {
      title: view.ev.title, category: view.ev.category, description: view.ev.description, start: view.ev.startsAt ? algiersDateTimeInput(new Date(view.ev.startsAt)) : defaultStart,
      end: view.ev.endsAt ? algiersDateTimeInput(new Date(view.ev.endsAt)) : emptyDraft.end, channels: view.ev.channels, scope: view.ev.scope, impact: view.ev.impact, visibility: view.ev.visibility || "published",
    } }) } : {})}
    {...(view.ev.source !== "dataset" ? { onDelete: async () => {
      if (!window.confirm("Delete this event? This action cannot be undone.")) return;
      await deleteEvent(view.ev.id);
      setData(await loadMobileData(activeBankId ?? undefined));
      back();
    } } : {})} />;
  else if (view.kind === "alert") body = <AlertDetail a={view.alert} onBack={back} forecastPoints={forecastPoints(view.alert.horizon === "+1h" ? "1h" : view.alert.horizon === "+24h" ? "24h" : view.alert.horizon === "+720h" ? "720h" : "168h")} />;
  else if (view.kind === "notifications") body = <NotificationCenter notifications={data?.notifications ?? []} error={loadError} onBack={back} onOpen={(notification) => void openNotification(notification)} />;
  else if (view.kind === "profile") body = <Profile user={user} onBack={back} onManageBanks={() => setView({ kind: "banks" })} onLogout={() => { void backendLogout(); setData(null); setUser(null); }} />;
  else if (view.kind === "banks") body = <BankManagement banks={data?.banks ?? []} onBack={() => setView({ kind: "profile" })} onChanged={async () => {
    const updated = await loadMobileData();
    setData(updated);
    setSelectedBankId(updated.selectedBankId);
  }} />;
  else body = (
    <>
      <div className="sticky top-0 z-10 flex items-center justify-between border-b border-border bg-background/95 px-4 py-3 backdrop-blur">
        {tab === "overview" ? <Logo small /> : <h1 className="text-lg font-bold">{TABS.find((t) => t.id === tab)?.label}</h1>}
        <div className="flex items-center gap-1">
          <button aria-label="Notifications" onClick={() => setView({ kind: "notifications" })} className="relative rounded-full p-2 hover:bg-muted"><Bell className="h-5 w-5" />{unreadNotificationCount > 0 && <span className="absolute -right-1 -top-1 rounded-full bg-primary px-1 text-[9px] text-primary-foreground">{unreadNotificationCount}</span>}</button>
          <button aria-label="Profile" onClick={() => setView({ kind: "profile" })} className="grid h-9 w-9 place-items-center rounded-full bg-accent text-primary"><UserIcon className="h-4 w-4" /></button>
        </div>
      </div>
      <div className="px-4 pt-2 text-xs text-muted-foreground">{refreshing ? "Syncing…" : "Synced with Transaction Forecast"}{loadError && <span className="block text-critical">{loadError}</span>}</div>
      {!data && <p className="p-6 text-sm text-muted-foreground" role={loadError ? "alert" : "status"}>{loadError || (refreshing ? "Loading dashboard data…" : "Dashboard data is not available.")}</p>}
      {tab === "overview" && data && <Overview user={user} data={data} banks={data.banks} selectedBankId={activeBankId} setSelectedBankId={setSelectedBankId} go={setView} openEvent={openEvent} openAlert={openAlert} setTab={setTab} alerts={alerts} events={events} />}
      {tab === "forecasts" && (data ? <Forecasts user={user} data={data} horizon={forecastHorizon} setHorizon={setForecastHorizon} loadingForecastHorizon={loadingExtendedForecasts ? activeForecastHorizon : null} /> : <p className="p-6 text-sm text-muted-foreground">{loadError || "Loading forecasts…"}</p>)}
      {tab === "events" && <Events go={setView} openEvent={openEvent} events={events} />}
      {tab === "alerts" && <Alerts openAlert={openAlert} alerts={alerts} />}
      {tab === "assistant" && <Assistant onAsk={(message, conversationId) => askCopilot(
        message,
        activeBankId,
        conversationId,
        {
          page: "assistant",
          selected_period: "forecast horizons +1h, +24h, +168h, +720h",
          chart_title: "Hourly historical and predicted transaction volume",
          metric: "transaction count per hour",
        },
      )} />}
    </>
  );
  return (
    <Frame nav={view.kind === "tab" ? (
      <nav className="grid grid-cols-5 border-t border-border bg-card pb-2 pt-1.5">
        {TABS.map((t) => (
          <button key={t.id} onClick={() => setTab(t.id)} className={`flex flex-col items-center gap-0.5 py-1 text-[10px] font-semibold ${tab === t.id ? "text-primary" : "text-muted-foreground"}`}>
            <span className="relative"><t.icon className="h-5 w-5" />{t.id === "alerts" && alerts.filter((a) => !a.status || a.status === "open").length > 0 && <span className="absolute -right-2 -top-1 rounded-full bg-primary px-1 text-[9px] text-primary-foreground">{alerts.filter((a) => !a.status || a.status === "open").length}</span>}</span>{t.label}
          </button>
        ))}
      </nav>) : undefined}>{body}</Frame>
  );
}
function Frame({ children, nav }: { children: ReactNode; nav?: ReactNode }) {
  const [clock, setClock] = useState("--:--");
  useEffect(() => {
    const updateClock = () => setClock(new Intl.DateTimeFormat("en-GB", { timeZone: "Africa/Algiers", hour: "2-digit", minute: "2-digit" }).format(new Date()));
    updateClock();
    const timer = window.setInterval(updateClock, 60_000);
    return () => window.clearInterval(timer);
  }, []);
  return (
    <div className="flex min-h-screen items-center justify-center bg-backdrop sm:p-6">
      <div className="relative flex h-screen w-full flex-col overflow-hidden bg-background sm:h-[860px] sm:max-w-[400px] sm:rounded-[2.5rem] sm:border-8 sm:border-foreground sm:shadow-2xl">
        <div className="flex items-center justify-between bg-background px-6 pt-2 text-[11px] font-semibold"><span>{clock}</span><Clock className="h-3 w-3 opacity-0" /><span>UTC+1</span></div>
        <div className="flex-1 overflow-y-auto">{children}</div>
        {nav}
      </div>
    </div>
  );
}
