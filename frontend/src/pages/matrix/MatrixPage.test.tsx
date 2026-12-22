import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { cleanup, render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router'
import { afterEach, describe, expect, it, vi } from 'vitest'

import type { Matrix, MatrixCell } from './matrix'
import { periodDates } from './matrix'
import MatrixPage from './MatrixPage'

const cell = (task_id: number, column: string, extra: Partial<MatrixCell>): MatrixCell => ({
  company_id: 1,
  column,
  task_id,
  status: 'planned',
  due_date: '2026-11-25',
  amount_kopecks: null,
  before_start: false,
  postponed: false,
  ...extra,
})

const data: Matrix = {
  today: '2026-11-30',
  columns: [
    { key: 'a', title: 'РСВ', kind: 'report', due_date: '2026-11-25', own_payment: false },
    { key: 'b', title: 'Уведомление', kind: 'notice', due_date: '2026-11-25', own_payment: false },
    { key: 'c', title: 'НДС', kind: 'payment', due_date: '2026-12-28', own_payment: false },
    { key: 'd', title: 'Старое', kind: 'report', due_date: '2026-12-29', own_payment: false },
    { key: 'e', title: 'Аренда', kind: 'payment', due_date: '2026-12-30', own_payment: true },
  ],
  companies: [
    { id: 1, name: 'Альфа', entity_type: 'ooo' },
    { id: 2, name: 'Бета', entity_type: 'ip' },
  ],
  cells: [
    cell(11, 'a', { status: 'done' }),
    cell(12, 'b', {}),
    cell(13, 'c', { due_date: '2026-12-28', amount_kopecks: 100_00 }),
    cell(14, 'd', { status: 'not_required', due_date: '2026-12-29' }),
    cell(15, 'e', { due_date: '2026-12-30' }),
  ],
}

function setup(matrix: Matrix = data) {
  vi.stubGlobal(
    'fetch',
    vi.fn(async () => new Response(JSON.stringify(matrix))),
  )
  render(
    <QueryClientProvider client={new QueryClient()}>
      <MemoryRouter>
        <MatrixPage />
      </MemoryRouter>
    </QueryClientProvider>,
  )
  return userEvent.setup()
}

describe('сводная таблица', () => {
  afterEach(cleanup)

  it('показывает состояние каждой клетки и ведёт в задачу', async () => {
    setup()

    const done = await screen.findByRole('link', { name: /Альфа: РСВ — сдано/ })
    expect(done.getAttribute('href')).toBe('/tasks/11')
    screen.getByRole('link', { name: /Альфа: Уведомление — не сдано/ })
    screen.getByRole('link', { name: /Альфа: НДС — запланировано, срок 28.12.2026, 100,00/ })
    expect(screen.getByRole('link', { name: /Старое — не требуется/ }).textContent).toBe('✕')
    screen.getByRole('rowheader', { name: 'Бета' })
  })

  it('складывает свои платежи и патенты в один столбец на дату и сразу поясняет', async () => {
    const other = (key: string, title: string, own_payment: boolean) => ({
      key,
      title,
      kind: 'payment' as const,
      due_date: '2026-12-28',
      own_payment,
      group: 'payments' as const,
    })
    const user = setup({
      ...data,
      columns: [other('p', 'Патент № 1', false), other('r', 'Аренда склада', true)],
      cells: [
        cell(21, 'p', { due_date: '2026-12-28', amount_kopecks: 500_00 }),
        cell(22, 'r', { company_id: 2, due_date: '2026-12-28' }),
      ],
    })
    await user.click(await screen.findByLabelText(/Скрывать свои платежи/))

    expect(screen.getAllByRole('columnheader', { name: /Прочие платежи/ })).toHaveLength(1)
    const link = screen.getByRole('link', { name: /Бета: Аренда склада/ })
    await user.hover(link)
    expect(screen.getByRole('tooltip').textContent).toContain('Аренда склада')
    await user.unhover(link)
    expect(screen.queryByRole('tooltip')).toBeNull()

    // скрытие своих платежей оставляет в столбце патенты
    await user.click(screen.getByLabelText(/Скрывать свои платежи/))
    expect(screen.queryByRole('link', { name: /Аренда склада/ })).toBeNull()
    screen.getByRole('link', { name: /Альфа: Патент № 1/ })
  })

  it('показывает требования при скрытых своих платежах', async () => {
    const common = (key: string, title: string, group: 'payments' | 'demands') => ({
      key,
      title,
      kind: group === 'payments' ? ('payment' as const) : ('other' as const),
      due_date: '2026-12-28',
      own_payment: false,
      group,
    })
    setup({
      ...data,
      columns: [common('u', 'Уплатить', 'payments'), common('k', 'Квитанция', 'demands')],
      cells: [
        cell(31, 'u', { due_date: '2026-12-28', amount_kopecks: 700_00 }),
        cell(32, 'k', { due_date: '2026-12-28' }),
      ],
    })

    await screen.findByRole('columnheader', { name: /Прочие платежи/ })
    screen.getByRole('columnheader', { name: /Требования/ })
    screen.getByRole('link', { name: /Альфа: Уплатить — запланировано/ })
    screen.getByRole('link', { name: /Альфа: Квитанция/ })
  })

  it('отбирает платежи и ищет организацию', async () => {
    const user = setup()
    await screen.findByRole('columnheader', { name: /РСВ/ })

    await user.selectOptions(screen.getByLabelText('Показывать'), 'payments')
    expect(screen.queryByRole('columnheader', { name: /РСВ/ })).toBeNull()
    screen.getByRole('columnheader', { name: /НДС/ })

    await user.type(screen.getByLabelText('Организация'), 'бет')
    expect(screen.queryByRole('rowheader', { name: 'Альфа' })).toBeNull()
    screen.getByRole('rowheader', { name: 'Бета' })
  })

  it('отбирает ООО или ИП вместе с их столбцами', async () => {
    const user = setup()
    await screen.findByRole('rowheader', { name: 'Альфа' })

    await user.selectOptions(screen.getByLabelText('Компании'), 'ip')
    // у ИП в этом периоде задач нет: пустые столбцы не показываются
    screen.getByText('В этом периоде задач нет.')

    await user.selectOptions(screen.getByLabelText('Компании'), 'ooo')
    screen.getByRole('rowheader', { name: 'Альфа' })
    expect(screen.queryByRole('rowheader', { name: 'Бета' })).toBeNull()
  })

  it('скрывает свои платежи, пока галочку не снимут', async () => {
    const user = setup()
    await screen.findByRole('columnheader', { name: /НДС/ })
    const box = screen.getByRole('checkbox', { name: /Скрывать свои платежи/ }) as HTMLInputElement

    expect(box.checked).toBe(true)
    expect(screen.queryByRole('columnheader', { name: /Аренда/ })).toBeNull()

    await user.click(box)

    screen.getByRole('columnheader', { name: /Аренда/ })
  })

  it.each([
    ['near', '2026-10-16', '2027-04-29'],
    ['this', '2026-01-01', '2026-12-31'],
    ['previous', '2025-01-01', '2025-12-31'],
    ['next', '2027-01-01', '2027-12-31'],
  ] as const)('период %s', (period, from, to) => {
    expect(periodDates(period, '2026-11-30')).toEqual({ from, to })
  })
})
