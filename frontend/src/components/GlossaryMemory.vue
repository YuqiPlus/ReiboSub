<template>
  <section class="memory-library">
    <div class="studio-filter-bar">
      <label class="studio-search"><AppIcon name="search" :size="17" /><input v-model="query" type="search" aria-label="搜索记忆库" placeholder="原文、译名、节目、别名" /></label>
      <select v-model="direction" aria-label="语言方向"><option value="">所有语言方向</option><option v-for="pair in pairs" :key="pair">{{ pair }}</option></select>
      <select v-if="!ocr" v-model="scope" aria-label="记忆范围"><option value="">全部范围</option><option v-for="(label, key) in scopes" :key="key" :value="key">{{ label }}</option></select>
      <button class="secondary mini" :disabled="busy" @click="request()">刷新</button>
    </div>
    <p v-if="error" role="alert" class="status bad">{{ error }}</p>
    <div class="memory-count">{{ busy ? '正在同步…' : '共 ' + filtered.length + ' 条' }} · {{ ocr ? '只作原文纠错提示，不自动替换，也不作为固定译名。' : '只有人工指定的别名会用于后续匹配' }}</div>
    <article v-for="row in filtered.slice(0, limit)" :key="row.id" class="memory-row">
      <div class="memory-title">
        <div v-if="ocr"><strong>{{ row.original }}</strong> → {{ row.corrected }}
          <small>{{ row.title }} · 第 {{ row.cue_id }} 条</small>
        </div>
        <div v-else><strong>{{ row.source }}</strong> → {{ row.value }}
          <small>{{ pairOf(row) }} · {{ scopes[row.scope] }} · {{ row.program || '未指定节目' }}</small>
          <small v-if="row.aliases.length">别名：{{ row.aliases.join('、') }}</small>
        </div>
        <button v-if="ocr" class="secondary mini" :disabled="busy" @click="remove(row)">删除记忆</button>
        <button v-else class="secondary mini" :disabled="busy" @click="edit(row)">编辑</button>
      </div>
      <details v-if="!ocr"><summary>使用记录 · {{ row.origins.length }} 部视频</summary>
        <p v-for="(origin, i) in row.origins" :key="i">{{ origin.title || '未命名素材' }} · {{ new Date(origin.at * 1000).toLocaleDateString() }}</p>
      </details>
      <form v-if="draft?.id === row.id" class="memory-editor" @submit.prevent="request('save')">
        <label>译名<input v-model="draft.value" required maxlength="300" /></label>
        <label>人工别名（逗号分隔）<input v-model="draft.names" placeholder="不自动学习模型别名" /></label>
        <label>范围<select v-model="draft.scope"><option value="history">历史推荐</option><option v-if="row.program" value="program">节目固定</option><option value="global">全局固定</option></select></label>
        <div class="toolbar"><button class="mini" :disabled="busy">保存</button>
          <button type="button" class="secondary mini" @click="draft = null">取消</button>
          <button type="button" class="ghost mini" :disabled="busy" @click="remove()">删除记忆</button>
        </div>
      </form>
    </article>
    <button v-if="filtered.length > limit" class="secondary" @click="limit += 40">显示更多</button>
  </section>
</template>

<script setup>
import { computed, onMounted, ref, watch } from 'vue'
import { api } from '../api.js'
import { targetLanguages } from '../translationLanguages.js'
import AppIcon from './AppIcon.vue'

const emit = defineEmits(['changed'])
const props = defineProps({ ocr: Boolean })
const labels = { korean: '韩语', english: '英语', chinese: '中文', japanese: '日语', multilingual: '多语种' }
const scopes = { program: '节目固定', global: '全局固定', history: '历史推荐' }
const pairOf = r => (labels[r.language] || r.language) + (props.ocr ? '' : ' → ' + (targetLanguages.find(t => t.id === r.target)?.label || r.target))
const book = ref({ items: [] })
const pairs = computed(() => [...new Set(book.value.items.map(pairOf))])
const query = ref(''), scope = ref(''), direction = ref(''), limit = ref(40)
const draft = ref(null), busy = ref(false), error = ref('')
watch([query, scope, direction], () => { limit.value = 40 })
const filtered = computed(() => book.value.items.filter(row =>
  (!scope.value || scope.value === row.scope) && (!direction.value || direction.value === pairOf(row)) &&
  [row.source, row.value, row.program, row.original, row.corrected, row.title, ...(row.aliases || []), ...(row.origins || []).map(o => o.title)]
    .some(t => t?.toLowerCase().includes(query.value.trim().toLowerCase()))))
function edit(row) {
  draft.value = { id: row.id, value: row.value, names: row.aliases.join(', '), scope: row.scope }
}
function remove(row) {
  if (window.confirm('删除这条记忆？历史任务和已交付字幕不变。')) request('delete', row?.id)
}
async function request(action = 'list', id) {
  busy.value = true
  error.value = ''
  try {
    const data = action === 'list' ? {} : props.ocr ? { id } : { ...draft.value, aliases: draft.value.names.split(/[,，、]/).map(s => s.trim()).filter(Boolean) }
    book.value = await api(props.ocr ? '/api/ocr-corrections' : '/api/glossary-memory', { action, revision: book.value.revision, ...data })
    draft.value = null
    if (action !== 'list') emit('changed')
  } catch (e) { error.value = e.message }
  finally { busy.value = false }
}
onMounted(() => request())
</script>
