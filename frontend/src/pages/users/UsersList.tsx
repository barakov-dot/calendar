import { keepPreviousData, useQuery } from '@tanstack/react-query'
import { useState } from 'react'
import { Link, useNavigate, useSearchParams } from 'react-router'

import { Badge, Button, Card, ErrorText, Field, Select, Tabs } from '../../components/ui'
import { api } from '../../lib/api'
import { fullName } from '../../lib/format'
import { type Person, personProblems } from '../../lib/people'
import { ROLE_NAMES } from '../../lib/roles'

type Group = 'staff' | 'clients'

/** Сотрудники и клиенты на отдельных вкладках. Администратору и главному бухгалтеру. */
export default function UsersList() {
  const navigate = useNavigate()
  const [params, setParams] = useSearchParams()
  const group: Group = params.get('group') === 'clients' ? 'clients' : 'staff'
  const role = group === 'staff' ? (params.get('role') ?? '') : ''
  const open = (next: Group, nextRole = '') =>
    setParams(
      { ...(next === 'clients' ? { group: next } : {}), ...(nextRole ? { role: nextRole } : {}) },
      { replace: true },
    )
  const [search, setSearch] = useState('')
  const [selected, setSelected] = useState<ReadonlySet<number>>(new Set())
  const users = useQuery({
    queryKey: ['users', search],
    queryFn: () => api<Person[]>(`/admin/users?${new URLSearchParams({ q: search })}`),
    placeholderData: keepPreviousData,
    refetchOnMount: 'always',
  })
  const clients = users.data?.filter((person) => person.role === 'client') ?? []
  const staff = users.data?.filter((person) => person.role !== 'client') ?? []
  const shown =
    group === 'clients' ? clients : staff.filter((person) => !role || person.role === role)

  const toggle = (id: number) => {
    const next = new Set(selected)
    if (!next.delete(id)) next.add(id)
    setSelected(next)
  }

  return (
    <Card title="Пользователи">
      <Tabs<Group>
        tabs={[
          ['staff', `Сотрудники${users.data ? ` · ${staff.length}` : ''}`],
          ['clients', `Клиенты${users.data ? ` · ${clients.length}` : ''}`],
        ]}
        active={group}
        onChange={(next) => open(next)}
      />
      <div className="grid gap-3 sm:grid-cols-[minmax(0,2fr)_minmax(0,1fr)]">
        <Field
          label={
            group === 'clients'
              ? 'Поиск по имени, @username или организации'
              : 'Поиск по имени или @username'
          }
          type="search"
          value={search}
          onChange={(event) => setSearch(event.target.value)}
        />
        {group === 'staff' && (
          <Select label="Роль" value={role} onChange={(event) => open('staff', event.target.value)}>
            <option value="">Все роли</option>
            {Object.entries(ROLE_NAMES)
              .filter(([key]) => key !== 'client')
              .map(([key, title]) => (
                <option key={key} value={key}>
                  {title}
                </option>
              ))}
          </Select>
        )}
      </div>
      <div className="flex flex-wrap items-center gap-2">
        <Button
          disabled={selected.size === 0}
          onClick={() => navigate(`/broadcasts?users=${[...selected].join(',')}`)}
        >
          Написать выбранным{selected.size > 0 && ` (${selected.size})`}
        </Button>
        {selected.size > 0 && (
          <Button variant="secondary" onClick={() => setSelected(new Set())}>
            Снять выбор
          </Button>
        )}
      </div>
      <p className="text-sm text-slate-500 dark:text-slate-400">
        {group === 'clients' ? (
          'Клиентов приглашают из карточки организации.'
        ) : (
          <>
            Сотрудников приглашают в разделе{' '}
            <Link to="/accountants" className="underline">
              «Команда»
            </Link>
            .
          </>
        )}
      </p>
      <ErrorText error={users.error} />
      {users.data && shown.length === 0 && <p className="text-sm">Никого не найдено.</p>}
      <ul className="divide-y divide-slate-200 dark:divide-slate-700">
        {shown.map((person) => (
          <li key={person.id} className="flex items-center gap-3">
            <input
              type="checkbox"
              className="size-4 shrink-0"
              aria-label={`Выбрать: ${fullName(person)}`}
              checked={selected.has(person.id)}
              onChange={() => toggle(person.id)}
            />
            <Link
              to={`/users/${person.id}`}
              className="min-w-0 flex-1 rounded-lg py-2 hover:bg-slate-50 dark:hover:bg-slate-800/50"
            >
              <span className="block text-sm font-medium break-words">{fullName(person)}</span>
              {person.role === 'client' && (
                <span className="block text-sm break-words">
                  {person.company_names.join(', ') || 'Не привязан к организации'}
                </span>
              )}
              <span className="flex flex-wrap items-center gap-x-2 gap-y-1 text-sm text-slate-500 dark:text-slate-400">
                {[
                  person.role !== 'client' && ROLE_NAMES[person.role],
                  person.username && `@${person.username}`,
                  person.role !== 'client' &&
                    person.companies_count > 0 &&
                    `организаций: ${person.companies_count}`,
                ]
                  .filter(Boolean)
                  .join(' · ')}
                {personProblems(person).map((problem) => (
                  <Badge key={problem} kind="warning">
                    {problem}
                  </Badge>
                ))}
              </span>
            </Link>
          </li>
        ))}
      </ul>
    </Card>
  )
}
