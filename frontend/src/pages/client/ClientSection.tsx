import type { ReactNode } from 'react'

/** Раздел списка клиента: заголовок без рамки, рамки — у дней внутри. */
export default function ClientSection({ title, children }: { title: string; children: ReactNode }) {
  return (
    <section className="min-w-0 space-y-3">
      <h2 className="px-1 text-xl font-bold">{title}</h2>
      {children}
    </section>
  )
}
