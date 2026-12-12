import { useEffect, useMemo, useState } from 'react'
import { motion } from 'framer-motion'
import { AlertTriangle, ArrowRight, CalendarDays, CreditCard, Landmark, RefreshCw, TrendingUp } from 'lucide-react'
import { useNavigate } from 'react-router-dom'
import { ForecastChart } from '../components/ui/Charts'
import { dashboardService, eventService, alertService, bankService } from '../services'
import { useAppStore } from '../store/useAppStore'

type Point = { timestamp: string; predicted_volume?: number; baseline_volume?: number; lower_bound?: number; upper_bound?: number; volume?: number }
const fmt = (value: number) => new Intl.NumberFormat('en', { notation: 'compact', maximumFractionDigits: 1 }).format(value)
const hourLabel = (value: string) => new Intl.DateTimeFormat('en-GB', { timeZone: 'Africa/Algiers', day: '2-digit', month: 'short', hour: '2-digit', minute: '2-digit', hour12: false }).format(new Date(value))

export default function Dashboard() {
  const navigate = useNavigate(), user = useAppStore(s => s.user), selectedBank = useAppStore(s => s.bank)
  const [summary, setSummary] = useState<any>(null), [history, setHistory] = useState<Point[]>([]), [events, setEvents] = useState<any[]>([]), [alerts, setAlerts] = useState<any[]>([]), [banks, setBanks] = useState<any[]>([])
  const [error, setError] = useState(''), [loading, setLoading] = useState(true), [refresh, setRefresh] = useState(false)
  const load = async () => {
    setError(''); setLoading(true)
    const results = await Promise.allSettled([
      dashboardService.get(), dashboardService.history(168), eventService.list(), alertService.list(), bankService.list(),
    ])
    const [dashboard, historical, calendar, alertData, bankData] = results
    if (dashboard.status === 'fulfilled') setSummary(dashboard.value)
    if (historical.status === 'fulfilled') setHistory(historical.value)
    if (calendar.status === 'fulfilled') setEvents(calendar.value)
    if (alertData.status === 'fulfilled') setAlerts(alertData.value)
    if (bankData.status === 'fulfilled') setBanks(bankData.value)
    const failures = results.filter((result): result is PromiseRejectedResult => result.status === 'rejected')
    if (failures.length) {
      const message = failures.map(result => result.reason instanceof Error ? result.reason.message : 'Request failed').join('; ')
      setError(`Some dashboard data could not be loaded: ${message}`)
    }
    setLoading(false); setRefresh(false)
  }
  useEffect(() => { void load() }, [selectedBank])

  const points = useMemo(() => {
    const actual = [...history].sort((a,b) => new Date(a.timestamp).getTime() - new Date(b.timestamp).getTime()).slice(-24)
    const predicted: Point[] = summary?.forecast || []
    return [...actual.map(x => ({ label: hourLabel(x.timestamp), actual: x.volume })),
      ...predicted.slice(0,24).map(x => ({ label: hourLabel(x.timestamp), forecast: x.predicted_volume,
        lower: x.lower_bound, upper: x.upper_bound }))]
  }, [history, summary])
  const forecastTotal = (summary?.forecast || []).reduce((sum: number, p: Point) => sum + (p.predicted_volume || 0), 0)
  const peak = [...(summary?.forecast || [])].sort((a: Point,b: Point) => (b.predicted_volume || 0) - (a.predicted_volume || 0))[0]
  const activeAlerts = alerts.filter(a => !['resolved','dismissed'].includes(String(a.status).toLowerCase()))
  const upcoming = events.filter(e => new Date(e.ends_at) >= new Date() && ['approved','confirmed','estimated','submitted'].includes(String(e.status).toLowerCase())).slice(0,4)
  const channels = summary?.channel_mix || []
  const metrics = [
    { title: 'Historical transactions', value: fmt(summary?.transaction_volume || 0), note: 'Observed training history', icon: CreditCard },
    { title: 'Forecast · next 24 hours', value: fmt(forecastTotal), note: summary?.forecast?.[0]?.model || 'Selected forecasting model', icon: TrendingUp },
    { title: 'Expected volume peak', value: peak ? fmt(peak.predicted_volume || 0) : '—', note: peak ? `${hourLabel(peak.timestamp)} · transactions` : 'Forecast unavailable', icon: CalendarDays },
    { title: 'Active alerts', value: String(activeAlerts.length), note: 'Generated forecast and monitoring alerts', icon: AlertTriangle },
  ]

  return <motion.div className="page-content" initial={{ opacity: 0, y: 8 }} animate={{ opacity: 1, y: 0 }} transition={{ duration: .25 }}>
    <div className="page-heading dashboard-heading"><div><div className="page-kicker">OPERATIONS OVERVIEW</div><h1>Welcome, {user}</h1><p>Historical volumes, data-based forecasts, approved events, and monitoring signals.</p></div><div className="heading-actions"><button className="outline-button" disabled={loading} onClick={() => { setRefresh(true); void load() }}><RefreshCw size={15} className={refresh ? 'spin' : ''}/> Refresh data</button><button className="primary-button" onClick={() => navigate('/events')}><CalendarDays size={15}/> Declare event</button></div></div>
    {error && <div className="notice-card amber-note" role="alert"><AlertTriangle size={16}/><span>Backend data could not be loaded: {error}</span><button className="link-button" onClick={() => void load()}>Retry</button></div>}
    {summary?.data_notice && <div className="notice-card"><span>{summary.data_notice}</span></div>}
    <div className="kpi-grid">{metrics.map((item,i) => <motion.div className="kpi-card" key={item.title} initial={{ opacity: 0, y: 8 }} animate={{ opacity: 1, y: 0 }} transition={{ delay: i*.04 }}><div className="kpi-top"><span>{item.title}</span><item.icon size={17}/></div><div className="kpi-value-row"><b>{loading ? '—' : item.value}</b></div><div className="kpi-footer"><span>{item.note}</span></div></motion.div>)}</div>
    <section className="panel forecast-panel"><div className="panel-header"><div><div className="section-eyebrow">OBSERVED HISTORY & FORECAST</div><h2>Transaction volume</h2><p className="panel-subtitle">Hourly bank totals in Africa/Algiers time</p></div><div className="heading-actions"><button className="link-button" onClick={() => navigate('/copilot', { state: { assistantContext: { page: 'dashboard', chart_title: 'Historical and predicted transaction volume', metric: 'hourly transaction count' } } })}>Explain this chart <ArrowRight size={14}/></button><button className="link-button" onClick={() => navigate('/forecasting')}>Forecast details <ArrowRight size={14}/></button></div></div><div className="chart-legend"><span><i className="legend-line actual"/> Actual</span><span><i className="legend-line forecast"/> Forecast</span><span><i className="legend-band"/> Model uncertainty range</span></div>{loading ? <div className="empty-state">Loading authorized transaction history…</div> : points.length ? <ForecastChart data={points} height={310}/> : <div className="empty-state">No transaction observations are available for this bank selection.</div>}<div className="chart-foot"><span>Training data ends on 31 Oct 2026. The frozen model replays the next 720 hours into November; actual November transactions are not included.</span></div></section>
    <div className="dashboard-lower-grid"><section className="panel channel-panel"><div className="panel-header compact-head"><div><div className="section-eyebrow">PAYMENT MIX</div><h2>Transactions by channel</h2></div></div><div className="insight-list">{channels.map((c:any) => <div key={c.name}><span className="insight-square grey-soft">{c.name.slice(0,2)}</span><div><b>{c.name}</b><small>{fmt(c.transactions)} transactions</small></div><b>{c.share_pct}%</b></div>)}{!channels.length && <div className="empty-state">Channel breakdown is unavailable.</div>}</div></section>
      <section className="panel events-panel"><div className="panel-header compact-head"><div><div className="section-eyebrow">WHAT’S AHEAD</div><h2>Upcoming events</h2></div><button className="link-button" onClick={() => navigate('/calendar')}>Calendar <ArrowRight size={14}/></button></div><div className="event-list">{upcoming.map((e:any) => <div className="event-row" key={e.id}><div className="event-date"><b>{new Date(e.starts_at).toLocaleDateString('en-GB',{timeZone:'Africa/Algiers',day:'2-digit'})}</b><small>{new Date(e.starts_at).toLocaleDateString('en-GB',{timeZone:'Africa/Algiers',month:'short'}).toUpperCase()}</small></div><div className="event-details"><b>{e.title}</b><small>{e.category} · {e.status}</small></div><span className="impact-tag">{e.impact_level || '—'}</span></div>)}{!upcoming.length && <div className="empty-state">No eligible events are approaching.</div>}</div></section>
      <section className="panel alerts-panel"><div className="panel-header compact-head"><div><div className="section-eyebrow">NEEDS ATTENTION</div><h2>Active alerts</h2></div><button className="link-button" onClick={() => navigate('/alerts')}>Monitoring <ArrowRight size={14}/></button></div><div className="recent-alerts">{activeAlerts.slice(0,5).map((a:any) => <div className="recent-alert" key={a.id}><span className={`severity-dot ${String(a.severity).toLowerCase()}`}/><div><b>{a.title}</b><small>{a.created_at ? hourLabel(a.created_at) : a.status} · {a.severity}</small></div><ArrowRight size={14}/></div>)}{!activeAlerts.length && <div className="empty-state">There are no active alerts for this scope.</div>}</div></section>
      <section className="panel bank-panel"><div className="panel-header compact-head"><div><div className="section-eyebrow">AUTHORIZED SCOPE</div><h2>{selectedBank === 'All banks' ? 'Network banks' : 'Bank capacity'}</h2></div><button className="icon-button" onClick={() => navigate('/banks')}><ArrowRight size={16}/></button></div><div className="insight-list">{banks.filter((b:any) => selectedBank === 'All banks' || String(b.id) === selectedBank).map((b:any) => <div key={b.id}><span className="insight-square grey-soft" aria-hidden="true"><Landmark size={16}/></span><div><b>{b.name}</b><small>Configured total capacity</small></div><b>{Number(b.capacity_tx_per_hour || 0).toLocaleString()} tx/h</b></div>)}</div></section></div>
  </motion.div>
}
