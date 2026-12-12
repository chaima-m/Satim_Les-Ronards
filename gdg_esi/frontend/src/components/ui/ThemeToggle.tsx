import { Moon, Sun } from 'lucide-react'
import { useThemeStore } from '../../store/useThemeStore'

export default function ThemeToggle({ className = '' }: { className?: string }) {
  const theme = useThemeStore(s => s.theme)
  const toggleTheme = useThemeStore(s => s.toggleTheme)
  const next = theme === 'light' ? 'dark' : 'light'
  return <button className={`theme-toggle ${className}`} onClick={toggleTheme} aria-label={`Switch to ${next} mode`} title={`${next === 'dark' ? 'Dark' : 'Light'} mode`}>
    {theme === 'light' ? <Moon size={17}/> : <Sun size={17}/>}<span>{next === 'dark' ? 'Dark' : 'Light'}</span>
  </button>
}
