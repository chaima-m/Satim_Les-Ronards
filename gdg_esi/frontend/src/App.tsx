import { Navigate, Route, Routes, useLocation } from 'react-router-dom'
import { AnimatePresence, MotionConfig } from 'framer-motion'
import AppShell from './components/layout/AppShell'
import Login from './pages/Login'
import EventIntelligence from './pages/EventIntelligence'
import Dashboard from './pages/Dashboard'
import { AlertsPage, BanksPage, Copilot, Events, Forecasting, Infrastructure, ReportsPage, SettingsPage, Simulator } from './pages/Workspaces'
import { useAppStore } from './store/useAppStore'

function PrivateShell() { const authenticated = useAppStore(s => s.authenticated); return authenticated ? <AppShell/> : <Navigate to="/login" replace/> }
export default function App() { const location = useLocation(); return <MotionConfig reducedMotion="user"><AnimatePresence mode="wait"><Routes location={location} key={location.pathname}><Route path="/login" element={<Login/>}/><Route element={<PrivateShell/>}><Route index element={<Dashboard/>}/><Route path="forecasting" element={<Forecasting/>}/><Route path="simulator" element={<Simulator/>}/><Route path="events" element={<Events/>}/><Route path="event-intelligence" element={<EventIntelligence/>}/><Route path="calendar" element={<Navigate to="/events" replace/>}/><Route path="anomalies" element={<Navigate to="/alerts" replace/>}/><Route path="infrastructure" element={<Infrastructure/>}/><Route path="alerts" element={<AlertsPage/>}/><Route path="copilot" element={<Copilot/>}/><Route path="banks" element={<BanksPage/>}/><Route path="reports" element={<ReportsPage/>}/><Route path="settings" element={<SettingsPage/>}/></Route><Route path="*" element={<Navigate to="/" replace/>}/></Routes></AnimatePresence></MotionConfig> }
