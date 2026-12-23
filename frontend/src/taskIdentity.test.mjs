import test from 'node:test'
import assert from 'node:assert/strict'
import { consoleTaskIdentity, taskDisplayTitle } from './taskIdentity.js'

test('task titles support live, restored and historical task shapes', () => {
  assert.equal(taskDisplayTitle({ result: { title: '当前标题', probe: { title: '旧标题' } } }), '当前标题')
  assert.equal(taskDisplayTitle({ result: { probe: { title: '检测标题' } } }), '检测标题')
  assert.equal(taskDisplayTitle({ title: '历史任务' }), '历史任务')
  assert.equal(taskDisplayTitle({ payload: { url: 'https://example.invalid/video' } }), 'https://example.invalid/video')
  assert.equal(taskDisplayTitle({ id: 'abc' }), '任务 abc')
})

test('console identity tracks the selected task and clears for new tasks or unrelated pages', () => {
  const a = { id: 'a', result: { title: '第6集' } }
  const b = { id: 'b', result: { title: '第7集' } }
  assert.deepEqual(consoleTaskIdentity({ view: 'agent', session: a, sessions: [b] }), { id: 'a', title: '第6集' })
  assert.deepEqual(consoleTaskIdentity({ view: 'agent', session: b, sessions: [a] }), { id: 'b', title: '第7集' })
  assert.equal(consoleTaskIdentity({ view: 'agent', session: a, newTask: true }), null)
  assert.equal(consoleTaskIdentity({ view: 'settings', session: a }), null)
})

test('glossary console identifies the open review file rather than a different selected task', () => {
  const a = { id: 'a', result: { title: '第6集', glossary_path: '/a.yaml' } }
  const b = { id: 'b', result: { title: '第7集', glossary_path: '/b.yaml' } }
  assert.deepEqual(consoleTaskIdentity({ view: 'glossary', session: a, sessions: [b], path: '/b.yaml' }), { id: 'b', title: '第7集' })
  assert.equal(consoleTaskIdentity({ view: 'glossary', session: a, sessions: [b], path: '/unknown.yaml' }), null)
  const old = { id: 'old', title: '旧任务', stages: { glossary: { glossary_path: '/old.yaml' } } }
  assert.deepEqual(consoleTaskIdentity({ view: 'glossary', tasks: [old], path: '/old.yaml' }), { id: 'old', title: '旧任务' })
})
