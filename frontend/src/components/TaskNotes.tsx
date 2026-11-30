import { LockIcon, MessageIcon } from './Icons'

const NOTES = [
  {
    key: 'comment',
    title: 'Внутренний комментарий',
    Symbol: LockIcon,
    style: 'bg-violet-100 text-violet-900 dark:bg-violet-950 dark:text-violet-200',
  },
  {
    key: 'client_note',
    title: 'Комментарий для клиента',
    Symbol: MessageIcon,
    style: 'bg-blue-100 text-blue-900 dark:bg-blue-950 dark:text-blue-200',
  },
] as const

/** Комментарии задачи по одной строке; целиком — по наведению и в карточке задачи. */
export default function TaskNotes({ task }: { task: { comment?: string; client_note?: string } }) {
  return (
    <>
      {NOTES.map(({ key, title, Symbol, style }) => {
        const text = task[key]?.trim()
        return text ? (
          <span
            key={key}
            title={`${title}: ${text}`}
            className={`mt-1 flex items-center gap-1.5 rounded-md px-2 py-0.5 text-sm ${style}`}
          >
            <Symbol className="size-4 shrink-0" />
            <span className="sr-only">{title}: </span>
            <span className="min-w-0 flex-1 truncate">{text}</span>
          </span>
        ) : null
      })}
    </>
  )
}
