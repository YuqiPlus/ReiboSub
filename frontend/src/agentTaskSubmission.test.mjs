import test from 'node:test'
import assert from 'node:assert/strict'
import { createAgentTaskSubmitter } from './agentTaskSubmission.js'

function deferred() {
  let resolve, reject
  const promise = new Promise((yes, no) => { resolve = yes; reject = no })
  return { promise, resolve, reject }
}

test('different links submit independently and may finish out of order', async () => {
  const a = deferred(), b = deferred(), accepted = [], calls = []
  let records
  const submitter = createAgentTaskSubmitter({
    create: (payload) => { calls.push(payload); return payload.url === 'A' ? a.promise : b.promise },
    onChange: (items) => { records = items },
    onAccepted: (session) => accepted.push(session.id),
  })
  const payload = { url: ' A ', target_language: 'zh', extra_hint: 'first' }
  const first = submitter.submit(payload)
  payload.url = 'changed'; payload.extra_hint = 'changed'
  assert.equal(submitter.submit({ url: 'A' }), first, 'double click does not create another task')
  const second = submitter.submit({ url: 'B', target_language: 'en' })
  assert.equal(records.filter((item) => item.status === 'submitting').length, 2)
  await Promise.resolve()
  assert.deepEqual(calls, [{ url: 'A', target_language: 'zh', extra_hint: 'first' }, { url: 'B', target_language: 'en' }])
  b.resolve({ id: 'b' }); await second
  assert.deepEqual(accepted, ['b'])
  assert.equal(records.find((item) => item.url === 'A').status, 'submitting')
  a.resolve({ id: 'a' }); await first
  assert.deepEqual(accepted, ['b', 'a'])
  assert(records.every((item) => item.status === 'accepted'))
})

test('failed creation neither erases another receipt nor blocks a new submission', async () => {
  let records, attempts = 0
  const submitter = createAgentTaskSubmitter({
    create: async () => { if (++attempts === 1) throw new Error('连接中断，请检查任务列表'); return { id: 'retry' } },
    onChange: (items) => { records = items },
  })
  assert.equal(await submitter.submit({ url: 'A' }), null)
  assert.equal(records[0].status, 'failed')
  assert.match(records[0].error, /检查任务列表/)
  assert.equal((await submitter.submit({ url: 'A' })).id, 'retry')
  assert.deepEqual(records.map((item) => item.status), ['accepted', 'failed'])
})

test('a missing task acknowledgement is not reported as success or automatically retried', async () => {
  let records, calls = 0
  const submitter = createAgentTaskSubmitter({ create: async () => { calls++; return {} }, onChange: (items) => { records = items } })
  await submitter.submit({ url: 'A' })
  assert.equal(calls, 1)
  assert.equal(records[0].status, 'failed')
  assert.match(records[0].error, /未收到任务编号/)
  assert.equal(await submitter.submit({ url: '  ' }), null)
  assert.equal(calls, 1)
})
