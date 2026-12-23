export function looksLikeCaption(item) {
  return item.section === 'characters' && /^(?:\[[\s\S]+\]|【[\s\S]+】)$/.test((item.zh || '').trim())
}

// Keep the original indices: evidence playback and YAML both address section + index.
export function memoryValue(item) {
  if (item.ocr_corrections?.length || item.ocr_examples?.length) return ''
  return !item.identity_conflict && item.memory?.reliable ? item.memory.choices[0]?.value || '' : ''
}

export function canReuse(item) {
  const value = memoryValue(item)
  return Boolean(value && !item.reviewed && !item.edited && (!item.zh || item.zh === value))
}

export function optionalPhrase(item) {
  return !item.identity_conflict && item.section === 'terms' && item.type === 'phrase' && !item.always && !item.memory
    && !item.zh && !item.edited && !item.reviewed
}

export function reviewGroups(items) {
  const groups = new Map()
  items.forEach((item, index) => {
    const k = JSON.stringify([item.source || index, item.zh, item.reviewed, item.suggested_zh,
      item.memory_scope, memoryValue(item), item.memory?.conflict,
      item.basis ? [item.section, item.type, item.role] : null, item.identity_conflict ? index : null,
      item.ocr_corrections?.length || item.source_lines?.length ? index : null,
      item.section === 'program' ? 'program' : optionalPhrase(item) ? 'phrase' : item.suggested_zh ? '' : item.type])
    if (!groups.has(k)) groups.set(k, { item, index, indices: [] })
    groups.get(k).indices.push(index)
  })
  return [...groups.values()]
}

export function changeTerm(items, index, changes) {
  const group = reviewGroups(items).find(row => row.indices.includes(index))
  return items.map((item, i) => group?.indices.includes(i) ? { ...item, ...changes } : item)
}

export function confirmBatch(items, mode) {
  return items.map(item => {
    if (item.reviewed || item.edited || item.identity_conflict || item.memory?.conflict ||
        item.ocr_corrections?.length || item.ocr_examples?.length || looksLikeCaption(item)) return item
    if (mode === 'phrases' && optionalPhrase(item)) return { ...item, reviewed: true, memory_scope: 'once' }
    if (mode === 'history' && canReuse(item)) return { ...item, reviewed: true, zh: memoryValue(item) }
    if (mode === 'model' && !(item.basis && item.section === 'characters') && !item.memory && !item.zh && item.suggested_zh)
      return { ...item, reviewed: true, zh: item.suggested_zh }
    return item
  })
}
