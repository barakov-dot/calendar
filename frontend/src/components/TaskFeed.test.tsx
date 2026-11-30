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

describe('комментарии на плашке задачи', () => {
  afterEach(cleanup)

  it('показывает внутренний и клиентский раздельно, пустые не рисует', () => {
    setup([
      task(1, { comment: 'Ждём поступления', client_note: 'Подпишите платёж' }),
      task(2, { comment: '   ', client_note: '' }),
    ])

    const own = screen.getByTitle('Внутренний комментарий: Ждём поступления')
    const shared = screen.getByTitle('Комментарий для клиента: Подпишите платёж')
    expect(own.className).toContain('violet')
    expect(shared.className).toContain('blue')
    expect(screen.queryAllByTitle(/омментарий/)).toHaveLength(2)
  })
})

