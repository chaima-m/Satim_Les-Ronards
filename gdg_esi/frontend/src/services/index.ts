import { api } from './api'
import { useAppStore } from '../store/useAppStore'
export const authService = { async login(email: string, password: string) { return api<any>('/auth/login', { method: 'POST', body: JSON.stringify({ email, password }) }) } }
export const dashboardService = {
  async get(includeForecast = true) {
    return api<any>(`/dashboard${includeForecast ? '' : '?include_forecast=false'}`)
  },
  async history(limit = 168, channel?: string, txType?: string): Promise<any[]> {
    const q = new URLSearchParams({ limit: String(limit) })
    if (channel) q.set('channel', channel)
    if (txType) q.set('tx_type', txType)
    return api<any[]>(`/forecasts/history?${q}`)
  },
}
export const forecastService = {
  async get(horizon = 24, channel?: string, txType?: string) {
    const q = new URLSearchParams({ horizon_hours: String(horizon) })
    if (channel) q.set('channel', channel)
    if (txType) q.set('tx_type', txType)
    return api<any>(`/forecasts?${q}`)
  },
}
export const scenarioService = {
  async simulate(input: { uplift_pct: number; horizon_hours: number; name: string }) {
    const bank = localStorage.getItem('tf_bank_id')
    return api<any>('/scenarios', { method: 'POST', body: JSON.stringify({
      ...input, ...(bank ? { bank_id: Number(bank) } : {}),
      starts_at: new Date().toISOString(),
      ends_at: new Date(Date.now() + input.horizon_hours * 3600000).toISOString(),
    }) })
  },
}
export const eventService = {
  async list() { return api<any[]>('/events') },
  async create(input: any) {
    const bank = localStorage.getItem('tf_bank_id')
    const isCentral = useAppStore.getState().role === 'Central Administrator'
    return api<any>('/events', { method: 'POST', body: JSON.stringify({
      ...input, ...(input.bank_id == null && bank && !isCentral ? { bank_id: Number(bank) } : {}),
    }) })
  },
  async update(id: number, input: any) { return api<any>(`/events/${id}`, { method: 'PATCH', body: JSON.stringify(input) }) },
  async decide(id: number, decision: 'approve' | 'reject') { return api<any>(`/events/${id}/${decision}`, { method: 'POST' }) },
  async remove(id: number) { return api<void>(`/events/${id}`, { method: 'DELETE' }) },
}
export const eventCategoryService = { async list() { return api<{ name: string; label: string; active: boolean }[]>('/event-categories') } }
export const anomalyService = { async list() { return api<any>('/anomalies') } }
export const infrastructureService = { async get() { return api<any>('/infrastructure') } }
export const alertService = {
  async list() { return api<any[]>('/alerts') },
  async generate(horizon = 24) {
    const bank = localStorage.getItem('tf_bank_id')
    return api<any[]>(`/alerts/generate?horizon_hours=${horizon}${bank ? `&bank_id=${encodeURIComponent(bank)}` : ''}`, { method: 'POST' })
  },
  async action(id: number, action: string) { return api(`/alerts/${id}/${action}`, { method: 'POST' }) },
}
export const alertRuleService = {
  async list() { return api<any[]>('/alert-rules') },
  async create(input: any) {
    const bank = localStorage.getItem('tf_bank_id')
    return api<any>('/alert-rules', { method: 'POST', body: JSON.stringify({ ...input, ...(bank ? { bank_id: Number(bank) } : {}) }) })
  },
}
export const copilotService = {
  async ask(
    message: string,
    conversationId: string | null,
    context: {
      page?: string
      selected_period?: string
      selected_channel?: string
      chart_title?: string
      metric?: string
    } = {},
  ) {
    const bank = Number(localStorage.getItem('tf_bank_id'))
    return api<{ conversation_id: string; answer: string; language: string; sources: { type: string; description: string }[]; provider: string }>(
      '/assistant/chat',
      {
        method: 'POST',
        body: JSON.stringify({
          message,
          ...(conversationId ? { conversation_id: conversationId } : {}),
          source: 'web',
          context: {
            ...context,
            ...(Number.isInteger(bank) && bank > 0 ? { selected_bank_id: bank } : {}),
          },
        }),
      },
    )
  },
  async history(conversationId: string) {
    return api<{
      conversation_id: string
      messages: { role: 'user' | 'assistant'; content: string; sources: { type: string; description: string }[] }[]
    }>(`/assistant/conversations/${encodeURIComponent(conversationId)}`)
  },
}
export const bankService = {
  async list() { return api<any[]>('/banks') },
  async update(id: number, input: any) { return api<any>(`/banks/${id}`, { method: 'PATCH', body: JSON.stringify(input) }) },
  async remove(id: number) { return api<void>(`/banks/${id}`, { method: 'DELETE' }) },
}
export const reportService = { exportCsv(rows: object[], filename = 'transaction-report.csv') { const keys = Object.keys(rows[0] || {}); const csv = [keys.join(','), ...rows.map(row => keys.map(k => JSON.stringify((row as any)[k] ?? '')).join(','))].join('\n'); const link = document.createElement('a'); link.href = URL.createObjectURL(new Blob([csv], { type: 'text/csv' })); link.download = filename; link.click(); URL.revokeObjectURL(link.href) } }
