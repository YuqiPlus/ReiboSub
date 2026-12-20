export function isArchivedTask(item) {
  return item?.is_archived === true || item?.workflow_status === 'archived'
    || item?.status === 'archived' || item?.result?.task_archived === true
}

export function activeTaskSessions(sessions) {
  return (sessions || []).filter((session) => !isArchivedTask(session))
}

export function isAgentWorkCheckpoint(item) {
  if (isArchivedTask(item)) return false
  return item?.current_stage === 'autonomous_checkpoint'
    || (item?.status === 'waiting' && item.phase === 'autonomous_checkpoint')
    || (item?.status === 'failed' && item.result?.autonomous_internal_error?.code === 'tool_budget_exhausted')
}
