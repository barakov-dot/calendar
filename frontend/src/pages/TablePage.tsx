import { Navigate } from 'react-router'

import { useClientTable } from '../lib/useClientTable'
import type { User } from '../lib/types'
import MatrixPage from './matrix/MatrixPage'

/** Таблица по прямой ссылке: клиента там, где она не показывается, ведём на главную. */
export default function TablePage({ user }: { user: User }) {
  const clientTable = useClientTable()
  if (user.role === 'client' && !clientTable) return <Navigate to="/" replace />
  return <MatrixPage />
}
