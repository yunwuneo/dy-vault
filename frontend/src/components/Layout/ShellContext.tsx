import { createContext, useContext } from 'react'

export interface ShellUI {
  clearScreen: boolean
  setClearScreen: (value: boolean) => void
  overlayOpen: boolean
  setOverlayOpen: (value: boolean) => void
  openDrawer: () => void
  openIngest: (text?: string) => void
}

const ShellContext = createContext<ShellUI | null>(null)

export const ShellProvider = ShellContext.Provider

export function useShellUI() {
  const ctx = useContext(ShellContext)
  if (!ctx) throw new Error('Missing ShellProvider')
  return ctx
}
