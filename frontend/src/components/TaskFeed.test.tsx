import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { cleanup, render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router'
import { afterEach, describe, expect, it, vi } from 'vitest'

import type { Task } from '../lib/tasks'
import TaskFeed from './TaskFeed'

const today = '2026-11-27'

const task = (id: number, extra: Partial<Task>) =>
  ({
    id,
    title: `Выплата ${id}`,
    action_title: '',
    company_name: 'ООО «Ромашка»',
    kind: 'payment',
    status: 'planned',
    due_date: today,
    amount_kopecks: null,
    rule_code: 'salary_payment',
    ...extra,
  }) as Task

function setup(tasks: Task[], editable = true) {
  const calls: string[] = []
  vi.stubGlobal(
    'fetch',
    vi.fn(async (url: string, init: RequestInit) => {
      calls.push(`${init.method} ${url}`)
      return new Response('{}')
    }),
  )
  render(
    <QueryClientProvider client={new QueryClient()}>
      <MemoryRouter>
        <TaskFeed tasks={tasks} today={today} editable={editable} />
      </MemoryRouter>
    </QueryClientProvider>,
  )
  return { calls, user: userEvent.setup() }
}

const buttons = () => screen.queryAllByRole('button', { name: 'Перенести на 1 день' })

describe('перенос выплаты', () => {
  afterEach(cleanup)

  it('предлагается только у зарплаты и аванса в день выплаты и накануне', async () => {
    const { calls, user } = setup([
      task(1, {}),
      task(2, { rule_code: 'salary_advance', due_date: '2026-11-28' }),
      task(3, { due_date: '2026-12-10' }),
      task(4, { rule_code: 'nds_payment' }),
      task(5, { status: 'paid' }),
    ])
    expect(buttons()).toHaveLength(2)

    await user.click(buttons()[0])

    await vi.waitFor(() => expect(calls).toEqual(['POST /api/tasks/1/postpone']))
  })

  it('перенесённую показывает с прежней датой и даёт отменить', async () => {
    const { calls, user } = setup([task(1, { postponed_from: '2026-11-26' })])
    screen.getByText(/перенесено с 26\.11\.2026/)

    await user.click(screen.getByRole('button', { name: 'Отменить перенос' }))

    await vi.waitFor(() => expect(calls).toEqual(['PATCH /api/tasks/1']))
  })

  it('не предлагается тому, кто только смотрит', () => {
    setup([task(1, {})], false)

    expect(buttons()).toHaveLength(0)
  })
})
