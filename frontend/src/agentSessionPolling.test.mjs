import test from "node:test"
import assert from "node:assert/strict"

import { canPresentAgentSession, createAgentSessionPoller } from "./agentSessionPolling.js"

function harness(poll) {
  const notices = [], sessions = [], timers = new Set()
  const poller = createAgentSessionPoller({
    poll,
    onConnection: (id, message) => notices.push([id, message]),
    onSession: session => sessions.push(session),
    setTimeout: (fn, delay) => {
      const timer = { fn, delay }
      timers.add(timer)
      return timer
    },
    clearTimeout: timer => timers.delete(timer),
  })
  const run = delay => {
    const timer = [...timers].find(t => t.delay === delay)
    assert.ok(timer, 'expected timer: ' + delay)
    timers.delete(timer)
    return timer.fn()
  }
  return { poller, notices, sessions, run, timers }
}

test('temporary failures back off, reconnect immediately on wake and clear only their own notice', async () => {
  let offline = true
  const { poller, notices, sessions, run } = harness(async id => {
    if (offline) throw new TypeError('Failed to fetch')
    return { id, status: sessions.length ? 'waiting' : 'running' }
  })
  poller.schedule('one', 0)
  await run(0)
  assert.deepEqual(notices, [])
  for (const delay of [1000, 2000, 4000, 8000, 15000]) await run(delay)
  assert.match(notices.at(-1)[1], /15 秒后自动重连/)
  assert.equal(sessions.length, 0)
  offline = false
  poller.reconnect()
  await run(0)
  assert.deepEqual(notices.at(-1), ['one', ''])
  await run(1500)
  assert.deepEqual(sessions.map(s => s.status), ['running', 'waiting'])
  assert.equal(poller.has('one'), false)
})

test('hung reads time out without concurrent polls; cancelled replies cannot restore a timer', async () => {
  let reads = 0, finish
  const { poller, sessions, run, timers } = harness((id, signal) => new Promise((resolve, reject) => {
    if (++reads === 1) signal.addEventListener('abort', () => reject(signal.reason))
    finish = () => resolve({ id, status: 'running' })
  }))
  poller.schedule('one', 0)
  const pending = run(0)
  poller.schedule('one', 0)
  await run(0)
  assert.equal(reads, 1)
  run(12000)
  await pending
  const retry = run(1000)
  poller.cancelAll()
  finish()
  await retry
  assert.equal(sessions.length, 0)
  assert.equal(timers.size, 0)
})

test('real task failures and missing sessions do not trigger reconnection', async () => {
  const { poller, notices, sessions, run, timers } = harness(async id => {
    if (id === 'gone') throw Object.assign(new Error(), { status: 404 })
    return { id, status: 'failed', error: '识别失败' }
  })
  poller.schedule('one', 0)
  poller.schedule('gone', 0)
  await run(0)
  await run(0)
  assert.equal(sessions[0].error, '识别失败')
  assert.match(notices.at(-1)[1], /找不到/)
  assert.equal(timers.size, 0)
})

test('a new local composer is not replaced by background session polling', () => {
  assert.equal(canPresentAgentSession('running-one', 'running-one', true), false)
  assert.equal(canPresentAgentSession('', 'running-one', true), false)
  assert.equal(canPresentAgentSession('selected-one', 'other-one'), false)
  assert.equal(canPresentAgentSession('selected-one', 'selected-one'), true)
  assert.equal(canPresentAgentSession('', 'running-one'), false)
  assert.equal(canPresentAgentSession(undefined, 'waiting-one'), false)
  assert.equal(canPresentAgentSession(undefined, undefined), false)
})

test("schedules independent timers for multiple agent sessions", () => {
  let nextTimerId = 1
  const timers = new Map()
  const pollCalls = []
  const poller = createAgentSessionPoller({
    setTimeout(fn, delay) {
      const id = nextTimerId++
      timers.set(id, { fn, delay })
      return id
    },
    clearTimeout(id) {
      timers.delete(id)
    },
    poll(sessionId) {
      pollCalls.push(sessionId)
    },
  })

  poller.schedule("agent-a", 100)
  poller.schedule("agent-b", 200)

  assert.equal(poller.has("agent-a"), true)
  assert.equal(poller.has("agent-b"), true)
  assert.equal(timers.size, 2)
  assert.deepEqual([...timers.values()].map((item) => item.delay), [100, 200])

  timers.get(1).fn()
  timers.get(2).fn()

  assert.deepEqual(pollCalls, ["agent-a", "agent-b"])
  assert.equal(poller.has("agent-a"), false)
  assert.equal(poller.has("agent-b"), false)
})

test("rescheduling one agent session does not clear another session timer", () => {
  let nextTimerId = 1
  const cleared = []
  const timers = new Map()
  const poller = createAgentSessionPoller({
    setTimeout(fn, delay) {
      const id = nextTimerId++
      timers.set(id, { fn, delay })
      return id
    },
    clearTimeout(id) {
      cleared.push(id)
      timers.delete(id)
    },
    poll() {},
  })

  poller.schedule("agent-a", 100)
  poller.schedule("agent-b", 200)
  poller.schedule("agent-a", 300)

  assert.deepEqual(cleared, [1])
  assert.equal(poller.has("agent-a"), true)
  assert.equal(poller.has("agent-b"), true)
  assert.equal(timers.has(2), true)
  assert.equal(timers.has(3), true)
})

test("cancelAll clears every active agent session timer", () => {
  let nextTimerId = 1
  const cleared = []
  const poller = createAgentSessionPoller({
    setTimeout() {
      return nextTimerId++
    },
    clearTimeout(id) {
      cleared.push(id)
    },
    poll() {},
  })

  poller.schedule("agent-a", 100)
  poller.schedule("agent-b", 200)
  poller.cancelAll()

  assert.deepEqual(cleared, [1, 2])
  assert.equal(poller.has("agent-a"), false)
  assert.equal(poller.has("agent-b"), false)
})
