import { useMutation } from '@tanstack/react-query'
import { Link } from 'react-router'

import { Button, ErrorText } from '../../components/ui'
import { api } from '../../lib/api'
import { formatDate, formatKopecks } from '../../lib/company'
import {
  clientStatus,
  daysBetween,
  dayTitle,
  relativeDay,
  type Task,
  toneOf,
} from '../../lib/tasks'
import { TONE_STYLES } from '../../lib/toneStyles'
import { useRefreshTasks } from '../../lib/useTasks'

const DOCUMENT_STYLE = 'bg-violet-100 text-violet-800 dark:bg-violet-950 dark:text-violet-200'

/** Красным — прошедший срок, жёлтым — сегодня и завтра. */
function leftColor(due: string, today: string): string {
  const days = daysBetween(today, due)
  if (days < 0) return 'text-red-700 dark:text-red-400'
  return days <= 1 ? 'text-amber-700 dark:text-amber-300' : 'text-slate-500 dark:text-slate-400'
}

const LIST =
  'divide-y divide-slate-100 overflow-hidden rounded-xl border border-slate-200 bg-white dark:divide-slate-800 dark:border-slate-800 dark:bg-slate-900'

/** Задачи глазами клиента по дням: что, сколько, до какого числа и оплачено ли. */
export default function ClientTasks({ tasks, today }: { tasks: Task[]; today: string }) {
  if (tasks.length === 0) return <p className="px-1 text-sm">Ничего нет.</p>
  // порядок задаёт вызывающий: в истории новые сверху
  const days = [...new Set(tasks.map((task) => task.due_date))]
  return (
    <div className="space-y-4">
      {days.map((date) => {
        const items = tasks.filter((task) => task.due_date === date)
        // сколько осталось — только если на эту дату есть что-то предстоящее или пропущенное
        const waiting = items.some((task) => ['planned', 'overdue'].includes(toneOf(task, today)))
        return (
          <section key={date} className="space-y-2">
            <div className="flex flex-wrap items-baseline gap-x-2 px-1">
              <h3 className="font-semibold">{dayTitle(date, today)}</h3>
              {waiting && (
                <span className={`text-sm font-medium ${leftColor(date, today)}`}>
                  {relativeDay(date, today)}
                </span>
              )}
            </div>
            <ul className={LIST}>
              {items.map((task) => (
                <ClientTask key={task.id} task={task} today={today} />
              ))}
            </ul>
          </section>
        )
      })}
    </div>
  )
}

function ClientTask({ task, today }: { task: Task; today: string }) {
  const refresh = useRefreshTasks()
  const act = useMutation({
    mutationFn: (action: 'mark-paid' | 'unmark-paid') =>
      api(`/tasks/${task.id}/${action}`, { method: 'POST' }),
    onSettled: refresh,
  })
  const tone = toneOf(task, today)

  return (
    <li className="space-y-2 p-3">
      <Link to={`/tasks/${task.id}`} className="block">
        <span className="block font-medium break-words">{task.title}</span>
        {task.amount_kopecks != null && (
          <span className="block text-lg font-semibold tabular-nums">
            {formatKopecks(task.amount_kopecks)}
          </span>
        )}
        <span className="block text-sm text-slate-500 dark:text-slate-400">
          {task.company_name}
        </span>
      </Link>
      {task.status === 'planned' && task.postponed_from && (
        <p className="text-sm text-amber-700 dark:text-amber-300">
          Перенесено с {formatDate(task.postponed_from)}
        </p>
      )}
      {task.client_note && <p className="text-sm break-words">{task.client_note}</p>}
      <div className="flex flex-wrap items-center gap-2">
        <span
          className={`rounded-full px-2 py-0.5 text-xs ${
            // ещё не сданное отличается цветом от ещё не оплаченного
            tone === 'planned' && task.kind !== 'payment' ? DOCUMENT_STYLE : TONE_STYLES[tone]
          }`}
        >
          {tone === 'overdue' && task.kind === 'payment'
            ? 'Срок прошёл'
            : tone === 'history'
              ? 'Прошлый период'
              : clientStatus(task)}
        </span>
        {task.can_mark_paid && (
          <Button
            disabled={act.isPending}
            onClick={() => {
              if (window.confirm(`Отметить оплаченным: ${task.title}?`)) act.mutate('mark-paid')
            }}
          >
            Оплатил
          </Button>
        )}
        {task.can_unmark_paid && (
          <Button
            variant="secondary"
            disabled={act.isPending}
            onClick={() => act.mutate('unmark-paid')}
          >
            Отменить отметку
          </Button>
        )}
        {task.kind === 'payment' &&
          (task.can_mark_paid || task.can_unmark_paid || task.has_files) && (
            <Link to={`/tasks/${task.id}`} className="text-sm text-blue-600 underline">
              📎 {task.has_files ? 'Платёжка приложена' : 'Приложить платёжку'}
            </Link>
          )}
      </div>
      <ErrorText error={act.error} />
    </li>
  )
}
