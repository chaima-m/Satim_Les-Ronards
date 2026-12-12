import { useEffect, useState } from 'react'
import { Check, Send, Sparkles, X } from 'lucide-react'
import { useAppStore } from '../store/useAppStore'
import { api } from '../services/api'

function Panel({ children }: { children: React.ReactNode }) { return <section className="panel">{children}</section> }

export default function EventIntelligence() {
  const bank = useAppStore(s => s.bank), central = useAppStore(s => s.role === 'Central Administrator')
  const [items, setItems] = useState<any[]>([]), [error, setError] = useState(''), [notice, setNotice] = useState(''), [loading, setLoading] = useState(false)
  const bankId = central ? (bank && bank !== 'All banks' ? bank : '') : (localStorage.getItem('tf_bank_id') || '')
  const params = new URLSearchParams(); if (bankId) params.set('bank_id', bankId)
  const query = params.toString() ? `?${params}` : ''
  const load = async () => { setLoading(true); setError(''); try { setItems(await api<any[]>(`/event-intelligence/suggestions${query}`)) } catch (e) { setError(e instanceof Error ? e.message : 'Unable to load suggestions.') } finally { setLoading(false) } }
  useEffect(() => { void load() }, [query])
  const generate = async () => {
    setError(''); setNotice('')
    if (!bankId) { setError('Select one bank in the top bar before generating suggestions.'); return }
    try { await api(`/event-intelligence/generate?bank_id=${encodeURIComponent(bankId)}&horizon_hours=168`, { method: 'POST' }); await load(); setNotice('Suggestions refreshed from the selected bank’s authorized patterns. Review each suggestion before converting it to an event.') }
    catch (e) { setError(e instanceof Error ? e.message : 'Suggestion generation failed.') }
  }
  const act = async (id: number, action: 'accept' | 'dismiss' | 'convert') => {
    setError(''); setNotice('')
    try { await api(`/event-intelligence/suggestions/${id}/${action}`, { method: 'POST' }); await load(); setNotice(action === 'convert' ? 'A pending event was submitted for central review.' : `Suggestion ${action}ed.`) }
    catch (e) { setError(e instanceof Error ? e.message : 'Suggestion action failed.') }
  }
  return <div className="page-content">
    <div className="page-heading"><div><div className="page-kicker">EVENT INTELLIGENCE</div><h1>Evidence-backed suggestions</h1><p>Rule-based analysis of synthetic payment history and supplied labels. Suggestions never publish events or alter forecasts without human review.</p></div><div className="heading-actions"><button className="primary-button" disabled={loading} onClick={() => void generate()}><Sparkles size={15}/> Generate suggestions</button></div></div>
    {error && <div className="notice-card amber-note" role="alert">{error}</div>}{notice && <div className="notice-card" role="status">{notice}</div>}
    <div className="event-kpis"><div className="panel"><span>VISIBLE SUGGESTIONS</span><b>{items.length}</b><small>authorized bank scope</small></div><div className="panel"><span>AWAITING REVIEW</span><b>{items.filter(x => x.status === 'suggested').length}</b><small>human decision required</small></div><div className="panel"><span>CONVERTED</span><b>{items.filter(x => x.status === 'converted').length}</b><small>event submissions remain pending</small></div></div>
    <Panel><div className="section-eyebrow">CANDIDATE EVENTS</div>{loading ? <div className="empty-state">Loading suggestions…</div> : items.length ? <div className="alert-list">{items.map(item => <article className="alert-row" key={item.id}><span className="severity-bar medium"/><div className="alert-row-main"><div className="alert-title-line"><b>{item.suggested_title}</b><span className="severity-badge medium">{item.estimated_impact} impact</span></div><small>{item.category} · {new Date(item.starts_at).toLocaleString('en-GB', { timeZone: 'Africa/Algiers' })} · confidence {(Number(item.confidence) * 100).toFixed(0)}%</small><p>{item.suggested_description}</p><div className="notice-card">Evidence: {item.evidence_source}. {item.explanation}</div><small>Generated {new Date(item.generated_at).toLocaleString('en-GB', { timeZone: 'Africa/Algiers' })} · {item.rule_based ? 'Rule-based suggestion' : 'Model suggestion'}</small></div><span className="status-pill">{item.status}</span><div className="alert-row-actions">{item.status === 'suggested' && <><button className="outline-button small" onClick={() => void act(item.id, 'accept')}><Check size={14}/> Accept</button><button className="outline-button small" onClick={() => void act(item.id, 'dismiss')}><X size={14}/> Dismiss</button></>}{item.status === 'accepted' && !central && <button className="primary-button small" onClick={() => void act(item.id, 'convert')}><Send size={14}/> Submit event</button>}</div></article>)}</div> : <div className="empty-state"><Sparkles size={28}/><b>No suggestions yet</b><span>Generate candidates for the selected bank. Every candidate requires human review.</span></div>}</Panel>
  </div>
}
