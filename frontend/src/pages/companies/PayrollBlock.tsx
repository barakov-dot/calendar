import { useMutation, useQuery } from '@tanstack/react-query'
import { useState } from 'react'
import { Link } from 'react-router'

import { Alert, Button, Card, ErrorText, Select } from '../../components/ui'
import { api } from '../../lib/api'
import { formatDate, formatKopecks } from '../../lib/company'
import { useRefreshTasks } from '../../lib/useTasks'
import { months } from './months'

export interface PayrollRow {
  task_id: number
  title: string
  due_date: string
  status: string
  current_kopecks: number | null
  new_kopecks: number | null
  kept: string
  source: string
  note: string
}

export interface PayrollPlan {
  month: string
  rows: PayrollRow[]
  warnings: string[]
}

const changesOf = (plan: PayrollPlan) =>
  plan.rows.filter(
    (row) => !row.kept && row.new_kopecks !== null && row.new_kopecks !== row.current_kopecks,
  )

/** Суммы по зарплате за месяц из 1С. */
export default function PayrollBlock({ companyId }: { companyId: number }) {
  return (
    <LoadBlock
      companyId={companyId}
      kind="payroll"
      title="Суммы по зарплате из 1С"
      about="Аванс, зарплата и НДФЛ берутся из проведённых ведомостей на выплату, страховые взносы и травматизм — из оборотов счетов 69.09 и 69.11. Сначала вы увидите суммы, клиент увидит их после записи."
      button="Загрузить из 1С"
      empty="Платежей по зарплате за этот месяц нет. Проверьте в карточке организации сотрудников и дни выплаты."
      // в начале месяца обычно загружают прошлый
      monthsBack={new Date().getDate() <= 15 ? 1 : 0}
    />
  )
}

/** Налог при АУСН за месяц из 1С. */
export function AusnBlock({ companyId }: { companyId: number }) {
  return (
    <LoadBlock
      companyId={companyId}
      kind="ausn"
      title="Налог АУСН из 1С"
      about="Сумму считает налоговая, берётся она из регистра «Налоговые начисления АУСН». Сначала вы увидите сумму, клиент увидит её после записи."
      button="Загрузить налог АУСН"
      empty="Платежа по налогу АУСН за этот месяц в календаре нет."
      // налог известен только за прошедший месяц
      monthsBack={1}
    />
  )
}

interface Props {
  companyId: number
  kind: 'payroll' | 'ausn'
  title: string
  about: string
  button: string
  empty: string
  monthsBack: number
}

/** Загрузка сумм за месяц из 1С: сначала просмотр, потом запись в платежи. */
function LoadBlock({ companyId, kind, title, about, button, empty, monthsBack }: Props) {
  const url = `/companies/${companyId}/${kind}`
  const state = useQuery({
    queryKey: ['payroll', companyId],
    // настроено ли подключение — общее для всех загрузок
    queryFn: () => api<{ configured: boolean }>(`/companies/${companyId}/payroll`),
    refetchOnMount: 'always',
  })
  const options = months(new Date())
  const [month, setMonth] = useState(() => options[monthsBack].value)
  const refresh = useRefreshTasks()
  const load = useMutation({
    mutationFn: (chosen: string) =>
      api<PayrollPlan>(`${url}/preview`, { method: 'POST', body: { month: chosen } }),
    onSuccess: () => write.reset(),
  })
  const write = useMutation({
    mutationFn: (plan: PayrollPlan) =>
      api<{ written: number }>(`${url}/apply`, {
        method: 'POST',
        body: {
          month: plan.month,
          amounts: changesOf(plan).map((row) => ({
            task_id: row.task_id,
            kopecks: row.new_kopecks,
          })),
        },
      }),
    onSuccess: () => {
      load.reset()
      refresh()
    },
  })

  if (state.error) return <ErrorText error={state.error} />
  if (!state.data) return null
  const plan = load.data
  const changes = plan ? changesOf(plan).length : 0

  return (
    <Card title={title}>
      {!state.data.configured ? (
        <p className="text-sm">
          Подключение к 1С не настроено. Его задаёт администратор или главный бухгалтер.
        </p>
      ) : (
        <>
          <p className="text-sm text-slate-500 dark:text-slate-400">{about}</p>
          <div className="flex flex-wrap items-end gap-2">
            <Select
              label="Месяц начисления"
              value={month}
              disabled={load.isPending || write.isPending}
              onChange={(event) => {
                setMonth(event.target.value)
                load.reset()
                write.reset()
              }}
            >
              {options.map((option) => (
                <option key={option.value} value={option.value}>
                  {option.label}
                </option>
              ))}
            </Select>
            <Button disabled={load.isPending || write.isPending} onClick={() => load.mutate(month)}>
              {load.isPending ? 'Читаем 1С…' : button}
            </Button>
          </div>
          <ErrorText error={load.error ?? write.error} />
          {write.data && (
            <Alert kind="success">
              Суммы записаны, платежей изменено: {write.data.written}. Клиент уже видит их в своих
              задачах.
            </Alert>
          )}
          {plan?.warnings.map((warning) => (
            <Alert key={warning} kind="warning">
              {warning}
            </Alert>
          ))}
          {plan && plan.rows.length === 0 && <Alert kind="warning">{empty}</Alert>}
          {plan && plan.rows.length > 0 && (
            <>
              <ul className="divide-y divide-slate-200 text-sm dark:divide-slate-700">
                {plan.rows.map((row) => (
                  <Line key={row.task_id} row={row} />
                ))}
              </ul>
              {changes === 0 ? (
                <Alert kind="info">Менять нечего.</Alert>
              ) : (
                <Button disabled={write.isPending} onClick={() => write.mutate(plan)}>
                  {write.isPending ? 'Записываем…' : `Записать суммы (${changes})`}
                </Button>
              )}
            </>
          )}
        </>
      )}
    </Card>
  )
}

function Line({ row }: { row: PayrollRow }) {
  const current = row.current_kopecks
  return (
    <li className="flex flex-wrap items-baseline justify-between gap-x-3 py-2">
      <span className="min-w-0">
        <Link to={`/tasks/${row.task_id}`} className="font-medium text-blue-600 underline">
          {row.title}
        </Link>
        <span className="block text-slate-500 dark:text-slate-400">
          срок {formatDate(row.due_date)} · {row.source}
        </span>
        {row.note && <span className="block text-amber-700 dark:text-amber-300">{row.note}</span>}
      </span>
      <span className="ml-auto text-right tabular-nums">
        {row.new_kopecks === null ? (
          <span className="text-slate-500 dark:text-slate-400">
            в 1С нет суммы
            {current !== null && ` · остаётся ${formatKopecks(current)}`}
          </span>
        ) : row.kept ? (
          <span className="text-amber-700 dark:text-amber-300">
            Не меняется: {row.kept}
            <span className="block">
              {current !== null && `сейчас ${formatKopecks(current)}, `}в 1С{' '}
              {formatKopecks(row.new_kopecks)}
            </span>
          </span>
        ) : (
          <span className="font-semibold">
            {current !== null && current !== row.new_kopecks && `${formatKopecks(current)} → `}
            {formatKopecks(row.new_kopecks)}
            {current === row.new_kopecks && (
              <span className="block font-normal text-slate-500 dark:text-slate-400">
                без изменений
              </span>
            )}
          </span>
        )}
      </span>
    </li>
  )
}
