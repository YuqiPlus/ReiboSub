import test from 'node:test'
import assert from 'node:assert/strict'
import { canReuse, changeTerm, confirmBatch, memoryValue, reviewGroups } from './glossaryMemory.js'

const row = { section: 'characters', index: 0, source: '가', suggested_zh: '模型', zh: '', reviewed: false,
  memory: { reliable: true, choices: [{ value: '历史' }] } }

test('a grounded role and an actor are separate; model guesses or ambiguous identities need individual review', () => {
  const actor = { ...row, basis: 'subtitle', role: 'actor', memory: undefined }
  const items = [actor, { ...actor, role: 'character' }, { ...row, identity_conflict: true }]
  assert.deepEqual(reviewGroups(items).map(r => r.indices), [[0], [1], [2]])
  assert.deepEqual(confirmBatch(items, 'model'), items)
  assert.deepEqual(confirmBatch(items, 'history'), items)
})

test('batch adoption preserves current edits, conflicts, prior approvals and the memory/model boundary', () => {
  const conflict = { ...row, memory: { ...row.memory, reliable: false, conflict: true } }
  const manual = [{ ...row, edited: true }, { ...row, zh: '手写' }, { ...row, reviewed: true }, conflict]
  assert.equal(memoryValue(conflict), '')
  assert.equal(canReuse(row), true)
  assert.deepEqual(confirmBatch(manual, 'history'), manual)
  assert.deepEqual(confirmBatch([row, conflict], 'model'), [row, conflict])
  assert.deepEqual(confirmBatch([row], 'history')[0], { ...row, reviewed: true, zh: '历史' })
})

test('same-name review synchronizes only compatible entries without changing original playback indices', () => {
  const items = [row, { ...row, section: 'terms', index: 5 }, { ...row, suggested_zh: '另一个人' }]
  assert.deepEqual(reviewGroups(items).map(r => r.indices), [[0, 1], [2]])
  const edited = changeTerm(items, 0, { zh: '手写', edited: true, memory_scope: 'once' })
  assert.deepEqual(edited.map(t => t.zh), ['手写', '手写', ''])
  assert.equal(edited[1].index, 5)
  assert.equal(edited[1].memory_scope, 'once')
})

test('contextual translation only skips unedited ordinary phrases without fixed mappings', () => {
  const phrase = { ...row, section: 'terms', memory: undefined, type: 'phrase' }
  const result = confirmBatch([phrase, { ...phrase, always: true }, row], 'phrases')
  assert.deepEqual(result.map(i => i.reviewed), [true, false, false])
  assert.equal(result[0].memory_scope, 'once')
  assert.equal(result[0].zh, '')
})
