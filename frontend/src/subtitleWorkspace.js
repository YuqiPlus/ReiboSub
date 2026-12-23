import { parseSrtTime } from './subtitleEditorTools.js'

export function subtitleEditIntent(event) {
  if (event.isComposing || event.keyCode === 229 || event.key !== 'Enter' || event.shiftKey || event.altKey) return null
  return event.ctrlKey || event.metaKey ? 'commit' : 'next'
}

export function subtitleAltIntent(event) {
  if (event.isComposing || event.keyCode === 229 || !event.altKey || event.ctrlKey || event.metaKey || event.shiftKey) return null
  if (event.key === 'ArrowUp' || event.key === 'ArrowDown') {
    return { action: 'adjacent', delta: event.key === 'ArrowUp' ? -1 : 1 }
  }
  if (event.key === 'Enter' && !event.repeat) return { action: 'play' }
  return null
}

export function subtitleGridIntent(event) {
  if (event.isComposing || event.keyCode === 229 || event.ctrlKey || event.metaKey) return null
  if (event.altKey) {
    return event.key === 'Insert' && !event.shiftKey && !event.repeat ? { action: 'insert', direction: 'before' } : null
  }
  if (['ArrowLeft', 'ArrowRight'].includes(event.key)) {
    return { action: 'seek', delta: (event.key === 'ArrowLeft' ? -1 : 1) * (event.shiftKey ? .01 : .1) }
  }
  if (event.shiftKey) return null
  switch (event.key) {
    case 'ArrowUp': return { action: 'move', delta: -1 }
    case 'ArrowDown': return { action: 'move', delta: 1 }
    case 'Home': return { action: 'first' }
    case 'End': return { action: 'last' }
    case 'Enter': return { action: 'edit' }
    case ' ': return event.repeat ? null : { action: 'play' }
    case '[': return event.repeat ? null : { action: 'boundary', edge: 'start' }
    case ']': return event.repeat ? null : { action: 'boundary', edge: 'end' }
    case 'Insert': return event.repeat ? null : { action: 'insert', direction: 'after' }
    case 'Delete': return event.repeat ? null : { action: 'delete' }
    case '/': return { action: 'search' }
    default: return null
  }
}

export function subtitleBounds(cue) {
  if (!cue) return null
  try {
    const start = parseSrtTime(cue.start_time)
    const end = parseSrtTime(cue.end_time)
    return end > start ? { start, end } : null
  } catch {
    return null
  }
}

export function waveformWindow(cue, mediaDuration) {
  const timing = subtitleBounds(cue)
  if (!timing || !Number.isFinite(mediaDuration) || mediaDuration <= 0 || timing.start >= mediaDuration) return null
  const duration = Math.min(mediaDuration, Math.min(64, Math.max(24, Math.ceil((timing.end - timing.start + 8) / 8) * 8)))
  if (duration < .5) return null
  const snapped = Math.floor(timing.start / 8) * 8 - 8
  const start = Math.min(Math.max(0, snapped), Math.max(0, mediaDuration - duration))
  return { start: Math.round(start * 1000) / 1000, duration: Math.round(duration * 1000) / 1000 }
}

export function clampBoundary(value, edge, bounds, duration) {
  if (!Number.isFinite(value) || !bounds || !['start', 'end'].includes(edge)) return null
  const low = edge === 'end' ? bounds.start + .001 : 0
  const high = edge === 'start' ? Math.min(duration, bounds.end - .001) : duration
  if (low > high) return null
  const safe = Math.min(high, Math.max(low, value))
  return Math.round(safe * 1000) / 1000
}
