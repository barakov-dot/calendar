import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { cleanup, render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router'
import { afterEach, expect, it, vi } from 'vitest'

import Uploads from './Uploads'

const invoice = {
  company_id: 1,
  company_name: 'ООО «Пример»',
  supplier: 'АО «Свет»',
  number: '7',
  doc_date: '2027-01-11',
  advance: true,
  amount_kopecks: 120000,
  deadline: '2027-02-11',
  due_date: '2027-02-08',
  task_id: null,
  current_kopecks: null,
  kept: '',
  past: false,
}

afterEach(cleanup)

it('показывает распознанное и добавляет только отмеченное', async () => {
  const posts: string[] = []
  vi.stubGlobal(
    'fetch',
    vi.fn(async (url: string) => {
      posts.push(url)
      return new Response(JSON.stringify({ ...invoice, task_id: url.endsWith('apply') ? 5 : null }))
    }),
  )
  render(
    <QueryClientProvider client={new QueryClient()}>
      <MemoryRouter>
        <Uploads />
      </MemoryRouter>
    </QueryClientProvider>,
  )
  const user = userEvent.setup()
  const input = screen.getByLabelText('Перетащите PDF сюда или нажмите, чтобы выбрать')

  await user.upload(input, [
    new File(['a'], 'a.pdf', { type: 'application/pdf' }),
    new File(['b'], 'b.pdf', { type: 'application/pdf' }),
  ])
  const boxes = await screen.findAllByRole('checkbox')
  await user.click(boxes[1])
  await user.click(screen.getByRole('button', { name: 'Добавить в календарь (1)' }))

  await screen.findByText(/Добавлено в календарь/)
  expect(posts.filter((url) => url === '/api/documents/apply')).toHaveLength(1)
})
