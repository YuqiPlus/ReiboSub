<template>
  <section class="panel links-studio batch-panel" aria-label="批量下载">
    <header class="studio-page-head"><div><h2>批量下载</h2><p>粘贴 YouTube 播放列表、频道、B 站合集或多条视频链接。每行一个，先选片再下载。</p></div></header>
    <form class="links-composer" @submit.prevent="resolve">
      <textarea v-model="text" aria-label="列表或多条视频链接" rows="3" :disabled="!!busy" placeholder="https://www.youtube.com/playlist?list=…&#10;https://www.bilibili.com/video/BV…" />
      <div class="toolbar">
        <span class="muted">BV 链接展开全部分 P；指定 ?p=2 则只选第 2 P。一次最多列出 500 条。</span>
        <button type="submit" :disabled="busy || !text.trim()">{{ busy === 'preview' ? '正在解析…' : '解析列表' }}</button>
      </div>
    </form>
    <p v-if="error" class="context-error" role="alert">{{ error }}</p>
    <p v-for="(warning, index) in warnings" :key="index" class="muted">{{ warning }}</p>
    <section v-if="rows.length" class="batch-section">
      <div class="toolbar">
        <b>已选 {{ selected.length }} / {{ rows.length }}</b>
        <button class="secondary mini" @click="selected = rows.map(r => r.url)">全选</button>
        <button class="secondary mini" @click="selected = rows.filter(r => !r.existing).map(r => r.url)">只选未下载</button>
        <button class="ghost mini" @click="selected = []">清空</button>
        <form class="range" @submit.prevent="applyRange"><input v-model="range" aria-label="选择序号范围" placeholder="1-5, 8, 12-15" /><button class="secondary mini">按序号选择</button></form>
      </div>
      <div class="batch-list">
        <label v-for="(row, i) in rows" :key="row.url" class="batch-row">
          <input v-model="selected" type="checkbox" :value="row.url" />
          <span class="muted">{{ i + 1 }}</span>
          <span class="batch-title" :title="row.url">{{ row.title }}</span>
          <small>{{ row.existing ? '素材库已有' : row.platform === 'youtube' ? 'YouTube' : 'B 站' }}</small>
          <small v-if="row.duration">{{ duration(row.duration) }}</small>
        </label>
      </div>
      <div class="toolbar">
        <select v-model="quality" aria-label="批量下载画质">
          <option value="best">最高画质 · 保留原编码</option>
          <option v-for="q in ['2160p','1440p','1080p','720p','480p']" :key="q" :value="q">最高 {{ q }} · H.264 优先</option>
        </select>
        <label><input type="checkbox" v-model="cover" /> 封面</label>
        <label><input type="checkbox" v-model="subtitles" /> 人工字幕（全部可用语种）</label>
        <label v-if="hasExisting"><input type="checkbox" v-model="supplement" /> 已有视频只补附件</label>
      </div>
      <div class="toolbar">
        <span class="muted">逐个保存到素材库，不启动翻译。{{ skipCount ? '将跳过已有的 ' + skipCount + ' 条。' : '' }}</span>
        <button :disabled="!!busy || selected.length <= skipCount" @click="submit">加入队列 · {{ selected.length - skipCount }}</button>
      </div>
    </section>
    <section v-if="batch" class="batch-section" aria-label="后台下载队列">
      <div class="toolbar">
        <b>下载队列</b>
        <select v-model="batchId" aria-label="切换下载批次">
          <option v-for="b in batches" :key="b.id" :value="b.id">{{ new Date(b.created_at * 1000).toLocaleString() }} · {{ b.items.length }} 条 · {{ batchLabel(b) }}</option>
        </select>
        <button v-if="batch.status === 'running'" class="secondary mini" :disabled="!!busy" @click="control(batch.paused ? 'resume' : 'pause')">{{ batch.paused ? '继续下载' : '暂停' }}</button>
        <button v-if="batch.status === 'running'" class="ghost mini" :disabled="!!busy" @click="cancel">取消批次</button>
        <button v-if="ended && counts.retry" class="secondary mini" :disabled="!!busy" @click="control('retry')">重试未完成 · {{ counts.retry }}</button>
        <button class="ghost mini" @click="emit('open-assets')">打开素材库</button>
      </div>
      <progress aria-label="批次完成进度" :max="batch.items.length" :value="counts.finished" />
      <p role="status">{{ counts.finished }} / {{ batch.items.length }} · 成功 {{ counts.done }} · 已有 {{ counts.skipped }} · 附件未齐 {{ counts.warning }} · 失败 {{ counts.failed }}
        <span v-if="batch.paused && counts.running && !ended"> · 当前视频下载完成后暂停</span>
      </p>
      <div class="batch-list queue">
        <div v-for="(row, i) in batch.items" :key="row.url" class="queue-item" :class="{ transferring: row.url === activeUrl }">
          <div class="batch-row">
            <span class="muted">{{ i + 1 }}</span>
            <a class="batch-title" :href="row.url" target="_blank" rel="noopener noreferrer">{{ row.title }}</a>
            <small v-if="row.languages?.length">{{ row.languages.join('、') }}</small>
            <small v-if="row.project_dir && sizes.has(row.project_dir)" class="file-size">{{ sizes.get(row.project_dir) }}</small>
            <small v-if="row.url === activeUrl" class="transfer-status">{{ transfer.stage }}<b v-if="transfer.percent != null">{{ transfer.percent }}%</b></small>
            <small v-else :class="{ 'context-error': ['failed', 'warning'].includes(row.status) }">{{ row.message || (ended && ['queued','running'].includes(row.status) ? '未完成' : labels[row.status]) }}</small>
          </div>
          <div v-if="row.url === activeUrl" class="transfer">
            <progress :aria-label="'第 ' + (i + 1) + ' 条当前流进度'" max="100" :value="transfer.percent ?? undefined" />
            <div class="transfer-details">
              <span v-if="transfer.total">已下载约 {{ transfer.received || '0 B' }} / {{ transfer.estimated ? '约 ' : '' }}{{ transfer.total }}</span>
              <span v-else-if="transfer.received">已下载 {{ transfer.received }}</span>
              <span v-if="stale">进度暂未更新，正在等待新数据</span>
              <template v-else-if="transfer.percent != null || transfer.received">
                <span>{{ transfer.speed || '测速中' }}</span>
                <span>{{ transfer.eta ? '预计剩余 ' + transfer.eta : '剩余时间估算中' }}</span>
              </template>
            </div>
          </div>
        </div>
      </div>
      <p v-if="activeUrl" class="muted stream-note">进度和剩余时间按当前流计算，音视频分开下载时会分别计数。完成后显示最终文件大小。</p>
    </section>
  </section>
</template>

<script setup>
import { ref, computed, watch, onMounted, onUnmounted } from 'vue'
import { api, getJson } from '../api.js'
import { batchCounts, projectSizes, rangeSelection, transferProgress } from '../downloadBatches.js'

const text = defineModel({ type: String, default: '' })
const props = defineProps({ jobs: { type: Object, default: () => ({}) }, projects: { type: Array, default: () => [] } })
const emit = defineEmits(['refresh-assets', 'open-assets', 'track-batch'])
const rows = ref([]), selected = ref([]), range = ref(''), warnings = ref([])
const quality = ref('1080p'), cover = ref(true), subtitles = ref(false), supplement = ref(false)
const busy = ref(''), error = ref(''), batches = ref([]), batchId = ref('')
const labels = { queued: '排队中', running: '下载中', failed: '失败', cancelled: '已取消', done: '已完成', skipped: '已跳过', warning: '附件未齐', cancel_requested: '取消中' }
const batch = computed(() => batches.value.find(b => b.id === batchId.value))
const counts = computed(() => batch.value && batchCounts(batch.value))
const ended = computed(() => ['done', 'cancelled', 'failed'].includes(batch.value?.status))
const sizes = computed(() => projectSizes(props.projects))
const job = computed(() => props.jobs[batchId.value])
const activeUrl = computed(() => batch.value?.status === 'running' && batch.value.items.find(r => r.status === 'running')?.url)
const transfer = computed(() => transferProgress(job.value, activeUrl.value) || { stage: '正在获取进度' })
const stale = ref(false)
watch([activeUrl, () => job.value?.updated_at], ([url], _, onCleanup) => {
  stale.value = false
  if (!url) return
  const timer = setTimeout(() => { stale.value = true }, 20000)
  onCleanup(() => clearTimeout(timer))
})
watch(() => batch.value?.status === 'running' && batch.value.id, id => {
  if (id) emit('track-batch', id)
})
// The server reindexes on publication. Read the cached sizes after it catches up.
watch(() => batch.value?.items.filter(row => row.project_dir).length, (count, _, onCleanup) => {
  if (!count) return
  const timer = setTimeout(() => {
    if (batch.value?.items.some(row => row.project_dir && !sizes.value.has(row.project_dir))) emit('refresh-assets')
  }, 3500)
  onCleanup(() => clearTimeout(timer))
})
const hasExisting = computed(() => rows.value.some(r => r.existing))
const skipCount = computed(() => supplement.value && (cover.value || subtitles.value) ? 0 :
  rows.value.filter(row => row.existing && selected.value.includes(row.url)).length)
function batchLabel(b) {
  if (b.status === 'running' && b.paused) return batchCounts(b).running ? '已请求暂停' : '已暂停'
  if (b.status === 'done' && batchCounts(b).retry) return '部分未完成'
  return labels[b.status]
}
function duration(t) {
  return Math.floor(t / 60) + ':' + String(t % 60).padStart(2, '0')
}
watch(text, () => { rows.value = []; selected.value = []; warnings.value = []; error.value = '' })
function applyRange() {
  try { selected.value = rangeSelection(range.value, rows.value); error.value = '' }
  catch (e) { error.value = e.message }
}
async function resolve() {
  if (busy.value) return
  busy.value = 'preview'; error.value = ''; warnings.value = []; rows.value = []
  try {
    const data = await api('/api/download-batches/preview', { text: text.value })
    rows.value = data.items
    warnings.value = data.warnings
    range.value = ''
    selected.value = data.items.filter(row => !row.existing).map(row => row.url)
  } catch (e) { error.value = e.message }
  finally { busy.value = '' }
}
let timer, stopped = false, sequence = 0
async function refresh() {
  clearTimeout(timer)
  const seq = ++sequence
  try {
    const data = await getJson('/api/download-batches')
    if (seq !== sequence || stopped) return
    batches.value = data.batches
    if (!batch.value) batchId.value = data.batches[0]?.id || ''
  } catch (e) { error.value = e.message }
  if (!stopped && seq === sequence) timer = setTimeout(refresh, batches.value.some(b => ['running','cancel_requested'].includes(b.status)) ? 1600 : 10000)
}
async function control(action, payload = {}) {
  if (busy.value) return
  busy.value = action; error.value = ''
  try {
    const data = await api('/api/download-batches/' + action, { id: batchId.value, ...payload })
    batchId.value = data.id
    if (action === 'start') { rows.value = []; selected.value = []; warnings.value = []; text.value = '' }
    await refresh()
  } catch (e) { error.value = e.message }
  finally { busy.value = '' }
}
function submit() {
  const items = rows.value.filter(r => selected.value.includes(r.url))
  control('start', { items, quality: quality.value, cover: cover.value, subtitles: subtitles.value, supplement: supplement.value })
}
function cancel() {
  if (window.confirm('中止当前下载并取消本批剩余视频？已经保存的文件会保留。')) control('cancel')
}
onMounted(refresh)
onUnmounted(() => { stopped = true; clearTimeout(timer) })
</script>

<style scoped>
.batch-panel, .batch-section, .links-composer { display: grid; gap: 16px; min-width: 0; }
.batch-section { padding-top: 18px; border-top: 1px solid var(--line); }
.batch-panel p { margin: 0; font-size: 13px; }
.batch-panel .studio-page-head { margin: 0; }
.batch-panel .links-composer { padding: 16px; gap: 8px; }
.links-composer textarea { width: 100%; min-height: 74px; border: 0; resize: vertical; background: transparent; box-shadow: none; padding: 0; }
.toolbar, .range, .toolbar label, .batch-row { display: flex; align-items: center; gap: 10px; flex-wrap: wrap; }
.toolbar .muted { flex: 1 1 220px; font-size: 13px; }
.toolbar select { width: auto; max-width: 100%; }
.batch-panel input[type=checkbox] { width: 16px; height: 16px; min-height: 16px; margin: 0; accent-color: var(--green); }
.range { margin-left: auto; }
.range input { width: 148px; }
.batch-list { overflow: auto; max-height: min(46vh, 520px); border: 1px solid var(--line-strong); border-radius: 12px; }
.batch-row { padding: 10px 12px; margin: 0; flex-wrap: nowrap; font-size: 14px; font-weight: 400; }
label.batch-row { cursor: pointer; }
.batch-row + .batch-row, .queue-item + .queue-item { border-top: 1px solid var(--line); }
.batch-row:hover { background: var(--focus-ring); }
.batch-title { flex: 1; min-width: 0; overflow-wrap: anywhere; color: inherit; text-decoration: none; }
.batch-row small { max-width: 32%; overflow-wrap: anywhere; text-align: right; }
progress { width: 100%; accent-color: var(--green); height: 8px; }
.queue { font-variant-numeric: tabular-nums; }
.queue-item.transferring { position: sticky; top: 0; bottom: 0; z-index: 1; background: var(--green-soft); box-shadow: inset 3px 0 var(--green); }
.transfer { padding: 0 14px 12px; }
.transfer progress { display: block; height: 7px; }
.transfer-status { color: var(--green); }
.transfer-status b { margin-left: 6px; }
.file-size, .transfer-details, .batch-panel .stream-note { color: var(--muted); font-size: 12px; }
.transfer-details { display: flex; align-items: center; gap: 6px 20px; flex-wrap: wrap; margin-top: 6px; }
.transfer-details span:first-child { margin-right: auto; }
.queue-item .batch-title { display: -webkit-box; -webkit-line-clamp: 2; -webkit-box-orient: vertical; overflow: hidden; }
@media (max-width: 620px) {
  .queue-item .batch-row { flex-wrap: wrap; gap: 5px 10px; }
  .queue-item .batch-title { flex-basis: calc(100% - 42px); }
  .queue-item .batch-row small { max-width: 100%; }
  .queue-item .batch-row small:first-of-type { margin-left: auto; }
  .transfer-details { gap: 4px 12px; }
}
</style>
