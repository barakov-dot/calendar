import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router'
import { expect, it, vi } from 'vitest'

import type { Person } from '../../lib/people'
import UsersList from './UsersList'

const person = (id: number, first_name: string, extra: Partial<Person>): Person => ({
  id,
  first_name,
  last_name: '',
  username: '',
  role: 'accountant',
  is_active: true,
  connected: true,
  bot_blocked: false,
  companies_count: 0,
  company_names: [],
  ...extra,
})

it('показывает сотрудников и клиентов раздельно, у клиентов — их организации', async () => {
  const people = [
    person(1, 'Борис', {}),
    person(2, 'Пётр', { role: 'client', company_names: ['ООО «Ромашка»', 'ИП Иванов'] }),
    person(3, 'Олег', { role: 'client' }),
  ]
  vi.stubGlobal('fetch', vi.fn(async () => new Response(JSON.stringify(people))))
  render(
    <QueryClientProvider client={new QueryClient()}>
      <MemoryRouter>
        <UsersList />
      </MemoryRouter>
    </QueryClientProvider>,
  )
  const user = userEvent.setup()

  await screen.findByRole('tab', { name: 'Сотрудники · 1' })
  screen.getByText('Борис')
  expect(screen.queryByText('Пётр')).toBeNull()

  await user.click(screen.getByRole('tab', { name: 'Клиенты · 2' }))

  expect(screen.queryByText('Борис')).toBeNull()
  screen.getByText('ООО «Ромашка», ИП Иванов')
  screen.getByText('Не привязан к организации')
})
