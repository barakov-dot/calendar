import { useState } from 'react'

import { miniAppInitData } from './telegram'
import { useWide } from './useWide'

/** Сводная таблица у клиента — только на широком экране сайта: в Mini App и на телефоне
 *  смотреть её неудобно. */
export function useClientTable(): boolean {
  const [miniApp] = useState(() => miniAppInitData() !== null)
  const wide = useWide()
  return wide && !miniApp
}
