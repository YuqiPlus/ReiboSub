import test from 'node:test'
import assert from 'node:assert/strict'
import { clampBoundary, subtitleAltIntent, subtitleBounds, subtitleEditIntent, subtitleGridIntent, waveformWindow } from './subtitleWorkspace.js'

const line = (start_time, end_time) => ({ start_time, end_time })

test('enter advances, command-enter commits, and IME and shift-enter are untouched', () => {
  assert.equal(subtitleEditIntent({ key: 'Enter' }), 'next')
  assert.equal(subtitleEditIntent({ key: 'Enter', ctrlKey: true }), 'commit')
  assert.equal(subtitleEditIntent({ key: 'Enter', metaKey: true }), 'commit')
  assert.equal(subtitleEditIntent({ key: 'Enter', shiftKey: true }), null)
  assert.equal(subtitleEditIntent({ key: 'Enter', isComposing: true }), null)
  assert.equal(subtitleEditIntent({ key: 'Enter', keyCode: 229 }), null)
})

test('Alt shortcuts work in the editor without hijacking input composition or AltGr', () => {
  assert.deepEqual(subtitleAltIntent({ key: 'ArrowUp', altKey: true }), { action: 'adjacent', delta: -1 })
  assert.deepEqual(subtitleAltIntent({ key: 'Enter', altKey: true }), { action: 'play' })
  assert.equal(subtitleAltIntent({ key: 'Enter', altKey: true, repeat: true }), null)
  assert.equal(subtitleAltIntent({ key: 'ArrowUp', altKey: true, isComposing: true }), null)
  assert.equal(subtitleAltIntent({ key: 'Enter', altKey: true, ctrlKey: true }), null)
  assert.equal(subtitleEditIntent({ key: 'Enter', altKey: true }), null)
})

test('grid keyboard timing and reversible row actions are context-specific', () => {
  assert.deepEqual(subtitleGridIntent({ key: 'ArrowRight' }), { action: 'seek', delta: .1 })
  assert.deepEqual(subtitleGridIntent({ key: 'ArrowLeft', shiftKey: true }), { action: 'seek', delta: -.01 })
  assert.deepEqual(subtitleGridIntent({ key: '[' }), { action: 'boundary', edge: 'start' })
  assert.deepEqual(subtitleGridIntent({ key: ']' }), { action: 'boundary', edge: 'end' })
  assert.deepEqual(subtitleGridIntent({ key: 'Insert' }), { action: 'insert', direction: 'after' })
  assert.deepEqual(subtitleGridIntent({ key: 'Insert', altKey: true }), { action: 'insert', direction: 'before' })
  assert.deepEqual(subtitleGridIntent({ key: 'Delete' }), { action: 'delete' })
  assert.deepEqual(subtitleGridIntent({ key: '/' }), { action: 'search' })
  assert.equal(subtitleGridIntent({ key: 'Delete', repeat: true }), null)
  assert.equal(subtitleGridIntent({ key: 'Insert', shiftKey: true }), null)
  assert.equal(subtitleGridIntent({ key: 'ArrowLeft', altKey: true }), null)
  assert.equal(subtitleGridIntent({ key: ']', keyCode: 229 }), null)
})

test('waveform window stays stable nearby and within media and decode limits', () => {
  assert.deepEqual(subtitleBounds(line('00:00:27,000', '00:00:29,000')), { start: 27, end: 29 })
  assert.deepEqual(waveformWindow(line('00:00:27,000', '00:00:29,000'), 90), { start: 16, duration: 24 })
  assert.deepEqual(waveformWindow(line('00:00:28,000', '00:00:30,000'), 90), { start: 16, duration: 24 })
  assert.deepEqual(waveformWindow(line('00:01:28,000', '00:01:31,000'), 90), { start: 66, duration: 24 })
  assert.deepEqual(waveformWindow(line('00:00:04,000', '00:02:15,000'), 200), { start: 0, duration: 64 })
  assert.equal(waveformWindow(line('invalid', '00:00:31,000'), 90), null)
})

test('dragged boundaries cannot cross each other or run out of media', () => {
  const bounds = { start: 4, end: 7 }
  assert.equal(clampBoundary(18, 'start', bounds, 12), 6.999)
  assert.equal(clampBoundary(2, 'end', bounds, 12), 4.001)
  assert.equal(clampBoundary(18, 'end', bounds, 12), 12)
  assert.equal(clampBoundary(-1, 'start', bounds, 12), 0)
  assert.equal(clampBoundary(NaN, 'start', bounds, 12), null)
})
