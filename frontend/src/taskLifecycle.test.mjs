import test from 'node:test'
import assert from 'node:assert/strict'
import { activeTaskSessions, isArchivedTask } from './taskLifecycle.js'
import { findGlossaryReviewSession, glossaryReviewKey, glossaryReviewPresentation } from './glossaryReviewFlow.js'

test('archived tasks never become review reminders, including stale waiting snapshots', () => {
  const pending = { id: 'one', status: 'waiting', phase: 'review_glossary', result: { glossary_path: '/a' } }
  for (const marker of [{ is_archived: true }, { workflow_status: 'archived' }, { status: 'archived' }, { result: { glossary_path: '/a', task_archived: true } }]) {
    const archived = { ...pending, ...marker }
    assert(isArchivedTask(archived))
    assert.equal(glossaryReviewKey(archived), '')
    assert.equal(glossaryReviewPresentation(archived).state, 'archived')
    assert.equal(findGlossaryReviewSession([archived]), null)
    assert.deepEqual(activeTaskSessions([archived, pending]), [pending])
  }
  assert.equal(isArchivedTask(pending), false)
  assert.equal(isArchivedTask(null), false)
})
