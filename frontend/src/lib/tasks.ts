export type TaskKind = 'payment' | 'report' | 'notice' | 'other'
export type TaskStatus = 'planned' | 'done' | 'paid' | 'not_required'

export const KIND_NAMES: Record<TaskKind, string> = {
  payment: 'Платёж',
  report: 'Отчёт',
  notice: 'Уведомление',
  other: 'Другое',
}

export const STATUS_NAMES: Record<TaskStatus, string> = {
  planned: 'Запланировано',
  paid: 'Оплачено',
  done: 'Сдано',
  not_required: 'Не требуется',
}

export interface Task {
  id: number
  company_id: number | null
  company_name: string
  kind: TaskKind
  title: string
  due_date: string
  amount_kopecks: number | null
  status: TaskStatus
  client_note: string
  /** Внутренний комментарий: клиенту не отдаётся. */
  comment?: string
  source_ref: string
  source: 'rule' | 'custom'
  needs_amount: boolean
  can_mark_paid: boolean
  can_unmark_paid: boolean
  has_files?: boolean
  /** Срок раньше начала ведения календаря: не просрочка. */
  before_start?: boolean
  /** Задача по требованию инспекции; клиенту не отдаётся. */
  demand_id?: number | null
  /** Срок сдачи формы Росстата. */
  rosstat_form_id?: number | null
  /** Выплата перенесена на более поздний день: прежний срок. */
  postponed_from?: string | null
  rule_code?: string | null
  /** «Что сделать» и «за какой период» из налогового правила; клиенту не отдаются. */
  action_title?: string
  period_label?: string
}

export interface NdsPart {
  id: number
  part: number
  due_date: string
  amount_kopecks: number | null
  amount_overridden: boolean
  status: TaskStatus
}

export interface TaskDetail extends Task {
  rule_code: string | null
  period_key: string | null
  part: number
  description: string
  original_due_date: string
  due_overridden: boolean
  amount_overridden: boolean
  client_visible: boolean
  comment: string
  status_changed_at: string | null
  status_changed_by_name: string
  status_changed_by_role: string | null
  recurring_reminder_id: number | null
  signature_id?: number | null
  nds_parts: NdsPart[]
}

export interface TaskListResponse {
  items: Task[]
  total: number
  today: string
}

/** Что нужно сделать и что сделано, по типам задач. */
const CLIENT_STATUS: Record<TaskKind, [string, string]> = {
  payment: ['К оплате', 'Оплачено ✓'],
  notice: ['Сдать уведомление', 'Уведомление сдано ✓'],
  report: ['Сдать отчёт', 'Отчёт сдан ✓'],
  other: ['Запланировано', 'Выполнено ✓'],
}

/** Как статус называется для клиента. */
export function clientStatus(task: Pick<Task, 'kind' | 'status'>): string {
  if (task.status === 'not_required') return 'Не требуется'
  // платёж и сдача документов называются по-разному, чтобы их нельзя было спутать
  const [planned, completed] = CLIENT_STATUS[task.kind]
  if (task.status === 'planned') return planned
  return task.status === 'paid' ? 'Оплачено ✓' : completed
}

/** Статусы, применимые к задаче такого типа (так же проверяет сервер). */
export const statusesFor = (kind: TaskKind): TaskStatus[] => [
  'planned',
  kind === 'payment' ? 'paid' : 'done',
  'not_required',
]

/** Зарплату и аванс можно перенести на следующий рабочий день. */
export const canPostpone = (task: Pick<Task, 'status' | 'rule_code'>) =>
  task.status === 'planned' &&
  (task.rule_code === 'salary_advance' || task.rule_code === 'salary_payment')

export type Tone = 'overdue' | 'planned' | 'closed' | 'skipped' | 'history'

/** Срок прошёл, а задача не выполнена и относится к тому, что ведётся в календаре. */
export const isOverdue = (
  task: Pick<Task, 'status' | 'due_date' | 'before_start'>,
  today: string,
) => toneOf(task, today) === 'overdue'

export function toneOf(
  task: Pick<Task, 'status' | 'due_date' | 'before_start'>,
  today: string,
): Tone {
  if (task.status === 'not_required') return 'skipped'
  if (task.status !== 'planned') return 'closed'
  if (task.before_start) return 'history'
  return task.due_date < today ? 'overdue' : 'planned'
}

const moscowDate = new Intl.DateTimeFormat('en-CA', { timeZone: 'Europe/Moscow' })

/** Сегодняшняя дата по Москве в виде ГГГГ-ММ-ДД. */
export const todayIso = (now = new Date()) => moscowDate.format(now)

export function addDays(iso: string, days: number): string {
  const date = new Date(`${iso}T00:00:00Z`)
  date.setUTCDate(date.getUTCDate() + days)
  return date.toISOString().slice(0, 10)
}

export function addMonths(month: string, delta: number): string {
  const [year, number] = month.split('-').map(Number)
  return new Date(Date.UTC(year, number - 1 + delta, 1)).toISOString().slice(0, 7)
}

/** Недели месяца с понедельника; null — клетки соседних месяцев. */
export function monthGrid(month: string): (string | null)[][] {
  const first = `${month}-01`
  const offset = (new Date(`${first}T00:00:00Z`).getUTCDay() + 6) % 7
  const cells: (string | null)[] = Array<null>(offset).fill(null)
  for (let day = first; day.startsWith(month); day = addDays(day, 1)) cells.push(day)
  while (cells.length % 7) cells.push(null)
  return Array.from({ length: cells.length / 7 }, (_, week) => cells.slice(week * 7, week * 7 + 7))
}

export const monthEnd = (month: string) => addDays(`${addMonths(month, 1)}-01`, -1)

export function monthTitle(month: string): string {
  const text = new Intl.DateTimeFormat('ru-RU', {
    month: 'long',
    year: 'numeric',
    timeZone: 'UTC',
  }).format(new Date(`${month}-01T00:00:00Z`))
  return text.charAt(0).toUpperCase() + text.slice(1)
}

/** Прошлый месяц целиком — за него отчёт нужен чаще всего. */
export function previousMonth(today: string) {
  const month = addMonths(today.slice(0, 7), -1)
  return { from: `${month}-01`, to: addDays(`${today.slice(0, 7)}-01`, -1) }
}

/** plural(3, ['задача', 'задачи', 'задач']) → «задачи». */
export function plural(count: number, [one, few, many]: [string, string, string]): string {
  const tens = count % 100
  const units = count % 10
  if (units === 1 && tens !== 11) return one
  return units >= 2 && units <= 4 && (tens < 12 || tens > 14) ? few : many
}

export const tasksWord = (count: number) => plural(count, ['задача', 'задачи', 'задач'])

export const daysBetween = (from: string, to: string) =>
  Math.round((Date.parse(`${to}T00:00:00Z`) - Date.parse(`${from}T00:00:00Z`)) / 86_400_000)

/** «сегодня», «завтра», «через 3 дня», «2 дня назад». */
export function relativeDay(date: string, today: string): string {
  const days = daysBetween(today, date)
  if (days === 0) return 'сегодня'
  if (days === 1) return 'завтра'
  if (days === -1) return 'вчера'
  const count = Math.abs(days)
  const word = `${count} ${plural(count, ['день', 'дня', 'дней'])}`
  return days > 0 ? `через ${word}` : `${word} назад`
}

/** «Пн, 30 ноября»; год добавляется, если он не текущий. */
export function dayTitle(date: string, today: string): string {
  const text = new Intl.DateTimeFormat('ru-RU', {
    weekday: 'short',
    day: 'numeric',
    month: 'long',
    year: date.slice(0, 4) === today.slice(0, 4) ? undefined : 'numeric',
    timeZone: 'UTC',
  }).format(new Date(`${date}T00:00:00Z`))
  return text.charAt(0).toUpperCase() + text.slice(1).replace(' г.', '')
}
