import { addDays, type TaskKind, type TaskStatus } from '../../lib/tasks'

export interface MatrixColumn {
  key: string
  title: string
  kind: TaskKind
  due_date: string
  /** Платёж из своей задачи или напоминания: аренда и т. п. */
  own_payment: boolean
}

export interface MatrixCell {
  company_id: number
  column: string
  task_id: number
  status: TaskStatus
  due_date: string
  amount_kopecks: number | null
  before_start: boolean
  postponed: boolean
}

export interface Matrix {
  today: string
  columns: MatrixColumn[]
  companies: { id: number; name: string; entity_type: 'ooo' | 'ip' }[]
  cells: MatrixCell[]
}

export type EntityChoice = 'all' | 'ooo' | 'ip'

export const ENTITY_CHOICES: Record<EntityChoice, string> = {
  all: 'Все компании',
  ooo: 'Только ООО',
  ip: 'Только ИП',
}

export type Show = 'all' | 'documents' | 'payments'

export const SHOW_NAMES: Record<Show, string> = {
  all: 'Отчёты и платежи',
  documents: 'Только отчёты и уведомления',
  payments: 'Только платежи',
}

export const matches = (show: Show, kind: TaskKind) =>
  show === 'all' ||
  (show === 'payments' ? kind === 'payment' : kind === 'report' || kind === 'notice')

export type Period = 'near' | 'this' | 'previous' | 'next'

export const PERIOD_NAMES: Record<Period, string> = {
  near: 'Ближайшие месяцы',
  this: 'Этот год',
  previous: 'Прошлый год',
  next: 'Следующий год',
}

export function periodDates(period: Period, today: string): { from: string; to: string } {
  // вперёд на пять месяцев: с конца года видны годовые отчёты марта и апреля
  if (period === 'near') return { from: addDays(today, -45), to: addDays(today, 150) }
  const year = Number(today.slice(0, 4)) + { this: 0, previous: -1, next: 1 }[period]
  return { from: `${year}-01-01`, to: `${year}-12-31` }
}
