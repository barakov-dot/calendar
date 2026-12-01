import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { cleanup, render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router'
import { afterEach, describe, expect, it, vi } from 'vitest'

import { months } from './months'
import PayrollBlock, { AusnBlock, type PayrollRow } from './PayrollBlock'

const row: PayrollRow = {
  task_id: 1,
  title: 'Выплата аванса',
  due_date: '2026-08-20',
  status: 'planned',
  current_kopecks: null,
  new_kopecks: 1500000,
  kept: '',
  source: 'ведомости: 1',
  note: '',
}
const rows: PayrollRow[] = [
  row,
  { ...row, task_id: 2, title: 'НДФЛ', current_kopecks: 100, new_kopecks: 100 },
  { ...row, task_id: 3, title: 'Взносы', current_kopecks: 200, kept: 'уже оплачен' },
  { ...row, task_id: 4, title: 'Травматизм', new_kopecks: null, kept: 'в 1С нет суммы' },
]

function setup(configured = true, Block = PayrollBlock) {
  const calls: { url: string; body: unknown }[] = []
  vi.stubGlobal(
    'fetch',
    vi.fn(async (url: string, init: RequestInit) => {
      calls.push({ url, body: init.body ? JSON.parse(String(init.body)) : undefined })
      const answer = url.endsWith('/preview')
        ? { month: JSON.parse(String(init.body)).month, rows, warnings: ['Проверьте ведомости.'] }
        : url.endsWith('/apply')
          ? { written: 1 }
          : { configured }
      return new Response(JSON.stringify(answer))
    }),
  )
  render(
    <MemoryRouter>
      <QueryClientProvider client={new QueryClient()}>
        <Block companyId={5} />
      </QueryClientProvider>
    </MemoryRouter>,
  )
  return { calls, user: userEvent.setup() }
}

describe('суммы по зарплате из 1С', () => {
  afterEach(cleanup)

  it('показывает суммы и записывает только меняющиеся', async () => {
    const { calls, user } = setup()

    await user.click(await screen.findByRole('button', { name: 'Загрузить из 1С' }))
    expect(await screen.findByText('Проверьте ведомости.')).toBeTruthy()
    expect(screen.getByText(/Не меняется: уже оплачен/)).toBeTruthy()
    expect(screen.getByText('без изменений')).toBeTruthy()
    await user.click(screen.getByRole('button', { name: 'Записать суммы (1)' }))

    expect(await screen.findByText(/Суммы записаны, платежей изменено: 1/)).toBeTruthy()
    const sent = calls.find((call) => call.url.endsWith('/companies/5/payroll/apply'))
    expect(sent?.body).toMatchObject({ amounts: [{ task_id: 1, kopecks: 1500000 }] })
    expect(screen.queryByRole('button', { name: /Записать/ })).toBeNull()
  })

  it('налог АУСН грузится отдельной кнопкой за прошлый месяц', async () => {
    const { calls, user } = setup(true, AusnBlock)

    await user.click(await screen.findByRole('button', { name: 'Загрузить налог АУСН' }))
    await user.click(await screen.findByRole('button', { name: 'Записать суммы (1)' }))

    expect(await screen.findByText(/Суммы записаны/)).toBeTruthy()
    expect(calls.map((call) => call.url).filter((url) => url.includes('/ausn/'))).toEqual([
      '/api/companies/5/ausn/preview',
      '/api/companies/5/ausn/apply',
    ])
    const previous = months(new Date())[1].value
    expect(calls.find((call) => call.url.endsWith('/preview'))?.body).toEqual({ month: previous })
  })

  it('без настройки подключения объясняет, кто её задаёт', async () => {
    setup(false)

    expect(await screen.findByText(/Подключение к 1С не настроено/)).toBeTruthy()
    expect(screen.queryByRole('button')).toBeNull()
  })

  it('предлагает текущий и прошедшие месяцы, переходя через год', () => {
    const list = months(new Date(2027, 0, 10))

    expect(list[0]).toEqual({ value: '2027-01', label: 'январь 2027' })
    expect(list[1].value).toBe('2026-12')
    expect(list).toHaveLength(13)
  })
})
