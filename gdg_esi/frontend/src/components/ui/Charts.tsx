import {
  Area, AreaChart, CartesianGrid, Line, LineChart, ResponsiveContainer,
  Tooltip, XAxis, YAxis, BarChart, Bar, ReferenceLine,
} from 'recharts'
import { useReducedMotion } from 'framer-motion'
import type { ForecastPoint } from '../../types'
import { useThemeStore } from '../../store/useThemeStore'

const compactTooltip = (dark: boolean) => ({
  border: `1px solid ${dark ? '#454b57' : '#e7e9ed'}`,
  borderRadius: 12,
  background: dark ? '#272c35' : '#ffffff',
  color: dark ? '#f2f4f7' : '#20242c',
  boxShadow: dark ? '0 18px 54px rgba(0,0,0,.5)' : '0 8px 30px #20273714',
})

export function ForecastChart({ data, height = 310, compact = false }: { data: ForecastPoint[]; height?: number; compact?: boolean }) {
  const reduceMotion = useReducedMotion()
  const dark = useThemeStore(s => s.theme === 'dark')
  const grid = dark ? '#3a404b' : '#edf0f4'
  const labels = dark ? '#b1b8c3' : '#69717e'
  const cardColor = dark ? '#20242c' : '#ffffff'
  return <ResponsiveContainer width="100%" height={height}>
    <AreaChart data={data} margin={{ top: 12, right: 12, left: compact ? -26 : -10, bottom: 0 }}>
      <defs>
        <linearGradient id="actualFill" x1="0" y1="0" x2="0" y2="1"><stop offset="0%" stopColor="#c8102e" stopOpacity={.18}/><stop offset="100%" stopColor="#c8102e" stopOpacity={0}/></linearGradient>
        <linearGradient id="forecastFill" x1="0" y1="0" x2="0" y2="1"><stop offset="0%" stopColor={dark ? '#aab4c4' : '#677084'} stopOpacity={dark ? .18 : .1}/><stop offset="100%" stopColor={dark ? '#aab4c4' : '#677084'} stopOpacity={0}/></linearGradient>
      </defs>
      <CartesianGrid stroke={grid} vertical={false}/>
      <XAxis dataKey="label" tick={{ fill: labels, fontSize: 12 }} axisLine={false} tickLine={false} interval="preserveStartEnd"/>
      <YAxis hide={compact} tick={{ fill: labels, fontSize: 12 }} axisLine={false} tickLine={false} tickFormatter={v => `${Math.round(v / 1000)}k`}/>
      <Tooltip contentStyle={compactTooltip(dark)} formatter={(v: any, name: any) => [typeof v === 'number' ? v.toLocaleString() : v, name === 'actual' ? 'Actual' : name === 'forecast' ? 'Forecast' : name === 'baseline' ? 'Baseline before event assumptions' : name]}/>
      <Area type="monotone" dataKey="upper" stroke="none" fill={dark ? '#343a45' : '#e9edf2'} fillOpacity={dark ? .8 : .65} connectNulls isAnimationActive={!reduceMotion}/>
      <Area type="monotone" dataKey="lower" stroke="none" fill={cardColor} fillOpacity={1} connectNulls isAnimationActive={!reduceMotion}/>
      <Area type="monotone" dataKey="actual" stroke="#c8102e" strokeWidth={2.5} fill="url(#actualFill)" connectNulls isAnimationActive={!reduceMotion}/>
      <Line type="monotone" dataKey="baseline" stroke="#c8102e" strokeWidth={1.8} strokeDasharray="3 4" dot={false} connectNulls isAnimationActive={!reduceMotion}/>
      <Area type="monotone" dataKey="forecast" stroke={dark ? '#aeb8c8' : '#525d70'} strokeWidth={2.5} strokeDasharray="6 4" fill="url(#forecastFill)" connectNulls isAnimationActive={!reduceMotion}/>
      <ReferenceLine x={data[Math.floor(data.length * .72)]?.label} stroke="#c8102e" strokeDasharray="3 4"/>
    </AreaChart>
  </ResponsiveContainer>
}

export function MetricLine({ data, dataKey, color = '#c8102e', height = 220 }: { data: any[]; dataKey: string; color?: string; height?: number }) {
  const reduceMotion = useReducedMotion()
  const dark = useThemeStore(s => s.theme === 'dark')
  const labels = dark ? '#b1b8c3' : '#69717e'
  return <ResponsiveContainer width="100%" height={height}><LineChart data={data}>
    <CartesianGrid stroke={dark ? '#3a404b' : '#edf0f4'} vertical={false}/>
    <XAxis dataKey="hour" tick={{ fontSize: 12, fill: labels }} axisLine={false} tickLine={false} interval={4}/>
    <YAxis tick={{ fontSize: 12, fill: labels }} axisLine={false} tickLine={false}/>
    <Tooltip contentStyle={compactTooltip(dark)}/>
    <Line type="monotone" dataKey={dataKey} stroke={color} strokeWidth={2.5} dot={false} isAnimationActive={!reduceMotion}/>
  </LineChart></ResponsiveContainer>
}

export function ScenarioChart({ data, height = 300 }: { data: any[]; height?: number }) {
  const reduceMotion = useReducedMotion()
  const dark = useThemeStore(s => s.theme === 'dark')
  const labels = dark ? '#b1b8c3' : '#69717e'
  return <ResponsiveContainer width="100%" height={height}><LineChart data={data}>
    <CartesianGrid stroke={dark ? '#3a404b' : '#edf0f4'} vertical={false}/>
    <XAxis dataKey="label" tick={{ fontSize: 12, fill: labels }} axisLine={false} tickLine={false} interval="preserveStartEnd"/>
    <YAxis tick={{ fontSize: 12, fill: labels }} axisLine={false} tickLine={false}/>
    <Tooltip contentStyle={compactTooltip(dark)}/>
    <Line type="monotone" dataKey="baseline" name="Model baseline" stroke="#c8102e" strokeWidth={2.5} dot={false} isAnimationActive={!reduceMotion}/>
    <Line type="monotone" dataKey="scenario" name="Scenario estimate" stroke={dark ? '#aeb8c8' : '#525d70'} strokeWidth={2.5} strokeDasharray="6 4" dot={false} isAnimationActive={!reduceMotion}/>
  </LineChart></ResponsiveContainer>
}

export function ChannelBars({ data }: { data: any[] }) {
  const reduceMotion = useReducedMotion()
  const dark = useThemeStore(s => s.theme === 'dark')
  const labels = dark ? '#b1b8c3' : '#69717e'
  return <ResponsiveContainer width="100%" height={220}><BarChart data={data} margin={{ left: -24 }}>
    <CartesianGrid stroke={dark ? '#3a404b' : '#edf0f4'} vertical={false}/>
    <XAxis dataKey="name" axisLine={false} tickLine={false} tick={{ fontSize: 12, fill: labels }}/>
    <YAxis axisLine={false} tickLine={false} tick={{ fontSize: 12, fill: labels }}/>
    <Tooltip contentStyle={compactTooltip(dark)}/>
    <Bar dataKey="value" fill="#c8102e" radius={[5,5,0,0]} isAnimationActive={!reduceMotion}/>
  </BarChart></ResponsiveContainer>
}
