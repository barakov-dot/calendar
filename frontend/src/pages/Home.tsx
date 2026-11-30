import { useWide } from '../lib/useWide'
import type { User } from '../lib/types'
import MatrixPage from './matrix/MatrixPage'
import Tasks from './tasks/Tasks'

/** Первая страница: сводная таблица, а у сотрудника на телефоне — задачи. */
export default function Home({ user }: { user: User }) {
  const wide = useWide()
  return user.role === 'client' || wide ? <MatrixPage /> : <Tasks user={user} />
}
