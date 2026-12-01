const monthName = new Intl.DateTimeFormat('ru-RU', { month: 'long', year: 'numeric' })

/** Месяцы для выбора: текущий и двенадцать прошедших. */
export function months(today: Date): { value: string; label: string }[] {
  return Array.from({ length: 13 }, (_, back) => {
    const day = new Date(today.getFullYear(), today.getMonth() - back, 1)
    const number = String(day.getMonth() + 1).padStart(2, '0')
    return {
      value: `${day.getFullYear()}-${number}`,
      label: monthName.format(day).replace(' г.', ''),
    }
  })
}
