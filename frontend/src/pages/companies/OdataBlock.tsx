import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'

import { Alert, Button, Card, Checkbox, ErrorText, Field } from '../../components/ui'
import { api } from '../../lib/api'
import { formatDateTime } from '../../lib/format'

export interface Odata {
  configured: boolean
  url: string
  username: string
  has_password: boolean
  checked_at: string | null
  check_ok: boolean | null
  check_message: string
  kinds: Record<string, number> | null
  auto_ausn?: boolean
  auto_checked_at?: string | null
  auto_message?: string
}

const KIND_NAMES: Record<string, string> = {
  Catalog: 'справочники',
  Document: 'документы',
  DocumentJournal: 'журналы документов',
  Constant: 'константы',
  ChartOfAccounts: 'планы счетов',
  ChartOfCharacteristicTypes: 'планы видов характеристик',
  ChartOfCalculationTypes: 'планы видов расчёта',
  InformationRegister: 'регистры сведений',
  AccumulationRegister: 'регистры накопления',
  AccountingRegister: 'регистры бухгалтерии',
  CalculationRegister: 'регистры расчёта',
  ExchangePlan: 'планы обмена',
  BusinessProcess: 'бизнес-процессы',
  Task: 'задачи',
}

/** Подключение организации к опубликованной базе 1С. */
export default function OdataBlock({
  companyId,
  ausn = false,
}: {
  companyId: number
  ausn?: boolean
}) {
  const url = `/companies/${companyId}/odata`
  const saved = useQuery({
    queryKey: ['odata', companyId],
    queryFn: () => api<Odata>(url),
    refetchOnMount: 'always',
  })
  return (
    <div className="space-y-4">
      <ErrorText error={saved.error} />
      {saved.data && (
        <Form
          // сохранённые значения изменились — форма заполняется заново
          key={`${saved.data.url} ${saved.data.username} ${saved.data.has_password}`}
          companyId={companyId}
          saved={saved.data}
        />
      )}
      {ausn && saved.data?.configured && <Auto companyId={companyId} saved={saved.data} />}
    </div>
  )
}

function Form({ companyId, saved }: { companyId: number; saved: Odata }) {
  const url = `/companies/${companyId}/odata`
  const queryClient = useQueryClient()
  const [address, setAddress] = useState(saved.url)
  const [username, setUsername] = useState(saved.username)
  const [password, setPassword] = useState('')
  const dirty =
    address.trim() !== saved.url || username.trim() !== saved.username || password !== ''
  const store = (data: Odata) => queryClient.setQueryData(['odata', companyId], data)

  const check = useMutation({
    mutationFn: async () => {
      if (!saved.configured || dirty) {
        store(
          await api<Odata>(url, {
            method: 'PUT',
            body: { url: address.trim(), username: username.trim(), password },
          }),
        )
        setPassword('')
      }
      return api<Odata>(`${url}/check`, { method: 'POST' })
    },
    onSuccess: store,
  })
  const remove = useMutation({
    mutationFn: () => api(url, { method: 'DELETE' }),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ['odata', companyId] }),
  })
  const ready = address.trim() !== '' && username.trim() !== ''

  return (
    <Card title="Подключение к 1С (OData)">
      <p className="text-sm text-slate-500 dark:text-slate-400">
        Сервис только читает данные. Заведите в 1С отдельного пользователя с правами на просмотр.
      </p>
      <Field
        label="Адрес базы"
        value={address}
        placeholder="https://server.example/base"
        hint="Адрес опубликованной базы. Окончание /odata/standard.odata добавится само."
        autoCapitalize="off"
        spellCheck={false}
        onChange={(event) => setAddress(event.target.value)}
      />
      {/^http:\/\//i.test(address.trim()) && (
        <Alert kind="warning">
          По адресу http:// логин и пароль передаются без шифрования. Безопаснее https://.
        </Alert>
      )}
      <div className="grid gap-3 sm:grid-cols-2">
        <Field
          label="Логин"
          value={username}
          autoComplete="off"
          autoCapitalize="off"
          onChange={(event) => setUsername(event.target.value)}
        />
        <Field
          label="Пароль"
          type="password"
          value={password}
          autoComplete="new-password"
          placeholder={saved.has_password ? '••••••' : ''}
          hint={saved.has_password ? 'Сохранён. Пусто — не менять.' : undefined}
          onChange={(event) => setPassword(event.target.value)}
        />
      </div>
      <ErrorText error={check.error ?? remove.error} />
      <div className="flex flex-wrap gap-2">
        <Button disabled={!ready || check.isPending} onClick={() => check.mutate()}>
          {check.isPending
            ? 'Проверяем…'
            : !saved.configured || dirty
              ? 'Сохранить и проверить'
              : 'Проверить соединение'}
        </Button>
        {saved.configured && (
          <Button
            variant="danger"
            disabled={remove.isPending}
            onClick={() => {
              if (window.confirm('Удалить настройку подключения к 1С?')) remove.mutate()
            }}
          >
            Удалить настройку
          </Button>
        )}
      </div>
      {!dirty && !check.isPending && <Result data={saved} />}
    </Card>
  )
}

/** Ежедневная загрузка налога АУСН без участия человека. */
function Auto({ companyId, saved }: { companyId: number; saved: Odata }) {
  const queryClient = useQueryClient()
  const change = useMutation({
    mutationFn: (auto_ausn: boolean) =>
      api<Odata>(`/companies/${companyId}/odata`, { method: 'PATCH', body: { auto_ausn } }),
    onSuccess: (data) => queryClient.setQueryData(['odata', companyId], data),
  })
  return (
    <Card title="Автоматическая загрузка">
      <Checkbox
        label="Загружать налог АУСН автоматически"
        checked={saved.auto_ausn ?? false}
        disabled={change.isPending}
        onChange={(checked) => change.mutate(checked)}
      />
      <p className="text-sm text-slate-500 dark:text-slate-400">
        Раз в день утром берутся суммы за два прошедших месяца и сразу записываются в платежи,
        клиент их видит. Оплаченные и введённые вручную суммы не меняются. Первая загрузка — в
        течение пары минут после включения.
      </p>
      <ErrorText error={change.error} />
      {saved.auto_ausn && saved.auto_checked_at && (
        <Alert kind="info">
          {formatDateTime(saved.auto_checked_at)}: {saved.auto_message}
        </Alert>
      )}
    </Card>
  )
}

function Result({ data }: { data: Odata }) {
  if (data.check_ok === null || !data.checked_at) return null
  const kinds = Object.entries(data.kinds ?? {}).sort((a, b) => b[1] - a[1])
  const total = kinds.reduce((sum, [, count]) => sum + count, 0)
  return (
    <div className="space-y-2">
      {data.check_ok ? (
        <Alert kind={total ? 'success' : 'warning'}>
          {total ? `Соединение установлено. Доступно объектов: ${total}.` : data.check_message}
        </Alert>
      ) : (
        <Alert kind="error">{data.check_message}</Alert>
      )}
      {kinds.length > 0 && (
        <ul className="text-sm text-slate-600 dark:text-slate-300">
          {kinds.map(([kind, count]) => (
            <li key={kind}>
              {KIND_NAMES[kind] ?? kind}: {count}
            </li>
          ))}
        </ul>
      )}
      <p className="text-xs text-slate-500 dark:text-slate-400">
        Проверено {formatDateTime(data.checked_at)}
      </p>
    </div>
  )
}
