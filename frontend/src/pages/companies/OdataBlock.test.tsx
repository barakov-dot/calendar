import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { cleanup, render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, describe, expect, it, vi } from 'vitest'

import OdataBlock, { type Odata } from './OdataBlock'

const empty: Odata = {
  configured: false,
  url: '',
  username: '',
  has_password: false,
  checked_at: null,
  check_ok: null,
  check_message: '',
  kinds: null,
}
const saved: Odata = {
  ...empty,
  configured: true,
  url: 'http://1c.example/base/odata/standard.odata',
  username: 'Обмен',
  has_password: true,
}

function setup(initial: Odata, checked: Partial<Odata>, ausn = false) {
  const calls: { method: string; url: string; body: unknown }[] = []
  let state = initial
  vi.stubGlobal(
    'fetch',
    vi.fn(async (url: string, init: RequestInit) => {
      calls.push({
        method: String(init.method),
        url,
        body: init.body ? JSON.parse(String(init.body)) : undefined,
      })
      if (init.method === 'PATCH') {
        state = {
          ...saved,
          auto_ausn: true,
          auto_checked_at: '2026-12-01T04:00:00Z',
          auto_message: 'За 11.2026 записано.',
        }
      }
      if (init.method === 'PUT') state = saved
      if (init.method === 'POST') {
        state = { ...saved, checked_at: '2026-12-01T10:00:00Z', ...checked }
      }
      return new Response(JSON.stringify(state))
    }),
  )
  render(
    <QueryClientProvider client={new QueryClient()}>
      <OdataBlock companyId={1} ausn={ausn} />
    </QueryClientProvider>,
  )
  return { calls, user: userEvent.setup() }
}

describe('подключение к 1С', () => {
  afterEach(cleanup)

  it('сохраняет настройку, проверяет и показывает, что доступно', async () => {
    const { calls, user } = setup(empty, {
      check_ok: true,
      kinds: { Catalog: 2, Document: 1 },
    })

    await user.type(await screen.findByLabelText(/^Адрес базы/), '1c.example/base')
    await user.type(screen.getByLabelText('Логин'), 'Обмен')
    await user.type(screen.getByLabelText(/^Пароль/), 'тайна')
    await user.click(screen.getByRole('button', { name: 'Сохранить и проверить' }))

    await screen.findByText('Соединение установлено. Доступно объектов: 3.')
    screen.getByText('справочники: 2')
    expect(calls.filter((call) => call.method !== 'GET').map((call) => call.method)).toEqual([
      'PUT',
      'POST',
    ])
    expect(calls[1].body).toEqual({ url: '1c.example/base', username: 'Обмен', password: 'тайна' })
    // пароль после сохранения в поле не остаётся
    expect((screen.getByLabelText(/^Пароль/) as HTMLInputElement).value).toBe('')
  })

  it('сохранённую настройку проверяет без повторной записи и показывает ошибку', async () => {
    const { calls, user } = setup(saved, {
      check_ok: false,
      check_message: 'Сервер не принял логин или пароль',
    })

    await user.click(await screen.findByRole('button', { name: 'Проверить соединение' }))

    await screen.findByText('Сервер не принял логин или пароль')
    screen.getByText(/без шифрования/)
    expect(calls.some((call) => call.method === 'PUT')).toBe(false)
  })

  it('для АУСН включает автоматическую загрузку галочкой', async () => {
    const { calls, user } = setup(saved, {}, true)

    await user.click(await screen.findByLabelText('Загружать налог АУСН автоматически'))

    expect(await screen.findByText(/За 11.2026 записано/)).toBeTruthy()
    expect(calls.find((call) => call.method === 'PATCH')?.body).toEqual({ auto_ausn: true })
  })
})
