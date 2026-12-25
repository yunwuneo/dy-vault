import { Monitor, Moon, Sun } from 'lucide-react'
import { createContext, useContext, useEffect, useState } from 'react'
import type { ReactNode } from 'react'
import { readPreference, savePreference } from '../../utils/safety'

type Preference = 'light' | 'dark' | 'system'
const themeKey = 'dy_vault_theme'
const labels = { system: '跟随系统', light: '浅色', dark: '深色' }
const icons = { system: Monitor, light: Sun, dark: Moon }
const options = ['system', 'light', 'dark'] as const
const ThemeContext = createContext<{ theme: Preference; select: (theme: Preference) => void } | null>(null)

export function ThemeProvider({ children }: { children: ReactNode }) {
  const [theme, select] = useState<Preference>(() => {
    const saved = readPreference(themeKey)
    return saved === 'light' || saved === 'system' || saved === 'dark' ? saved : 'dark'
  })
  useEffect(() => {
    const media = matchMedia('(prefers-color-scheme: dark)')
    function apply() {
      const actual = theme === 'system' ? (media.matches ? 'dark' : 'light') : theme
      document.documentElement.dataset.theme = actual
      document.documentElement.classList.toggle('dark', actual === 'dark')
      document.documentElement.style.colorScheme = actual
      const meta = document.querySelector('meta[name="theme-color"]')
      if (meta) meta.setAttribute('content', actual === 'dark' ? '#000000' : '#f5f5f7')
    }
    apply()
    if (theme === 'system') media.addEventListener('change', apply)
    return () => media.removeEventListener('change', apply)
  }, [theme])
  return <ThemeContext.Provider value={{ theme, select: (value) => { savePreference(themeKey, value); select(value) } }}>
    {children}
  </ThemeContext.Provider>
}

export function ThemeControl({ group = false, flat = false }: { group?: boolean; flat?: boolean }) {
  const context = useContext(ThemeContext)
  if (!context) return null
  if (group) return <div className="segmented options" role="group" aria-label="主题">
    {options.map((value) => {
      const Icon = icons[value]
      return <button key={value} className={context.theme === value ? 'selected' : ''}
        type="button" title={labels[value]} aria-label={labels[value]}
        aria-pressed={context.theme === value} onClick={() => context.select(value)}><Icon size={15} /></button>
    })}
  </div>
  const Icon = icons[context.theme]
  return <label className={`theme-control button icon-button${flat ? ' flat' : ''}`} title={`主题 · ${labels[context.theme]}`}>
    <Icon size={17} />
    <select aria-label="主题" value={context.theme} onChange={(event) => context.select(event.target.value as Preference)}>
      {options.map((value) => <option value={value} key={value}>{labels[value]}</option>)}
    </select>
  </label>
}
