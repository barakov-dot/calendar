import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { cleanup, render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import type { User } from '../../lib/types'
import CalendarPage from './CalendarPage'

const task = {
  id: 1,
  company_name: 'ООО «Ромашка»',
  kind: 'report',
  title: 'РСВ за 9 месяцев 2026',
  due_date: '2026-11-30',
  amount_kopecks: null,
  status: 'planned',
}

const at = (id: number, due_date: string, title: string) => ({ ...task, id, due_date, title })

describe('календарь', () => {
  beforeEach(() => {
    vi.useFakeTimers({ toFake: ['Date'] })
    vi.setSystemTime(new Date('2026-11-27T09:00:00Z'))
  })
  afterEach(() => {
    cleanup()
    vi.useRealTimers()
  })

  it('показывает сетку месяца и задачи выбранного дня', async () => {
    const fetch = vi.fn(async (url: string) =>
      url.startsWith('/api/tasks?')
        ? new Response(JSON.stringify({ items: [task], total: 1, today: '2026-11-27' }))
        : new Response('[]'),
    )
    vi.stubGlobal('fetch', fetch)
    const user: User = {
      id: 1,
      first_name: 'А',
      last_name: '',
      username: '',
      role: 'accountant',
      is_active: true,
    }
    render(
      <QueryClientProvider client={new QueryClient()}>
        <MemoryRouter>
          <CalendarPage user={user} />
        </MemoryRouter>
      </QueryClientProvider>,
    )

    screen.getByText('Ноябрь 2026 г.')
    await userEvent.setup().click(await screen.findByLabelText('30.11.2026: задач 1'))
    screen.getByText('РСВ за 9 месяцев 2026')
    expect(fetch.mock.calls.some(([url]) => url.includes('from=2026-11-01&to=2026-11-30'))).toBe(
      true,
    )
  })

  it('без выбранного дня показывает дела с сегодняшнего дня, по нажатию — только день', async () => {
    const items = [
      at(1, '2026-11-02', 'Прошедшее'),
      at(2, '2026-11-27', 'Сегодняшнее'),
      at(3, '2026-11-30', 'Будущее'),
    ]
    vi.stubGlobal(
      'fetch',
      vi.fn(async (url: string) =>
        url.startsWith('/api/tasks?')
          ? new Response(JSON.stringify({ items, total: 3, today: '2026-11-27' }))
          : new Response('[]'),
      ),
    )
    const user: User = {
      id: 1,
      first_name: 'А',
      last_name: '',
      username: '',
      role: 'assistant',
      is_active: true,
    }
    render(
      <QueryClientProvider client={new QueryClient()}>
        <MemoryRouter>
          <CalendarPage user={user} />
        </MemoryRouter>
      </QueryClientProvider>,
    )
    const actions = userEvent.setup()
    const shown = () => items.map((item) => item.title).filter((title) => screen.queryByText(title))

    await screen.findByText('Будущее')
    expect(shown()).toEqual(['Сегодняшнее', 'Будущее'])
    screen.getByRole('heading', { name: 'С сегодняшнего дня до конца месяца' })

    await actions.click(screen.getByLabelText('02.11.2026: задач 1'))
    expect(shown()).toEqual(['Прошедшее'])

    await actions.click(screen.getByRole('button', { name: 'Показать весь месяц' }))
    expect(shown()).toEqual(['Сегодняшнее', 'Будущее'])
  })
})
