import { useRef, useState } from 'react'
import { Link } from 'react-router'

import FileDrop from '../../components/FileDrop'
import { Alert, Button, Card, Checkbox, ErrorText } from '../../components/ui'
import { api } from '../../lib/api'
import { formatDate, formatKopecks } from '../../lib/company'
import { useRefreshTasks } from '../../lib/useTasks'

interface Recognized {
  company_id: number
  company_name: string
  supplier: string
  number: string
  doc_date: string
  advance: boolean
  amount_kopecks: number
  deadline: string
  due_date: string
  task_id: number | null
  current_kopecks: number | null
  kept: string
  past: boolean
}

interface Item {
  id: number
  file: File
  status: 'reading' | 'ready' | 'writing' | 'done' | 'failed'
  chosen: boolean
  data?: Recognized
  error?: Error
}

/** Загрузка документов: счета на оплату становятся платежами организаций. */
export default function Uploads() {
  const [items, setItems] = useState<Item[]>([])
  const refresh = useRefreshTasks()
  const lastId = useRef(0)
  // по одному: два счёта с одним номером не должны записываться одновременно
  const queue = useRef(Promise.resolve())
  const enqueue = (job: () => Promise<void>) => (queue.current = queue.current.then(job))

  const update = (id: number, patch: Partial<Item>) =>
    setItems((before) => before.map((item) => (item.id === id ? { ...item, ...patch } : item)))

  const read = async ({ id, file }: Item) => {
    try {
      const data = await api<Recognized>('/documents/preview', { method: 'POST', file })
      update(id, { status: 'ready', data })
    } catch (error) {
      update(id, { status: 'failed', error: error as Error })
    }
  }

  const write = async ({ id, file }: Item) => {
    try {
      const data = await api<Recognized>('/documents/apply', { method: 'POST', file })
      update(id, { status: 'done', data })
      refresh()
    } catch (error) {
      update(id, { status: 'ready', error: error as Error })
    }
  }

  const add = (files: File[]) => {
    const added: Item[] = files.map((file) => ({
      id: ++lastId.current,
      file,
      status: 'reading',
      chosen: true,
    }))
    setItems((before) => [...added, ...before])
    for (const item of added) void enqueue(() => read(item))
  }

  const ready = items.filter((item) => item.status === 'ready' && !item.data!.kept && item.chosen)
  const busy = items.some((item) => item.status === 'reading' || item.status === 'writing')

  const writeAll = () => {
    for (const item of ready) {
      update(item.id, { status: 'writing', error: undefined })
      void enqueue(() => write(item))
    }
  }

  return (
    <div className="space-y-4">
      <h1 className="text-2xl font-bold">Загрузка</h1>
      <p className="text-sm">
        Загрузите счета на оплату и на аванс в PDF, можно сразу несколько. Организация находится по
        ИНН покупателя. В календарь платёж ставится за 3 дня до срока оплаты по счёту (выходной — на
        рабочий день раньше), клиент видит сумму. Сначала вы увидите, что будет добавлено.
      </p>
      <FileDrop
        title="Перетащите PDF сюда или нажмите, чтобы выбрать"
        hint="Нужен PDF с текстом, не скан. Файлы не сохраняются."
        accept=".pdf,application/pdf"
        onFiles={add}
      />
      {items.length > 0 && (
        <div className="flex flex-wrap gap-2">
          <Button disabled={busy || ready.length === 0} onClick={writeAll}>
            Добавить в календарь ({ready.length})
          </Button>
          <Button variant="secondary" disabled={busy} onClick={() => setItems([])}>
            Очистить список
          </Button>
        </div>
      )}
      {items.map((item) => (
        <Loaded key={item.id} item={item} onChoose={(chosen) => update(item.id, { chosen })} />
      ))}
    </div>
  )
}

function Loaded({ item, onChoose }: { item: Item; onChoose: (chosen: boolean) => void }) {
  const { file, data, status } = item
  if (!data) {
    return (
      <Card title={file.name}>
        {status === 'reading' && <p className="text-sm">Читаем файл…</p>}
        <ErrorText error={item.error ?? null} />
      </Card>
    )
  }
  return (
    <Card title={data.company_name}>
      <p className="text-sm">
        {data.supplier}: {data.advance ? 'аванс, ' : ''}счёт № {data.number} от{' '}
        {formatDate(data.doc_date)}
        <span className="block break-all text-slate-500 dark:text-slate-400">{file.name}</span>
      </p>
      <p className="text-xl font-semibold tabular-nums">{formatKopecks(data.amount_kopecks)}</p>
      <p className="text-sm">
        В календаре: <strong>{formatDate(data.due_date)}</strong>
        <span className="block text-slate-500 dark:text-slate-400">
          срок по счёту {formatDate(data.deadline)}
        </span>
      </p>
      {data.past && status !== 'done' && !data.kept && (
        <Alert kind="warning">
          Срок уже прошёл: платёж попадёт в просроченные. Если он не нужен, снимите галочку.
        </Alert>
      )}
      <ErrorText error={item.error ?? null} />
      {status === 'done' ? (
        <Alert kind="success">
          Добавлено в календарь.{' '}
          <Link to={`/tasks/${data.task_id}`} className="underline">
            Открыть платёж
          </Link>
        </Alert>
      ) : data.kept ? (
        <Alert kind="info">
          Не меняется: {data.kept}
          {data.current_kopecks != null && ` (${formatKopecks(data.current_kopecks)})`}.{' '}
          <Link to={`/tasks/${data.task_id}`} className="underline">
            Открыть платёж
          </Link>
        </Alert>
      ) : (
        <>
          {data.task_id != null && (
            <p className="text-sm text-amber-700 dark:text-amber-300">
              Этот счёт уже есть в календаре, платёж будет обновлён.
            </p>
          )}
          <Checkbox label="Добавить в календарь" checked={item.chosen} onChange={onChoose} />
        </>
      )}
    </Card>
  )
}
