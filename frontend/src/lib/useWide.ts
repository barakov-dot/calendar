import { useSyncExternalStore } from 'react'

/** Та же граница, что у бокового меню (lg в Tailwind). */
const QUERY = '(min-width: 1024px)'

const subscribe = (changed: () => void) => {
  const list = window.matchMedia?.(QUERY)
  list?.addEventListener('change', changed)
  return () => list?.removeEventListener('change', changed)
}

/** Широкий экран: меню слева. Где ширину узнать нельзя, считаем экран широким. */
export const useWide = () =>
  useSyncExternalStore(subscribe, () => window.matchMedia?.(QUERY).matches ?? true)
