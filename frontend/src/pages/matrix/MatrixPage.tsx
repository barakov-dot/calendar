import { useQuery } from '@tanstack/react-query'
import { useEffect, useRef, useState } from 'react'
import { Link, useSearchParams } from 'react-router'

import { Button, ErrorText, Field, Select } from '../../components/ui'
import { api } from '../../lib/api'
import { formatDate, formatKopecks } from '../../lib/company'
import { monthTitle, STATUS_NAMES, todayIso, type Tone, toneOf } from '../../lib/tasks'
import {
  matches,
  type Matrix,
  type MatrixCell,
  type MatrixColumn,
  type Period,
  PERIOD_NAMES,
  periodDates,
  type Show,
  SHOW_NAMES,
} from './matrix'

const CELL: Record<Tone, string> = {
  closed: 'bg-green-300 text-green-950 dark:bg-green-800 dark:text-green-50',
  overdue: 'bg-red-400 text-red-950 dark:bg-red-800 dark:text-red-50',
  planned: 'bg-blue-100 text-blue-900 dark:bg-blue-950 dark:text-blue-200',
  skipped: 'text-green-700 dark:text-green-400',
  history: 'bg-slate-200 text-slate-500 dark:bg-slate-700 dark:text-slate-300',
}
const MARK: Record<Tone, string> = {
  closed: '✓',
  overdue: '!',
  planned: '',
  skipped: '✕',
  history: '',
}
const NAMES: Record<Tone, string> = {
  closed: 'выполнено',
  overdue: 'не сдано',
  planned: 'запланировано',
  skipped: 'не требуется',
  history: 'до начала ведения',
}

const HEAD = 'border-r border-b border-slate-200 bg-white dark:border-slate-700 dark:bg-slate-900'

/** Организации по строкам, сроки по столбцам: что сдано, что нет и что впереди. */
export default function MatrixPage() {
  const [params, setParams] = useSearchParams()
  const period = (
    Object.keys(PERIOD_NAMES).includes(params.get('period') ?? '') ? params.get('period') : 'near'
  ) as Period
  const show = (
    Object.keys(SHOW_NAMES).includes(params.get('show') ?? '') ? params.get('show') : 'all'
  ) as Show
  const change = (key: string, value: string) =>
    setParams(
      (before) => {
        const next = new URLSearchParams(before)
        next.set(key, value)
        return next
      },
      { replace: true },
    )
  const [search, setSearch] = useState('')
  const dates = periodDates(period, todayIso())
  const matrix = useQuery({
    // отметки задач обновляют и таблицу
    queryKey: ['tasks', 'matrix', dates.from, dates.to],
    queryFn: () => api<Matrix>(`/matrix?from=${dates.from}&to=${dates.to}`),
    refetchOnMount: 'always',
  })

  return (
    <div className="space-y-3">
      <h1 className="text-2xl font-bold">Сводная таблица</h1>
      <div className="grid grid-cols-2 gap-3 sm:grid-cols-3">
        <div className="col-span-2 sm:col-span-1">
          <Field
            label="Организация"
            type="search"
            value={search}
            onChange={(event) => setSearch(event.target.value)}
          />
        </div>
        <Select
          label="Показывать"
          value={show}
          onChange={(event) => change('show', event.target.value)}
        >
          {Object.entries(SHOW_NAMES).map(([key, name]) => (
            <option key={key} value={key}>
              {name}
            </option>
          ))}
        </Select>
        <Select
          label="Период"
          value={period}
          onChange={(event) => change('period', event.target.value)}
        >
          {Object.entries(PERIOD_NAMES).map(([key, name]) => (
            <option key={key} value={key}>
              {name}
            </option>
          ))}
        </Select>
      </div>
      <ErrorText error={matrix.error} />
      {matrix.isPending && <p className="text-sm">Загружаем…</p>}
      {matrix.data && (
        <Table
          // новый период и отбор снова начинаются с сегодняшнего дня
          key={`${period} ${show}`}
          data={matrix.data}
          show={show}
          search={search.trim().toLowerCase()}
        />
      )}
    </div>
  )
}

function Table({ data, show, search }: { data: Matrix; show: Show; search: string }) {
  const columns = data.columns.filter((column) => matches(show, column.kind))
  const companies = data.companies.filter((item) => item.name.toLowerCase().includes(search))
  const cells = new Map<string, MatrixCell[]>()
  for (const cell of data.cells) {
    const key = `${cell.company_id} ${cell.column}`
    cells.set(key, [...(cells.get(key) ?? []), cell])
  }
  // первый столбец с ещё не прошедшим сроком: от него начинается показ
  const upcoming = columns.find((column) => column.due_date >= data.today)?.key
  const months: { month: string; count: number }[] = []
  for (const column of columns) {
    const month = column.due_date.slice(0, 7)
    if (months.at(-1)?.month === month) months[months.length - 1].count += 1
    else months.push({ month, count: 1 })
  }

  const box = useRef<HTMLDivElement>(null)
  const mark = useRef<HTMLTableCellElement>(null)
  useEffect(() => {
    const container = box.current
    const target = mark.current
    if (!container || !target) return
    // слева остаются названия и, сколько помещается, пара прошедших столбцов
    const names = container.querySelector('th')?.offsetWidth ?? 0
    const room = container.clientWidth - names - target.offsetWidth
    const before = Math.max(0, Math.min(target.offsetWidth * 2, room))
    container.scrollLeft = target.offsetLeft - names - before
  }, [])
  const scroll = (direction: number) =>
    box.current?.scrollBy?.({
      left: direction * box.current.clientWidth * 0.7,
      behavior: 'smooth',
    })

  if (data.companies.length === 0) return <p className="text-sm">Организаций пока нет.</p>
  if (columns.length === 0) return <p className="text-sm">В этом периоде задач нет.</p>

  return (
    <div className="space-y-2">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <ul className="flex flex-wrap gap-2 text-xs">
          {(Object.keys(NAMES) as Tone[]).map((tone) => (
            <li
              key={tone}
              className={`rounded border border-slate-200 px-2 py-0.5 dark:border-slate-700 ${CELL[tone]}`}
            >
              {MARK[tone]} {NAMES[tone]}
            </li>
          ))}
        </ul>
        <div className="flex gap-2">
          <Button variant="secondary" aria-label="Прокрутить влево" onClick={() => scroll(-1)}>
            ←
          </Button>
          <Button variant="secondary" aria-label="Прокрутить вправо" onClick={() => scroll(1)}>
            →
          </Button>
        </div>
      </div>
      <div
        ref={box}
        className="relative max-h-[calc(100dvh-15rem)] min-h-64 overflow-auto rounded-xl border border-slate-200 bg-white dark:border-slate-700 dark:bg-slate-900"
      >
        <table className="w-max border-separate border-spacing-0 text-sm">
          <thead className="sticky top-0 z-20">
            <tr>
              <th
                rowSpan={2}
                className={`sticky left-0 z-30 w-28 min-w-28 p-2 text-left align-bottom font-medium sm:w-56 sm:min-w-56 ${HEAD}`}
              >
                Организация
              </th>
              {months.map(({ month, count }) => (
                <th
                  key={month}
                  colSpan={count}
                  className={`px-2 py-1 text-left text-xs font-medium text-slate-500 dark:text-slate-400 ${HEAD}`}
                >
                  {/* название месяца не уезжает, пока видны его столбцы */}
                  <span className="sticky left-30 sm:left-58">{monthTitle(month)}</span>
                </th>
              ))}
            </tr>
            <tr>
              {columns.map((column) => (
                <ColumnHead
                  key={column.key}
                  column={column}
                  today={data.today}
                  cellRef={column.key === upcoming ? mark : undefined}
                />
              ))}
            </tr>
          </thead>
          <tbody>
            {companies.map((company) => (
              <tr key={company.id}>
                <th
                  scope="row"
                  className={`sticky left-0 z-10 w-28 max-w-28 p-2 text-left font-normal break-words sm:w-56 sm:max-w-56 ${HEAD}`}
                >
                  {company.name}
                </th>
                {columns.map((column) => (
                  <td
                    key={column.key}
                    className={`h-11 border-r border-b border-slate-200 p-0 dark:border-slate-700 ${column.key === upcoming ? 'border-l-2 border-l-blue-600' : ''}`}
                  >
                    <div className="flex h-full min-h-11 flex-col">
                      {cells.get(`${company.id} ${column.key}`)?.map((cell) => (
                        <Filled
                          key={cell.task_id}
                          cell={cell}
                          today={data.today}
                          label={`${company.name}: ${column.title}`}
                        />
                      ))}
                    </div>
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
        {companies.length === 0 && <p className="p-3 text-sm">Ничего не найдено.</p>}
      </div>
    </div>
  )
}

function ColumnHead({
  column,
  today,
  cellRef,
}: {
  column: MatrixColumn
  today: string
  cellRef?: React.Ref<HTMLTableCellElement>
}) {
  return (
    <th
      ref={cellRef}
      scope="col"
      title={column.title}
      className={`w-32 max-w-32 min-w-32 p-2 text-left align-bottom font-medium ${HEAD} ${cellRef ? 'border-l-2 border-l-blue-600' : ''}`}
    >
      <span className="line-clamp-3 text-xs leading-tight">{column.title}</span>
      <span
        className={`mt-1 block text-xs tabular-nums ${column.due_date === today ? 'font-bold text-blue-700 dark:text-blue-300' : 'font-normal text-slate-500 dark:text-slate-400'}`}
      >
        {formatDate(column.due_date)}
      </span>
    </th>
  )
}

function Filled({ cell, today, label }: { cell: MatrixCell; today: string; label: string }) {
  const tone = toneOf(cell, today)
  const amount =
    cell.amount_kopecks != null && tone !== 'skipped' ? formatKopecks(cell.amount_kopecks) : null
  const text = `${label} — ${tone === 'closed' ? STATUS_NAMES[cell.status].toLowerCase() : NAMES[tone]}, срок ${formatDate(cell.due_date)}${amount ? `, ${amount}` : ''}`
  return (
    <Link
      to={`/tasks/${cell.task_id}`}
      aria-label={text}
      title={text}
      className={`flex flex-1 items-center justify-center gap-1 px-1 py-1 hover:brightness-95 ${CELL[tone]}`}
    >
      {MARK[tone] && (
        <span aria-hidden="true" className={tone === 'skipped' ? 'text-lg font-bold' : 'font-bold'}>
          {MARK[tone]}
        </span>
      )}
      {amount && <span className="text-xs whitespace-nowrap tabular-nums">{amount}</span>}
    </Link>
  )
}
