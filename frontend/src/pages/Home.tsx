import { useClientTable } from '../lib/useClientTable'
import { useWide } from '../lib/useWide'
import type { User } from '../lib/types'
import ClientPayments from './client/ClientPayments'
import MatrixPage from './matrix/MatrixPage'
import Tasks from './tasks/Tasks'

/** Первая страница: сводная таблица; у сотрудника на телефоне — задачи, а у клиента
 *  на телефоне и в Mini App — платежи. */
export default function Home({ user }: { user: User }) {
  const wide = useWide()
  const clientTable = useClientTable()
  if (user.role === 'client') return clientTable ? <MatrixPage /> : <ClientPayments />
  return wide ? <MatrixPage /> : <Tasks user={user} />
}
