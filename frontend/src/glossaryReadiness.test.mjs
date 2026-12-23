import test from 'node:test'
import assert from 'node:assert/strict'
import { glossaryReviewPresentation } from './glossaryReviewFlow.js'
import { agentOperationPresentation } from './agentFlowPresentation.js'

test('review readiness distinguishes processing, empty, ready, failed and missing', () => {
  assert.equal(glossaryReviewPresentation({ status: 'running', phase: 'autonomous_ocr' }).state, 'not_generated')
  assert.equal(glossaryReviewPresentation({ status: 'running', phase: 'generate_glossary' }).state, 'generating')
  assert.equal(glossaryReviewPresentation({ status: 'failed' }).state, 'failed')
  const session = { status: 'waiting', phase: 'review_glossary', result: { glossary_path: '/example/glossary.yaml', glossary_review_summary: { total: 0 } } }
  assert.equal(glossaryReviewPresentation(session).state, 'empty')
  assert.match(glossaryReviewPresentation(session).message, /不是加载失败/)
  assert.equal(session.status, 'waiting')
  session.result.glossary_review_summary.total = 3
  assert.equal(glossaryReviewPresentation(session).state, 'ready')
  session.glossary_review_status = { state: 'missing', label: '审核表不可用', message: '文件缺失' }
  assert.equal(glossaryReviewPresentation(session).state, 'missing')
})

test('GPU queue has priority over generic phase text and stays a running operation', () => {
  const session = { status: 'running', phase: 'autonomous_ocr_trial', result: { resource_queue: { state: 'waiting', position: 2 } } }
  const value = agentOperationPresentation(session)
  assert.match(value.title, /排队/)
  assert.match(value.message, /不会计为失败/)
  assert.match(value.detail, /2/)
  assert.equal(session.status, 'running')
  session.result.resource_queue = null
  assert.doesNotMatch(agentOperationPresentation(session).title, /排队/)
})
