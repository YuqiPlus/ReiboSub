// Creating a task only waits for its own acknowledgement, never for processing
// or a refresh of the task lists. Different links may be submitted concurrently.
export function createAgentTaskSubmitter({ create, onChange = () => {}, onAccepted = () => {} }) {
  let sequence = 0
  let records = []
  const pending = new Map()
  const publish = () => onChange(records.map((record) => ({ ...record })))

  function submit(payload) {
    const snapshot = { ...payload, url: String(payload.url || '').trim() }
    if (!snapshot.url) return Promise.resolve(null)
    if (pending.has(snapshot.url)) return pending.get(snapshot.url)
    const record = { id: ++sequence, url: snapshot.url, status: 'submitting' }
    records = [record, ...records].filter((item, index) => index < 30 || item.status === 'submitting')
    // Defer the request until the in-flight guard has been registered.
    const request = Promise.resolve().then(async () => {
      try {
        const session = await create(snapshot)
        if (!session?.id) throw new Error('未收到任务编号，请先检查任务列表，避免重复创建。')
        record.status = 'accepted'
        record.sessionId = session.id
        publish()
        onAccepted(session)
        return session
      } catch (error) {
        record.status = 'failed'
        record.error = error.message || '创建结果未确认，请先检查任务列表，避免重复创建。'
        publish()
        return null
      } finally {
        pending.delete(snapshot.url)
      }
    })
    pending.set(snapshot.url, request)
    publish()
    return request
  }

  return { submit }
}
