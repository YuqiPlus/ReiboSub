<template>
  <div class="source-edits">
    <strong>原文纠错 · 只改选中的字幕</strong>
    <small>保留同屏的其他文字和中括号。只记原文修正，不记作固定译名。</small>
    <div v-for="line in lines" :key="line.id" class="source-line">
      <label><input type="checkbox" :disabled="busy || item.reviewed" :checked="!!fix(line)"
        @change="toggle(line, $event.target.checked)" /> #{{ line.id }}　{{ line.original }}</label>
      <template v-if="fix(line)">
        <textarea :value="fix(line).corrected" :disabled="busy || item.reviewed" rows="2" aria-label="修正后的完整原文"
          @input="edit(line, { corrected: $event.target.value })" />
        <textarea :value="fix(line).translation" :disabled="busy || item.reviewed" rows="2" aria-label="仅用于本条的完整译文"
          placeholder="本条完整译文（可选；留空让系统翻译）" @input="edit(line, { translation: $event.target.value })" />
        <template v-if="!item.reviewed">
          <button class="secondary mini" :disabled="busy || !!reading" @click="inspect(line)">
            {{ reading === line.id ? '正在读图…' : 'AI 复核原帧' }}</button>
          <small>仅发送本条两帧给已配置的视觉模型</small>
          <small v-if="messages[line.id]">{{ messages[line.id] }}</small>
          <button v-for="text in choices[line.id]" :key="text" class="secondary mini" :disabled="busy"
            @click="edit(line, { corrected: text })">填入：{{ text }}</button>
        </template>
      </template>
    </div>
    <div class="toolbar">
      <button v-if="item.reviewed" class="secondary" :disabled="busy" @click="change({ reviewed: false })">撤回确认</button>
      <template v-else>
        <button :disabled="busy || !!reading || !valid" @click="change({ reviewed: true, zh: '', memory_scope: 'once' })">确认修正</button>
        <button class="secondary" :disabled="busy" @click="change({ ocr_corrections: [], memory_scope: 'history', edited: false })">返回译名</button>
      </template>
    </div>
  </div>
</template>
<script setup>
import { computed, ref } from 'vue'
import { api } from '../api.js'
const props = defineProps({ item: Object, path: String, busy: Boolean })
const emit = defineEmits(['change'])
const change = changes => emit('change', changes)
const reading = ref(0), messages = ref({}), choices = ref({})
const rows = computed(() => props.item.ocr_corrections)
const lines = computed(() => props.item.source_lines || rows.value)
const fix = line => rows.value.find(r => r.id === line.id)
const valid = computed(() => rows.value.length && rows.value.every(r => r.corrected.trim() && r.corrected.trim() !== r.original))
function toggle(line, checked) {
  const next = rows.value.filter(r => r.id !== line.id)
  if (checked) next.push({ ...line, corrected: line.original, translation: '' })
  change({ ocr_corrections: next, reviewed: false, edited: true })
}
function edit(line, data) {
  change({ ocr_corrections: rows.value.map(r => r.id === line.id ? { ...r, ...data } : r), reviewed: false, edited: true })
}
async function inspect(line) {
  const { section, index, source } = props.item
  reading.value = line.id
  messages.value[line.id] = ''
  choices.value[line.id] = []
  try {
    const result = await api('/api/glossary-ocr-review', { path: props.path, section, index, source, cue_id: line.id })
    choices.value[line.id] = result.readings
    if (!result.readings.length) messages.value[line.id] = '看不清原字，请人工核对。'
  } catch (e) { messages.value[line.id] = e.message }
  finally { reading.value = 0 }
}
</script>
<style scoped>
.source-edits,.source-line { display: grid; gap: 8px; min-width: 0 }
.source-line { border-top: 1px solid var(--line-strong); padding-top: 8px }
.source-line label { white-space: pre-line; overflow-wrap: anywhere }
.source-line input { width: auto; min-height: 0 }
.source-line textarea { min-height: 58px; resize: vertical; width: 100% }
.source-line button { white-space: pre-wrap; height: auto; justify-self: start; text-align: left }
</style>
