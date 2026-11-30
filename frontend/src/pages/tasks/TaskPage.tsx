import { useMutation, useQuery } from '@tanstack/react-query'
import { useState } from 'react'
import { Link, useLocation, useNavigate, useParams } from 'react-router'

import Attachments from '../../components/Attachments'
import TextArea from '../../components/TextArea'
import { Alert, Button, Card, Checkbox, ErrorText, Field } from '../../components/ui'
import { api } from '../../lib/api'
import { formatDate, formatKopecks, parseRubles, toRublesText } from '../../lib/company'
import { formatDateTime } from '../../lib/format'
import { canEdit, ROLE_NAMES } from '../../lib/roles'
import {
  KIND_NAMES,
  STATUS_NAMES,
  canPostpone, statusesFor,
  type TaskDetail,
  type TaskStatus,
  todayIso,
  toneOf,
} from '../../lib/tasks'
import type { Role, User } from '../../lib/types'
import { useBulkStatus, useRefreshTasks } from '../../lib/useTasks'
import { useWide } from '../../lib/useWide'

export default function TaskPage({ user }: { user: User }) {
  const id = Number(useParams().id)
  const task = useQuery({
    queryKey: ['task', id],
    queryFn: () => api<TaskDetail>(`/tasks/${id}`),
    refetchOnMount: 'always',
  })
  const navigate = useNavigate()

  return (
    <div className="space-y-4">
      <button type="button" onClick={() => navigate(-1)} className="text-sm text-blue-600 underline">
        ← Назад
      </button>
      <ErrorText error={task.error} />
      {task.data && <Loaded key={id} task={task.data} editable={canEdit(user.role)} />}
    </div>
  )
}

function Loaded({ task, editable }: { task: TaskDetail; editable: boolean }) {
  const refresh = useRefreshTasks()
  const navigate = useNavigate()
  const status = useMutation({
    mutationFn: (value: TaskStatus) =>
      api(`/tasks/${task.id}`, { method: 'PATCH', body: { status: value } }),
    onSuccess: refresh,
  })
  const resetDue = useMutation({
    mutationFn: () => api(`/tasks/${task.id}`, { method: 'PATCH', body: { reset_due: true } }),
    onSuccess: refresh,
  })
  const postpone = useMutation({
    mutationFn: () => api(`/tasks/${task.id}/postpone`, { method: 'POST' }),
    onSuccess: refresh,
  })
  const remove = useMutation({
    mutationFn: () => api(`/tasks/${task.id}`, { method: 'DELETE' }),
    onSuccess: () => {
      refresh()
      navigate(-1)
    },
  })
  const overdue = toneOf(task, todayIso()) === 'overdue'
  const deletable =
    task.source === 'custom' &&
    !task.recurring_reminder_id &&
    !task.signature_id &&
    !task.demand_id &&
    !task.rosstat_form_id

  return (
    <div className="grid items-start gap-4 lg:grid-cols-2">
      <div className="min-w-0 space-y-4">
      <Card title={task.title}>
        <p className="text-sm">
          {task.company_id ? (
            <Link to={`/companies/${task.company_id}`} className="text-blue-600 underline">
              {task.company_name}
            </Link>
          ) : (
            task.company_name
          )}
          {` · ${KIND_NAMES[task.kind]}`}
        </p>
        <p>
          Срок: <strong>{formatDate(task.due_date)}</strong>
          {task.due_date !== task.original_due_date &&
            ` (по закону или расписанию ${formatDate(task.original_due_date)}${task.due_overridden ? ', изменён вручную' : ', перенесён с выходного'})`}
        </p>
        {overdue && <Alert kind="error">Срок прошёл.</Alert>}
        {task.status === 'planned' && task.before_start && (
          <Alert>
            Срок раньше начала ведения календаря: задача не считается пропущенной. Суммы и
            отметки менять можно.
          </Alert>
        )}
        {task.description && <p className="text-sm">{task.description}</p>}
        <p className="text-sm">
          Статус: <strong>{STATUS_NAMES[task.status]}</strong>
          {task.status_changed_at && (
            <span className="text-slate-500 dark:text-slate-400">
              {' — '}
              {task.status_changed_by_role === 'system'
                ? 'выставлен автоматически'
                : `${task.status_changed_by_name} (${ROLE_NAMES[task.status_changed_by_role as Role]})`}
              , {formatDateTime(task.status_changed_at)}
            </span>
          )}
        </p>
        {editable && (
          <div className="flex flex-wrap gap-2">
            {statusesFor(task.kind)
              .filter((value) => value !== task.status)
              .map((value) => (
                <Button
                  key={value}
                  variant={value === 'paid' || value === 'done' ? 'primary' : 'secondary'}
                  disabled={status.isPending}
                  onClick={() => status.mutate(value)}
                >
                  {value === 'planned' ? 'Вернуть в план' : STATUS_NAMES[value]}
                </Button>
              ))}
            {canPostpone(task) && (
              <Button
                variant="secondary"
                disabled={postpone.isPending}
                onClick={() => postpone.mutate()}
              >
                Перенести на 1 день
              </Button>
            )}
            {task.due_overridden && (
              <Button variant="secondary" onClick={() => resetDue.mutate()}>
                {task.postponed_from ? 'Отменить перенос' : 'Вернуть исходный срок'}
              </Button>
            )}
          </div>
        )}
        {task.postponed_from && (
          <p className="text-sm text-amber-700 dark:text-amber-300">
            Выплата перенесена с {formatDate(task.postponed_from)}
          </p>
        )}
        <ErrorText error={status.error ?? resetDue.error ?? postpone.error ?? remove.error} />
      </Card>

      {task.signature_id && (
        <Alert>
          Напоминание об ЭЦП: срок и владелец меняются в карточке компании, вкладка «ЭЦП».
        </Alert>
      )}
      {task.demand_id && (
        <Alert>
          Задача по требованию инспекции: сроки, сумма и документ — в{' '}
          <Link to={`/demands/${task.demand_id}`} className="underline">
            карточке требования
          </Link>
          .
        </Alert>
      )}
      {task.rosstat_form_id && (
        <Alert>
          Форма статистики из перечня Росстата: он обновляется поиском по ИНН, вкладка
          «Росстат» в карточке компании.
        </Alert>
      )}
      {task.nds_parts.length > 0 && <NdsBlock task={task} editable={editable} />}
      {task.kind === 'payment' && <Attachments taskId={task.id} />}
      {task.source === 'rule' && (
        <p className="text-sm text-slate-500 dark:text-slate-400">
          Основание: {task.source_ref}. Сроки сформированы автоматически, итоговое решение — за
          бухгалтером.
        </p>
      )}
      </div>

      <div className="min-w-0 space-y-4">
      {editable ? (
        <EditForm key={JSON.stringify(editableFields(task))} task={task} />
      ) : (
        <Card title="Сумма и комментарии">
          {usesAmount(task) && (
            <p className="text-sm">
              Сумма:{' '}
              {task.amount_kopecks == null ? 'не указана' : formatKopecks(task.amount_kopecks)}
            </p>
          )}
          <p className="text-sm">Внутренний комментарий: {task.comment || '—'}</p>
          <p className="text-sm">Комментарий для клиента: {task.client_note || '—'}</p>
          <p className="text-sm">
            Клиент {task.client_visible ? 'видит' : 'не видит'} задачу.
          </p>
        </Card>
      )}

      {editable && deletable && (
        <Button
          variant="danger"
          onClick={() => {
            if (window.confirm('Удалить задачу?')) remove.mutate()
          }}
        >
          Удалить задачу
        </Button>
      )}
      </div>
    </div>
  )
}

/** У платежей по правилам без суммы (НДФЛ, взносы, зарплата) сумму не заполняют. */
function usesAmount(task: TaskDetail) {
  return task.source !== 'rule' || task.needs_amount || task.amount_kopecks != null
}

function editableFields(task: TaskDetail) {
  return {
    title: task.title,
    description: task.description,
    due_date: task.due_date,
    amount: toRublesText(task.amount_kopecks),
    comment: task.comment,
    client_note: task.client_note,
    client_visible: task.client_visible,
  }
}

function EditForm({ task }: { task: TaskDetail }) {
  const initial = editableFields(task)
  const [form, setForm] = useState(initial)
  const refresh = useRefreshTasks()
  const navigate = useNavigate()
  const location = useLocation()
  const wide = useWide()
  const change = (patch: Partial<typeof form>) => setForm({ ...form, ...patch })
  // эти поля меняются через подпись или требование
  const owned = !!task.signature_id || !!task.demand_id || !!task.rosstat_form_id
  const hasAmount =
    !task.demand_id && (task.kind === 'payment' || task.kind === 'other') && usesAmount(task)
  const kopecks = parseRubles(form.amount)
  // отправляются только изменённые поля: сумма и срок иначе стали бы «ручными»
  const changed = Object.fromEntries(
    Object.entries(form).filter(([key, value]) => value !== initial[key as keyof typeof form]),
  )
  const body: Record<string, unknown> = { ...changed }
  if ('amount' in body) {
    delete body.amount
    body.amount_kopecks = kopecks
  }
  const save = useMutation({
    mutationFn: () => api(`/tasks/${task.id}`, { method: 'PATCH', body }),
    onSuccess: () => {
      refresh()
      // назад к списку, из которого открыли задачу (с его отбором), иначе — в «Задачи»
      const from = (location.state as { from?: string } | null)?.from
      void navigate(from ?? (wide ? '/tasks' : '/'), {
        replace: true,
        state: { saved: form.title },
      })
    },
  })

  return (
    <Card title="Изменить">
      {task.source === 'custom' && !owned && (
        <>
          <Field label="Название" value={form.title} onChange={(e) => change({ title: e.target.value })} />
          <TextArea label="Описание" value={form.description} onChange={(description) => change({ description })} />
        </>
      )}
      {!owned && (
        <Field
          label="Срок"
          type="date"
          value={form.due_date}
          onChange={(event) => change({ due_date: event.target.value })}
        />
      )}
      {hasAmount && (
        <Field
          label="Сумма, ₽"
          inputMode="decimal"
          value={form.amount}
          hint={task.amount_overridden ? 'Введена вручную: пересчёт НДС её не меняет' : undefined}
          onChange={(event) => change({ amount: event.target.value })}
        />
      )}
      {kopecks === undefined && <Alert kind="error">Сумма — число, например 36 000,50.</Alert>}
      <TextArea
        label="Внутренний комментарий (клиент не видит)"
        value={form.comment}
        onChange={(comment) => change({ comment })}
      />
      <TextArea
        label="Комментарий для клиента"
        value={form.client_note}
        onChange={(client_note) => change({ client_note })}
      />
      {task.company_id !== null && !owned && (
        <Checkbox
          label="Клиент видит задачу"
          checked={form.client_visible}
          onChange={(client_visible) => change({ client_visible })}
        />
      )}
      <ErrorText error={save.error} />
      <Button
        disabled={
          Object.keys(changed).length === 0 ||
          kopecks === undefined ||
          !form.due_date ||
          save.isPending
        }
        onClick={() => save.mutate()}
      >
        Сохранить
      </Button>
    </Card>
  )
}

function NdsBlock({ task, editable }: { task: TaskDetail; editable: boolean }) {
  const refresh = useRefreshTasks()
  const [total, setTotal] = useState('')
  const kopecks = parseRubles(total)
  const split = useMutation({
    mutationFn: () =>
      api(`/tasks/nds/${task.company_id}/${task.period_key}`, {
        method: 'PUT',
        body: { amount_kopecks: kopecks },
      }),
    onSuccess: () => {
      setTotal('')
      refresh()
    },
  })
  const payAll = useBulkStatus(() => {})
  const unpaid = task.nds_parts.filter((part) => part.status === 'planned')

  return (
    <Card title="НДС за квартал: три платежа">
      <ul className="text-sm">
        {task.nds_parts.map((part) => (
          <li key={part.id}>
            <Link
              to={`/tasks/${part.id}`}
              replace
              className={part.id === task.id ? 'font-semibold' : 'text-blue-600 underline'}
            >
              Платёж {part.part}
            </Link>
            {` — ${formatDate(part.due_date)}, ${part.amount_kopecks == null ? 'сумма не указана' : formatKopecks(part.amount_kopecks)}, ${STATUS_NAMES[part.status]}`}
            {part.amount_overridden && ' (сумма вручную)'}
          </li>
        ))}
      </ul>
      {editable && (
        <>
          <Link to="/declarations" className="block text-sm text-blue-600 underline">
            Взять сумму из декларации (XML)
          </Link>
          <Field
            label="Сумма НДС за весь квартал, ₽"
            inputMode="decimal"
            value={total}
            hint="Три равные части, каждая округляется до рубля вверх. Оплаченные и исправленные вручную не меняются."
            onChange={(event) => setTotal(event.target.value)}
          />
          {kopecks === undefined && <Alert kind="error">Сумма — число, например 36 000,50.</Alert>}
          <div className="flex flex-wrap gap-2">
            <Button disabled={kopecks == null || split.isPending} onClick={() => split.mutate()}>
              Разделить на три платежа
            </Button>
            {unpaid.length > 0 && (
              <Button
                variant="secondary"
                disabled={payAll.isPending}
                onClick={() => {
                  if (window.confirm(`Отметить оплаченными частей: ${unpaid.length}?`)) {
                    payAll.mutate({ ids: unpaid.map((part) => part.id), status: 'paid' })
                  }
                }}
              >
                Отметить все части оплаченными
              </Button>
            )}
          </div>
          <ErrorText error={split.error ?? payAll.error} />
        </>
      )}
    </Card>
  )
}
