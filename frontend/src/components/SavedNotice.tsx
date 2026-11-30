import { useLocation } from 'react-router'

import { Alert } from './ui'

/** Подтверждение на странице, куда вернулись после сохранения задачи. */
export default function SavedNotice() {
  const state = useLocation().state as { saved?: string } | null
  return state?.saved ? (
    <div className="mb-3">
      <Alert kind="success">Сохранено: {state.saved}</Alert>
    </div>
  ) : null
}
