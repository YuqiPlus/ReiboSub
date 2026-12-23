export function canPresentAgentSession(selectedId, incomingId, drafting = false) {
  return !drafting && Boolean(selectedId) && selectedId === incomingId
}

export function createAgentSessionPoller({
  setTimeout, clearTimeout, poll, onSession, onConnection = () => {},
  interval = () => 1500, timeout = 12000,
}) {
  const timers = new Map()
  const requests = new Map()
  const failures = new Map()

  function unschedule(sessionId) {
    if (!timers.has(sessionId)) return
    clearTimeout(timers.get(sessionId))
    timers.delete(sessionId)
  }

  function cancel(sessionId) {
    unschedule(sessionId)
    requests.get(sessionId)?.abort()
    requests.delete(sessionId)
    if (failures.delete(sessionId)) onConnection(sessionId, '')
  }

  async function tick(id) {
    const controller = new AbortController()
    requests.set(id, controller)
    let deadline
    let session
    try {
      const request = poll(id, controller.signal)
      if (!request) return
      deadline = setTimeout(() => controller.abort(), timeout)
      session = await request
      if (requests.get(id) !== controller) return
      if (session?.id !== id || !session.status) throw new Error('Invalid session')
    } catch (error) {
      if (requests.get(id) !== controller) return
      if ([401, 403, 404, 410].includes(error.status)) {
        failures.delete(id)
        onConnection(id, error.status === 404 || error.status === 410
          ? '找不到这条任务，请刷新任务列表。' : '无法访问这条任务，请检查访问权限。')
        return
      }
      const count = (failures.get(id) || 0) + 1
      failures.set(id, count)
      const delay = Math.min(15000, 1000 * 2 ** Math.min(count - 1, 4))
      if (count >= 2) onConnection(id, `进度同步暂时中断，${delay / 1000} 秒后自动重连。显示的是上次进度，无需重跑。`)
      schedule(id, delay)
      return
    } finally {
      if (deadline !== undefined) clearTimeout(deadline)
      if (requests.get(id) === controller) requests.delete(id)
    }
    failures.delete(id)
    onConnection(id, '')
    if (session.status === 'running') schedule(id, interval(id))
    // UI actions (including opening Glossary) must never be replayed as network retries.
    onSession?.(session)
  }

  function schedule(sessionId, delay = 1000) {
    if (!sessionId) return
    unschedule(sessionId)
    const timerId = setTimeout(() => {
      timers.delete(sessionId)
      if (!requests.has(sessionId)) return tick(sessionId)
    }, delay)
    timers.set(sessionId, timerId)
  }

  function cancelAll() {
    for (const sessionId of new Set([...timers.keys(), ...requests.keys()])) cancel(sessionId)
  }

  return {
    schedule,
    cancel,
    cancelAll,
    reconnect() {
      for (const id of [...timers.keys()]) schedule(id, 0)
    },
    has(sessionId) {
      return timers.has(sessionId) || requests.has(sessionId)
    },
  }
}
