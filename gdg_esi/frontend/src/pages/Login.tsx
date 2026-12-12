import { useState } from 'react'
import { motion } from 'framer-motion'
import { ArrowRight, Eye, EyeOff, LockKeyhole, Mail, ShieldCheck } from 'lucide-react'
import { useNavigate } from 'react-router-dom'
import { useForm } from 'react-hook-form'
import { z } from 'zod'
import { zodResolver } from '@hookform/resolvers/zod'
import Brand from '../components/layout/Brand'
import ThemeToggle from '../components/ui/ThemeToggle'
import { useAppStore } from '../store/useAppStore'
import { authService, bankService } from '../services'
const loginSchema = z.object({ email: z.string().email('Enter a valid email address.'), password: z.string().min(1, 'Enter your password.') })
type LoginValues = z.infer<typeof loginSchema>
export default function Login() {
  const [show, setShow] = useState(false), [error, setError] = useState(''), [loading, setLoading] = useState(false)
  const setSession = useAppStore(s => s.setSession), setBank = useAppStore(s => s.setBank), nav = useNavigate()
  const { register, handleSubmit, formState: { errors } } = useForm<LoginValues>({ resolver: zodResolver(loginSchema), defaultValues: { email: '', password: '' } })
  const enter = handleSubmit(async values => {
    setError(''); setLoading(true)
    try {
      const response = await authService.login(values.email, values.password)
      localStorage.setItem('tf_token', response.access_token)
      const banks = await bankService.list()
      const bank = banks.find((item: any) => item.id === response.user.bank_id)
      if (response.user.role === 'central_admin' && banks.length) localStorage.setItem('tf_default_bank_id', String(banks[0].id))
      const roleLabel = response.user.role === 'central_admin' ? 'Central Administrator' : response.user.role === 'bank_admin' ? 'Bank Administrator' : 'Bank User'
      setSession(roleLabel, response.user.full_name)
      setBank(bank ? String(bank.id) : 'All banks')
      nav('/')
    } catch (e) { setError(e instanceof Error ? e.message : 'Unable to sign in. Check the API connection and credentials.') }
    finally { setLoading(false) }
  })
  return <div className="login-page"><section className="login-story"><div className="login-brand"><Brand/></div><div className="story-copy"><div className="eyebrow"><span className="pulse-dot"/> BUILT FOR THE MOMENT BEFORE THE PEAK</div><h1>Anticipate every transaction.<br/><em>Prepare for every peak.</em></h1><p>Intelligent payment volume forecasting gives operations teams the clarity to plan ahead, respond faster, and keep every transaction moving.</p><div className="story-stats"><div><b>+1<span>h</span></b><small>short-term horizon</small></div><div><b>+24<span>h</span></b><small>daily horizon</small></div><div><b>+7<span>d</span></b><small>weekly horizon</small></div></div></div><div className="story-visual"><div className="visual-meta"><span><i className="legend-dot red"/> Authorized data only</span><small>Available after sign in</small></div><div style={{height:82,display:'grid',placeItems:'center',color:'#aeb1bb',fontSize:12,textAlign:'center'}}>Your assigned transaction history and forecasts</div><div className="visual-labels"><span>Observed history</span><span>Forecast</span></div><div className="floating-insight"><span className="insight-icon"><ShieldCheck size={16}/></span><div><b>Human-reviewed events</b><small>Pending submissions do not affect forecasts</small></div></div></div><div className="story-foot"><span>DEMO ENVIRONMENT · SYNTHETIC DATA</span></div></section>
    <section className="login-form-side"><div className="login-form-inner"><div className="login-form-top"><div className="form-overline">WELCOME BACK</div><ThemeToggle/></div><h2>Sign in to your workspace</h2><p className="form-subtitle">Enter your credentials to access the operations dashboard.</p><div className="demo-notice"><ShieldCheck size={16}/><div><b>Hackathon demo access</b><span>Use an account configured by the dataset seed process.</span></div></div><form onSubmit={enter}><label className="field-label">Email address</label><div className="input-wrap"><Mail size={17}/><input {...register('email')} type="email" placeholder="you@organization.dz"/></div>{errors.email && <small className="form-error">{errors.email.message}</small>}<div className="form-row"><label className="field-label">Password</label><span className="text-button">Contact your workspace administrator for a reset.</span></div><div className="input-wrap"><LockKeyhole size={17}/><input {...register('password')} type={show ? 'text' : 'password'}/><button type="button" className="eye-button" onClick={() => setShow(!show)}>{show ? <EyeOff size={16}/> : <Eye size={16}/>}</button></div>{errors.password && <small className="form-error">{errors.password.message}</small>}<div className="form-error" role="alert">{error}</div><button className="primary-button sign-in" type="submit" disabled={loading}>{loading ? 'Signing in…' : 'Sign in to workspace'} <ArrowRight size={16}/></button></form><p className="login-legal">By continuing, you acknowledge this is a demonstration environment using synthetic data only.</p></div><div className="login-footer"><span>Secure workspace</span><span>Help center</span><span>Privacy</span></div></section></div>
}
