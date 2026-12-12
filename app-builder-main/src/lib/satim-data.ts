export type Role = "central" | "bankAdmin" | "bankUser";
export type User = { id?: number; bankId?: number | null; name: string; email: string; org: string; role: Role };
export const ROLE_LABEL: Record<Role, string> = {
  central: "Central Administrator",
  bankAdmin: "Bank Administrator",
  bankUser: "Bank User",
};

export type Horizon = "1h" | "24h" | "168h" | "720h";
export type Point = { t: string; observed?: number; forecast?: number; low?: number; high?: number };
export type Impact = "low" | "medium" | "high";
export type Ev = {
  id: string;
  title: string;
  category: string;
  date: string;
  day: number;
  end?: string;
  status: "confirmed" | "estimated" | "proposed";
  backendStatus?: string;
  impact: Impact;
  channels: string[];
  scope: string;
  description: string;
  org: string;
  bankId?: number | null;
  createdBy?: number | null;
  visibility?: string;
  source?: string;
  startsAt?: string;
  endsAt?: string;
};
export type Severity = "critical" | "warning" | "info";
export type Alert = {
  id: string;
  severity: Severity;
  title: string;
  description: string;
  horizon: string;
  volume: string;
  reason: string;
  event?: string;
  action: string;
  time: string;
  org: string;
  status?: string;
  channel?: string;
  alertProbability?: number;
  lowerBound?: number;
  upperBound?: number;
  capacity?: number;
  capacityRiskEstimate?: boolean;
};
export const fmt = (n: number) => n.toLocaleString("fr-DZ").replace(/\u202f/g, " ");
