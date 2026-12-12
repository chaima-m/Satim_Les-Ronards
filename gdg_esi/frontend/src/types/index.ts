export type DemoRole = string
export type Severity = 'Critical' | 'High' | 'Medium' | 'Low'
export interface ForecastPoint { label: string; actual?: number; baseline?: number; forecast?: number; lower?: number; upper?: number; bankA?: number; bankB?: number }
export interface AlertItem { id: number; title: string; category: string; severity: Severity; status: 'Open' | 'Acknowledged' | 'Resolved'; time: string; explanation: string; bank: string }
export interface EventItem { id: number; name: string; category: string; date: string; impact: number; status: 'Approved' | 'Pending' | 'Draft' | 'Rejected'; bank: string; channel: string; description: string }
