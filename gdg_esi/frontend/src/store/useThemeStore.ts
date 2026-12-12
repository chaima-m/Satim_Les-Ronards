import { create } from 'zustand'

export type ThemeMode = 'light' | 'dark'

function preferredTheme(): ThemeMode {
  if (typeof window === 'undefined') return 'light'
  try {
    const stored = window.localStorage.getItem('tf_theme')
    if (stored === 'light' || stored === 'dark') return stored
    return window.matchMedia?.('(prefers-color-scheme: dark)').matches ? 'dark' : 'light'
  } catch {
    return 'light'
  }
}

interface ThemeState {
  theme: ThemeMode
  setTheme: (theme: ThemeMode) => void
  toggleTheme: () => void
}

export const useThemeStore = create<ThemeState>((set, get) => ({
  theme: preferredTheme(),
  setTheme: (theme) => {
    if (typeof document !== 'undefined') document.documentElement.dataset.theme = theme
    try { if (typeof window !== 'undefined') window.localStorage.setItem('tf_theme', theme) } catch { /* Theme remains active for this session if storage is unavailable. */ }
    set({ theme })
  },
  toggleTheme: () => get().setTheme(get().theme === 'light' ? 'dark' : 'light'),
}))
