import { useEffect, useState } from 'react'
import { AnimatePresence, motion } from 'framer-motion'
import { NavLink, Outlet, useLocation, useNavigate } from 'react-router-dom'
import { Bell, ChevronDown, ChevronsLeft, ChevronsRight, CircleHelp, Command, Landmark, LayoutDashboard, Menu, Search, Settings, ShieldAlert, Sparkles, TrendingUp, X, LogOut } from 'lucide-react'
import Brand from './Brand'
import ThemeToggle from '../ui/ThemeToggle'
import { useAppStore } from '../../store/useAppStore'
import { bankService, alertService } from '../../services'
import { api, ApiError } from '../../services/api'
const nav = [
  { label: 'Overview', path: '/', icon: LayoutDashboard, group: 'WORKSPACE' },
  { label: 'Forecasting', path: '/forecasting', icon: TrendingUp },
  { label: 'AI Assistant', path: '/copilot', icon: Sparkles },
  { label: 'Events & Calendar', path: '/events', icon: Sparkles },
  { label: 'Event Intelligence', path: '/event-intelligence', icon: Sparkles },
  { label: 'Monitoring', path: '/alerts', icon: ShieldAlert, group: 'OPERATIONS', badge: true },
  { label: 'Bank Workspace', path: '/banks', icon: Landmark, group: 'ORGANIZATION' },
  { label: 'Administration', path: '/settings', icon: Settings, group: 'PREFERENCES' },
]
export default function AppShell() {
  const [collapsed, setCollapsed] = useState(false), [mobileOpen, setMobileOpen] = useState(false), [search, setSearch] = useState(''), [notice, setNotice] = useState(false), [profile, setProfile] = useState(false)
  const [banks, setBanks] = useState<any[]>([]), [alertCount, setAlertCount] = useState(0), [pendingEventCount, setPendingEventCount] = useState(0), [notifications, setNotifications] = useState<any[]>([]), [notificationError, setNotificationError] = useState('')
  const location = useLocation(), navigate = useNavigate(), user = useAppStore(s => s.user), role = useAppStore(s => s.role), bank = useAppStore(s => s.bank), setBank = useAppStore(s => s.setBank), setSession = useAppStore(s => s.setSession), logout = useAppStore(s => s.logout)
  useEffect(() => { api<any>('/auth/me').then(profile => {
    const label = profile.role === 'central_admin' ? 'Central Administrator' : profile.role === 'bank_admin' ? 'Bank Administrator' : 'Bank User'
    setSession(label, profile.full_name)
    if (profile.role !== 'central_admin' && profile.bank_id != null) setBank(String(profile.bank_id))
  }).catch(error => { if (error instanceof ApiError && error.status === 401) { logout(); navigate('/login', { replace: true }) } }) }, [setBank, setSession, logout, navigate])
  useEffect(() => { bankService.list().then(rows => {
    setBanks(rows)
    // Central users can choose the network view, but per-bank forecast endpoints
    // need a concrete bank. Keep the first authorized bank as the request default.
    if (rows.length) localStorage.setItem('tf_default_bank_id', String(rows[0].id))
    if (useAppStore.getState().role === 'Central Administrator' &&
        useAppStore.getState().bank === 'All banks' && rows.length) setBank(String(rows[0].id))
  }).catch(() => setBanks([])) }, [setBank])
  useEffect(() => {
    const loadNotifications = async () => {
      const canReview = role === 'Central Administrator' || role === 'Bank Administrator'
      const [alerts, pending, notifications] = await Promise.all([
        alertService.list(),
        canReview ? api<any[]>('/events/pending') : Promise.resolve([]),
        api<any[]>('/notifications'),
      ])
      setAlertCount(alerts.filter((a:any)=>!['resolved','dismissed'].includes(String(a.status).toLowerCase())).length)
      const eventNotices = notifications.filter((item:any)=>item.category === 'event_review')
      setNotifications(notifications)
      setPendingEventCount(Math.max(pending.length, eventNotices.filter((item:any)=>!item.read_at).length))
      setNotificationError('')
    }
    void loadNotifications().catch(error => setNotificationError(error instanceof Error ? error.message : 'Unable to load notifications.'))
    const timer = window.setInterval(() => { void loadNotifications().catch(error => setNotificationError(error instanceof Error ? error.message : 'Unable to load notifications.')) }, 15_000)
    return () => window.clearInterval(timer)
  }, [bank, role])
  const central = role === 'Central Administrator'
  const notificationCount = notifications.filter((item:any)=>!item.read_at).length
  const openNotification = async (item:any) => {
    try {
      if (!item.read_at) {
        await api(`/notifications/${item.id}/read`, { method: 'POST' })
        setNotifications(current => current.map(notification => notification.id === item.id
          ? { ...notification, read_at: new Date().toISOString() }
          : notification))
      }
      setNotice(false)
      navigate(item.resource_type === 'event' ? '/events' : item.resource_type === 'alert' ? '/alerts' : '/')
    } catch (error) {
      setNotificationError(error instanceof Error ? error.message : 'Unable to update notification status.')
    }
  }
  const scopedBank = bank || 'All banks'
  const pageName = nav.find(n => n.path === location.pathname)?.label || 'Overview'
  const filtered = nav.filter(n => !search || n.label.toLowerCase().includes(search.toLowerCase()))
  return <div className="app-shell">
    <aside className={`sidebar ${collapsed ? 'collapsed' : ''} ${mobileOpen ? 'mobile-open' : ''}`}>
      <div className="sidebar-head"><span className="workspace-brand-tag">Forecast ahead.<br/>Act with confidence.</span><Brand small={collapsed}/><button className="icon-button collapse-button" onClick={() => setCollapsed(!collapsed)} aria-label="Collapse sidebar">{collapsed ? <ChevronsRight size={17}/> : <ChevronsLeft size={17}/>}</button><button className="icon-button mobile-close" onClick={() => setMobileOpen(false)}><X size={18}/></button></div>
      <div className="workspace-select"><div className="workspace-avatar">TF</div><div className="workspace-text"><b>Payment operations</b><span>Demo workspace</span></div><ChevronDown size={14}/></div>
      <div className="sidebar-nav">{filtered.map((n, i) => <div key={n.path}>{n.group && !search && <div className="nav-group">{n.group}</div>}<NavLink to={n.path} end={n.path === '/'} onClick={() => setMobileOpen(false)} className={({ isActive }) => `nav-link ${isActive ? 'active' : ''}`} title={collapsed ? n.label : undefined} data-tooltip={collapsed ? n.label : undefined}><n.icon size={17}/><span>{n.label}</span>{n.badge && alertCount > 0 && <em>{alertCount}</em>}<span className="nav-active-indicator"/></NavLink></div>)}</div>
      <div className="sidebar-bottom"><button className="nav-link" onClick={() => navigate('/copilot')}><CircleHelp size={17}/><span>Help & support</span></button><div className="sidebar-demo"><span className="pulse-dot"/><div><b>Demo environment</b><small>Synthetic data active</small></div></div><button className="user-mini" onClick={() => setProfile(!profile)}><div className="avatar">{user.slice(0,1)}</div><div className="user-mini-text"><b>{user}</b><small>Administrator</small></div><ChevronDown size={14}/></button></div>
    </aside>
    {mobileOpen && <button className="mobile-scrim" onClick={() => setMobileOpen(false)} aria-label="Close menu"/>}
    <main className={`main-area ${collapsed ? 'wide' : ''}`}>
      <header className="topbar"><button className="icon-button mobile-menu" onClick={() => setMobileOpen(true)}><Menu size={19}/></button><div className="crumb"><span>Workspace</span><b>/</b><strong>{pageName}</strong></div><div className="topbar-actions"><label className="search-box"><Search size={15}/><input placeholder="Search anything..." value={search} onChange={e => setSearch(e.target.value)} onKeyDown={e => e.key === 'Enter' && navigate(filtered[0]?.path || '/')}/><kbd>⌘ K</kbd></label><div className="top-separator"/><select className="bank-select" value={central ? (banks.some(item => String(item.id) === scopedBank) ? scopedBank : 'All banks') : scopedBank} disabled={!central} onChange={e => setBank(e.target.value)} aria-label="Select bank"><option value="All banks">All banks</option>{banks.map(item => <option key={item.id} value={String(item.id)}>{item.name}</option>)}</select><div className="top-separator"/><ThemeToggle/><div className="top-separator theme-separator"/><button className={`icon-button notification-button ${notice ? 'selected' : ''}`} onClick={() => setNotice(!notice)} aria-label="Notifications"><Bell size={17}/>{notificationCount > 0 && <i>{notificationCount}</i>}</button><button className="top-user" onClick={() => setProfile(!profile)}><div className="avatar">{user.slice(0,1)}</div><ChevronDown size={14}/></button><button className="icon-button logout-button" title="Sign out" onClick={() => { logout(); navigate('/login') }}><LogOut size={16}/></button></div>
      {profile && <div className="profile-popover"><b>{user}</b><span>Demo administrator</span><button onClick={() => { setProfile(false); navigate('/settings') }}>Account settings</button><button onClick={() => { logout(); navigate('/login') }}>Sign out</button></div>}{notice && <div className="notice-popover"><b>Notifications</b>{notificationError&&<span role="alert">{notificationError}</span>}{notifications.length ? notifications.slice(0,12).map((item:any)=><button className={`notification-item ${item.read_at?'read':'unread'}`} key={item.id} onClick={() => void openNotification(item)}><strong>{item.title}</strong><span>{item.message}</span><small>{new Date(item.created_at).toLocaleString('en-GB',{timeZone:'Africa/Algiers'})}</small></button>) : <span>No notifications yet.</span>}{pendingEventCount>0&&<span>{pendingEventCount} event submission(s) await review.</span>}{alertCount>0&&<button onClick={() => { setNotice(false); navigate('/alerts') }}>{alertCount} active alert(s) · Open alert center →</button>}</div>}</header>
      <div className="environment-strip"><span className="pulse-dot"/> DEMO ENVIRONMENT <span className="strip-divider"/> Synthetic operational data <span className="strip-right"><Command size={12}/> DEVFEST ALGER 2026</span></div>
      <div className="page-wrap"><AnimatePresence mode="wait" initial={false}><motion.div key={location.pathname} initial={{ opacity: 0, y: 7 }} animate={{ opacity: 1, y: 0 }} exit={{ opacity: 0, y: -4 }} transition={{ duration: .2, ease: 'easeOut' }}><Outlet/></motion.div></AnimatePresence></div>
    </main>
  </div>
}
