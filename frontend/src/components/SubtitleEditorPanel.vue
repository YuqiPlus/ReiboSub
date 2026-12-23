<template>
  <section class="panel subtitle-editor editor-studio aegi-editor" @keydown="onWorkspaceKey">
    <header class="studio-page-head">
      <div><span class="studio-kicker">字幕精修</span><h2 :title="subtitlePath">{{ saveReady || cues.length ? fileLabel(subtitlePath) : '字幕工作台' }}</h2><p>{{ cues.length ? `${cues.length} 条 · 选中一行即可编辑` : '打开字幕和配套视频，从一条开始。' }}</p></div>
      <div class="toolbar editor-save-actions">
        <span class="editor-save-state" :class="{ dirty }" role="status">{{ dirty ? '有未保存修改' : cues.length ? '已保存' : '' }}</span>
        <button class="secondary" type="button" :disabled="loading || !canUndo" aria-keyshortcuts="Control+Z Meta+Z"
          :title="`撤回最近修改（${undoCount} 步可撤回；输入框外：Ctrl / ⌘ + Z）`" @click="$emit('undo')">↶ 撤回</button>
        <button :disabled="loading || !saveReady || !cues.length" title="另存副本：Ctrl / ⌘ + S" aria-keyshortcuts="Control+S Meta+S"
          @click="$emit('save-subtitle-as')">另存副本</button>
        <details class="editor-save-more"><summary aria-label="更多保存选项">•••</summary><button class="secondary" :disabled="loading || !saveReady || !cues.length" @click="$emit('save-subtitle')">覆盖原字幕</button></details>
        <details class="aegi-shortcuts" @keydown.esc="closeShortcuts">
          <summary>快捷键</summary>
          <section class="aegi-shortcuts-panel" aria-label="字幕精修快捷键">
            <div v-for="group in shortcutGroups" :key="group.label">
              <h3>{{ group.label }}</h3>
              <dl><div v-for="[keys, description] in group.items" :key="keys"><dt><kbd>{{ keys }}</kbd></dt><dd>{{ description }}</dd></div></dl>
            </div>
            <p><kbd>Esc</kbd> 收起 · Mac 可用 <kbd>⌘</kbd> 代替 <kbd>Ctrl</kbd></p>
          </section>
        </details>
      </div>
    </header>

    <details class="editor-file-details studio-disclosure" :open="!saveReady">
      <summary>字幕与配套视频</summary>
      <div class="editor-file-grid"><label for="subtitleEditorPath">字幕文件<input id="subtitleEditorPath" :value="subtitlePath" placeholder="选择或填写 SRT 文件路径" @input="$emit('update:subtitlePath', $event.target.value)" @keydown.enter.prevent="$emit('load-subtitle')" /></label><button class="secondary" :disabled="loading" @click="$emit('load-subtitle')">{{ loading ? '加载中…' : '加载字幕' }}</button><label for="subtitleEditorVideoPath">配套视频<input id="subtitleEditorVideoPath" :value="videoPath" placeholder="填写配套视频路径，启用播放和校时" @input="$emit('update:videoPath', $event.target.value)" /></label></div>
      <p v-if="cues.length && !saveReady" class="status bad">路径已改变，请先加载；当前内容不会写入未加载的文件。</p>
    </details>
    <p v-if="status && !status.startsWith('已加载') && !status.startsWith('已保存')" class="editor-feedback" :class="statusClass" role="status">{{ status }}</p>

    <div v-if="!saveReady && !cues.length" class="studio-empty"><AppIcon name="edit" :size="32" /><h3>还没有打开字幕</h3><p>可从素材库进入精修，或在上方加载 SRT 文件。</p><button class="secondary" @click="$emit('open-assets')">去素材库选择</button></div>
    <div v-else class="aegi-workbench">
      <div class="aegi-editor-deck">
      <section class="aegi-preview" aria-label="视频预览">
        <div class="aegi-pane-heading"><strong>视频预览</strong><label v-if="videoUrl"><input v-model="autoSeek" type="checkbox" />点行时定位</label></div>
        <div v-if="videoUrl" class="subtitle-video-stage">
          <video :key="videoUrl" ref="videoRef" :src="videoUrl" controls playsinline preload="metadata" @loadedmetadata="onVideoLoaded" @durationchange="onVideoLoaded" @timeupdate="onVideoTimeUpdate" @seeking="onVideoSeeking" @seeked="onVideoTimeUpdate" @emptied="resetVideoState" @error="onVideoError"></video>
          <div v-if="videoOverlayText" class="subtitle-video-overlay"><span>{{ videoOverlayText }}</span></div>
        </div>
        <div v-else class="editor-no-video"><AppIcon name="video" :size="28" /><p>添加配套视频，即可试听和校准时间。</p><button class="secondary mini" @click="openVideoFile">添加视频路径</button></div>
        <div class="editor-player-toolbar"><button class="mini subtitle-play-button" type="button" :disabled="!videoReady || !activeCue" title="字幕表按空格，或在文字框按 Alt + Enter" aria-keyshortcuts="Alt+Enter" @click="playCue(activeCue)"><AppIcon name="play" :size="13" />播放本条</button><span>{{ currentTimeLabel }}<template v-if="durationLabel"> / {{ durationLabel }}</template></span></div>
        <p v-if="videoError || previewError" class="status bad" role="alert">{{ videoError || previewError }}</p>
      </section>

      <section class="aegi-compose" aria-label="当前字幕编辑">
        <SubtitleTimingLane :media-path="videoPath" :cue="activeCue" :duration="videoDuration" :current-time="currentTime" :disabled="loading || !videoReady" @seek="seekVideo" @set-boundary="setWaveformBoundary" />
        <div v-if="activeCue" :key="activeCue.uid" class="aegi-current-cue">
          <div class="aegi-pane-heading"><strong>第 {{ activeCueIndex + 1 }} 条</strong><span class="aegi-duration">时长 {{ durationFor(activeCue) }}</span></div>
          <div class="aegi-time-editor">
            <div v-for="field in timeFields" :key="field.key" class="aegi-time-field">
              <label :for="field.key">{{ field.label }}</label>
              <div><input :id="field.key" :value="activeCue[field.key]" :disabled="loading" spellcheck="false" :aria-label="field.label + '时间'"
                @focus="beginField(activeCue.uid, field.key)" @input="updateField(activeCue.uid, field.key, $event.target.value)" @blur="endField(activeCue.uid, field.key)" />
              <button class="secondary mini" type="button" :disabled="!videoReady || loading" :title="`将播放头设为${field.label}时间；字幕表中快捷键 ${field.boundary === 'start' ? '[' : ']'}`"
                @click="setCueBoundary(activeCue.uid, field.boundary)">取当前帧</button></div>
            </div>
          </div>
          <label class="sr-only" for="activeSubtitleCueText">当前字幕文字</label>
          <textarea id="activeSubtitleCueText" ref="textRef" rows="3" :data-subtitle-textarea="activeCue.uid" :value="activeCue.text" :disabled="loading"
            @focus="beginField(activeCue.uid, 'text')" @input="updateField(activeCue.uid, 'text', $event.target.value)" @blur="endField(activeCue.uid, 'text')" @keydown="onTextKey" />
          <div class="aegi-cue-actions">
            <button class="secondary mini" type="button" :disabled="loading || activeCueIndex <= 0" @click="selectAdjacent(-1, { focusEditor: true })">上一条</button>
            <button type="button" class="mini" :disabled="loading || activeCueIndex >= cues.length - 1" title="文字编辑时按 Enter 切到下一条" @click="commitCue(true)">下一条 <kbd>Enter</kbd></button>
            <span class="aegi-inline-keys"><span><kbd>Ctrl+Enter</kbd> 留在本条</span><span><kbd>Shift+Enter</kbd> 换行</span></span>
          </div>
          <details class="cue-timing-tools"><summary>校时微调与行操作</summary>
            <div v-for="field in timeFields" :key="field.key" class="cue-nudge-row">
              <span>{{ field.label }}</span>
              <button class="secondary mini" type="button" :disabled="loading" :aria-label="`${field.label}时间提前 0.1 秒`" @click="$emit('nudge-cue', activeCue.uid, field.boundary, -0.1)">−0.1s</button>
              <button class="secondary mini" type="button" :disabled="loading" :aria-label="`${field.label}时间延后 0.1 秒`" @click="$emit('nudge-cue', activeCue.uid, field.boundary, 0.1)">＋0.1s</button>
              <button class="ghost mini" type="button" :disabled="loading || (field.boundary === 'start' ? activeCueIndex === 0 : activeCueIndex === cues.length - 1)"
                @click="$emit('snap-cue', activeCue.uid, field.boundary, field.boundary === 'start' ? 'prev' : 'next')">{{ field.boundary === 'start' ? '接上条' : '接下条' }}</button>
            </div>
            <div class="toolbar cue-structure-actions">
              <button class="secondary mini" :disabled="loading" @click="$emit('insert-cue', activeCue.uid, 'before')">前面新增</button>
              <button class="ghost mini" :disabled="loading || activeCueIndex === 0" @click="$emit('merge-prev', activeCue.uid)">合并到上一条</button>
              <button class="ghost mini" :disabled="loading || activeCueIndex === cues.length - 1" @click="$emit('merge-next', activeCue.uid)">合并下一条</button>
              <button class="ghost mini" :disabled="loading" @click="$emit('strip-breaks', activeCue.uid)">去除换行</button>
              <button class="danger secondary mini" :disabled="loading" @click="$emit('delete-cue', activeCue.uid)">删除本条</button>
            </div>
          </details>
        </div>
        <p v-else class="aegi-audio-placeholder">从下方新增或选择一条字幕。</p>
      </section>
      </div>

      <section class="aegi-grid-panel" aria-label="字幕表">
        <div class="editor-list-toolbar aegi-grid-toolbar"><div class="aegi-grid-title"><strong>字幕表</strong><span>{{ visibleCues.length }} / {{ cues.length }}</span></div>
          <span class="aegi-grid-keys" title="选中表格中的一行后使用"><kbd>↑</kbd><kbd>↓</kbd> 选条 · <kbd>空格</kbd> 播放 · <kbd>[</kbd><kbd>]</kbd> 定起止</span>
          <label class="studio-search"><AppIcon name="search" :size="17" /><input ref="cueSearchRef" v-model="cueQuery" type="search" aria-label="查找字幕" title="字幕表中按 / 查找" placeholder="查找字幕、编号或时间" /></label>
          <div class="toolbar"><button type="button" class="secondary mini" :disabled="loading || !videoReady" @click="addCueAtCurrentTime">此刻新增</button><button type="button" class="secondary mini" :disabled="loading" title="字幕表中按 Insert 后插，Alt + Insert 前插" @click="insertAfterSelection">后面新增</button></div>
        </div>
        <div v-if="!visibleCues.length" class="aegi-table-empty"><span>{{ cueQuery ? '没有匹配的字幕' : '没有字幕条目' }}</span><button v-if="cueQuery" type="button" class="ghost mini" @click="cueQuery = ''">清除搜索</button></div>
        <div v-else ref="tableViewport" class="aegi-grid-scroll">
          <table role="grid" aria-label="字幕条目，上下键选中，回车编辑" class="aegi-grid">
            <colgroup><col class="aegi-col-number" /><col class="aegi-col-time" /><col class="aegi-col-time" /><col class="aegi-col-duration" /><col /></colgroup>
            <thead><tr><th scope="col">#</th><th scope="col">开始</th><th scope="col">结束</th><th scope="col">时长</th><th scope="col">字幕正文</th></tr></thead>
            <tbody>
              <tr v-for="{ cue, index } in visibleCues" :key="cue.uid" :data-subtitle-cue="cue.uid"
                :class="{ selected: activeCueUid === cue.uid, focused: focusedCueUid === cue.uid, playing: currentCue?.uid === cue.uid }"
                :tabindex="keyboardRowUid === cue.uid ? 0 : -1" :aria-selected="activeCueUid === cue.uid"
                @click="selectCue(cue.uid, { focusGrid: true })" @dblclick="selectCue(cue.uid, { focusEditor: true })" @keydown="onRowKey($event, cue.uid)">
                <th scope="row">{{ index + 1 }}</th><td>{{ cue.start_time }}</td><td>{{ cue.end_time }}</td><td>{{ durationFor(cue) }}</td>
                <td class="aegi-grid-text" :title="cue.text">{{ gridText(cue.text) }}</td>
              </tr>
            </tbody>
          </table>
        </div>
      </section>

    <details class="editor-batch studio-disclosure">
      <summary class="section-title">
        <b>检查与批量清理</b>
        <span class="editor-check-count">{{ pairIssues.length ? `${pairIssues.length} 处符号待检查` : speakerCandidates.length ? `${speakerCandidates.length} 类说话者候选` : '未发现待检查项' }}</span>
      </summary>
      <div v-if="cues.length" class="mechanical-check-summary">
        <span class="badge done">实时机械检查</span>
        <b>{{ speakerCandidates.length }} 类说话者候选 · {{ pairIssues.length }} 处符号待检查</b>
        <span class="muted">字幕文字或结构变化后会自动重新计算，不调用大模型。</span>
      </div>
      <div class="toolbar editor-tools">
        <button class="secondary mini" :disabled="!cues.length" @click="$emit('strip-all-breaks')">全部去异常换行</button>
        <button class="secondary mini" :disabled="!cues.length" @click="$emit('strip-trailing-commas')">删除结尾逗号</button>
        <button class="ghost mini" :disabled="!cues.length" @click="$emit('remove-empty')">删除空字幕</button>
      </div>
      <div class="speaker-candidate-tool">
        <div class="speaker-candidate-head">
          <div>
            <b>说话者前缀候选</b>
            <span class="muted">Glossary 已确认人物会默认勾选；重复短标签只提示，不自动选。</span>
          </div>
          <button
            class="secondary mini"
            type="button"
            :disabled="!selectedSpeakerCandidateCount"
            @click="$emit('strip-speaker-candidates')"
          >去除已选（{{ selectedSpeakerCandidateCount }} 类）</button>
        </div>
        <div v-if="speakerCandidates.length" class="speaker-candidate-list">
          <label
            v-for="candidate in speakerCandidates"
            :key="candidate.id"
            class="speaker-candidate-item"
            :class="candidate.recommended ? 'recommended' : 'review'"
          >
            <input
              type="checkbox"
              :checked="selectedSpeakerCandidateIds.includes(candidate.id)"
              @change="$emit('toggle-speaker-candidate', { id: candidate.id, selected: $event.target.checked })"
            />
            <span>
              <b>{{ candidate.name }}</b>
              <small>{{ candidate.count }} 条 · {{ candidate.reason }}</small>
            </span>
            <em>{{ candidate.recommended ? '可安全去除' : '待确认' }}</em>
          </label>
        </div>
        <p v-else class="muted">没有发现符合安全规则的“说话者 + 冒号”前缀。</p>
      </div>
      <div>
        <label for="subtitlePrefixNames">手动补充名前缀（高级）</label>
        <div class="prefix-tool-row">
          <input
            id="subtitlePrefixNames"
            :value="prefixNames"
            placeholder="朴宝英, 禧主, 小昱"
            @input="$emit('update:prefixNames', $event.target.value)"
            @keydown.enter.prevent="$emit('strip-prefixes')"
          />
          <button class="secondary mini" :disabled="!cues.length || !prefixNames.trim()" @click="$emit('strip-prefixes')">删除名前缀</button>
        </div>
        <p class="muted">手动工具仍支持“名字 + 空格 / 冒号”；自动候选只处理更安全的“人物名 + 冒号”。</p>
      </div>

    <div v-if="pairIssues.length" class="pair-issue-panel">
      <div class="pair-issue-head">
        <div>
          <b>成对符号待检查</b>
          <span>{{ pairIssues.length }} 处，已自动随字幕更新</span>
        </div>
        <button
          v-if="pairAutoRepairCount"
          class="secondary mini"
          type="button"
          @click="$emit('repair-auto-pair-issues')"
        >修复明确错配（{{ pairAutoRepairCount }}）</button>
      </div>
      <div class="pair-issue-list">
        <article
          v-for="issue in pairIssues"
          :key="issue.issueId"
          class="pair-issue-item"
          :class="{ active: focusedCueUid === issue.uid }"
        >
          <div>
            <b>#{{ issue.cueNumber }} · {{ issue.start_time || '--' }} → {{ issue.end_time || '--' }}</b>
            <span>{{ pairIssueLabel(issue) }}</span>
            <p>{{ issue.text }}</p>
          </div>
          <div class="pair-issue-actions">
            <button class="secondary mini" type="button" @click="$emit('focus-pair-issue', issue.uid)">定位</button>
            <button
              v-if="issue.suggestionAvailable"
              class="ghost mini"
              type="button"
              @click="$emit('repair-pair-issue', issue)"
            >{{ pairRepairActionLabel(issue) }}</button>
            <button v-if="issue.missingSymbol" class="ghost mini" type="button" @click="$emit('copy-pair-symbol', issue.missingSymbol)">复制 {{ issue.missingSymbol }}</button>
          </div>
        </article>
      </div>
    </div>

    </details>

    </div>
  </section>
</template>

<script setup>
import { computed, nextTick, onBeforeUnmount, ref, watch } from 'vue'
import { buildSubtitleCuePreview, formatSrtTime, getSubtitlePreviewState } from '../subtitleEditorTools.js'
import AppIcon from './AppIcon.vue'
import SubtitleTimingLane from './SubtitleTimingLane.vue'
import { fileLabel, visibleSubtitleRows } from '../studioTools.js'
import { subtitleAltIntent, subtitleBounds, subtitleEditIntent, subtitleGridIntent } from '../subtitleWorkspace.js'

const props = defineProps({
  subtitlePath: { type: String, default: '' },
  videoPath: { type: String, default: '' },
  cues: { type: Array, default: () => [] },
  loading: { type: Boolean, default: false },
  dirty: { type: Boolean, default: false },
  saveReady: { type: Boolean, default: false },
  status: { type: String, default: '' },
  statusClass: { type: String, default: '' },
  prefixNames: { type: String, default: '' },
  speakerCandidates: { type: Array, default: () => [] },
  selectedSpeakerCandidateIds: { type: Array, default: () => [] },
  canUndo: { type: Boolean, default: false },
  undoCount: { type: Number, default: 0 },
  pairIssues: { type: Array, default: () => [] },
  focusedCueUid: { type: String, default: '' },
})

const emit = defineEmits([
  'update:subtitlePath',
  'update:videoPath',
  'update:prefixNames',
  'toggle-speaker-candidate',
  'strip-speaker-candidates',
  'load-subtitle',
  'save-subtitle',
  'save-subtitle-as',
  'begin-cue-edit',
  'end-cue-edit',
  'update-cue',
  'delete-cue',
  'merge-prev',
  'merge-next',
  'strip-breaks',
  'strip-all-breaks',
  'strip-trailing-commas',
  'focus-pair-issue',
  'copy-pair-symbol',
  'repair-pair-issue',
  'repair-auto-pair-issues',
  'remove-empty',
  'strip-prefixes',
  'undo',
  'add-cue-at-time',
  'insert-cue',
  'set-cue-boundary',
  'nudge-cue',
  'snap-cue',
  'open-assets',
])

const activeCueUid = ref(props.cues[0]?.uid || '')
const cueQuery = ref('')
const matchingUids = ref(new Set())
const tableViewport = ref(null)
const textRef = ref(null)
const cueSearchRef = ref(null)
const autoSeek = ref(true)
const timeFields = [
  { key: 'start_time', label: '开始', boundary: 'start' },
  { key: 'end_time', label: '结束', boundary: 'end' },
]
const shortcutGroups = [
  { label: '文字编辑', items: [['Enter', '切到下一条'], ['Ctrl + Enter', '结束本次编辑，留在本条'], ['Shift + Enter', '插入换行']] },
  { label: '文字框或字幕表', items: [['Alt + ↑ / ↓', '切换上一条 / 下一条'], ['Alt + Enter', '播放本条']] },
  { label: '字幕表（先选中一行）', items: [
    ['↑ / ↓', '选择上一条 / 下一条'], ['Home / End', '选择第一条 / 最后一条'], ['Enter', '进入当前条文字框'], ['空格', '播放本条'],
    ['← / →', '移动播放头 0.1 秒'], ['Shift + ← / →', '移动播放头 0.01 秒'], ['[ / ]', '用播放头设置开始 / 结束时间'],
    ['Insert / Alt + Insert', '后插 / 前插一条'], ['Delete', '删除本条（可撤回）'], ['/', '查找字幕'],
  ] },
  { label: '波形（焦点在起止边界）', items: [['← / →', '提前 / 延后 0.1 秒'], ['Shift + ← / →', '提前 / 延后 0.01 秒']] },
  { label: '工作台', items: [['Ctrl + S', '另存副本'], ['Ctrl + Z', '撤回最近操作（输入框外）']] },
]
function closeShortcuts(event) {
  const details = event.currentTarget
  if (details.open) {
    event.stopPropagation()
    event.preventDefault()
    details.open = false
    details.querySelector('summary')?.focus()
  }
}
const activeCueIndex = computed(() => props.cues.findIndex(cue => cue.uid === activeCueUid.value))
const activeCue = computed(() => props.cues[activeCueIndex.value] || null)
// Keep search membership stable while the user types in an editor, so an edit
// cannot remove its own focused textarea from the page.
watch([cueQuery, () => props.cues.map(cue => cue.uid).join('|')], () => {
  matchingUids.value = new Set(visibleSubtitleRows(props.cues, cueQuery.value).map(row => row.cue.uid))
}, { immediate: true })
const visibleCues = computed(() => props.cues.map((cue, index) => ({ cue, index })).filter(row => matchingUids.value.has(row.cue.uid)))
const keyboardRowUid = computed(() => matchingUids.value.has(activeCueUid.value) ? activeCueUid.value : visibleCues.value[0]?.cue.uid)
watch(() => props.cues, (cues, previous = []) => {
  if (!cues.some(cue => cue.uid === activeCueUid.value)) {
    const previousIndex = previous.findIndex(cue => cue.uid === activeCueUid.value)
    activeCueUid.value = cues[Math.max(0, Math.min(previousIndex, cues.length - 1))]?.uid || ''
  }
})
watch(() => props.focusedCueUid, uid => {
  if (!uid || !props.cues.some(cue => cue.uid === uid)) return
  if (!matchingUids.value.has(uid)) cueQuery.value = ''
  activeCueUid.value = uid
}, { immediate: true })
function cueRow(uid) {
  if (!tableViewport.value || typeof CSS === 'undefined') return null
  return tableViewport.value.querySelector(`[data-subtitle-cue="${CSS.escape(uid)}"]`)
}
function scrollCueRow(row) {
  const viewport = tableViewport.value
  if (!viewport || !row) return
  const view = viewport.getBoundingClientRect()
  const rect = row.getBoundingClientRect()
  const top = view.top + (viewport.querySelector('thead')?.offsetHeight || 0)
  if (rect.top < top) viewport.scrollTop -= top - rect.top
  else if (rect.bottom > view.bottom) viewport.scrollTop += rect.bottom - view.bottom
}
async function selectCue(uid, { focusGrid = false, focusEditor = false, seek = true } = {}) {
  const cue = props.cues.find(c => c.uid === uid)
  if (!cue || props.loading) return
  if (!matchingUids.value.has(uid)) cueQuery.value = ''
  if (seek && autoSeek.value) {
    const timing = subtitleBounds(cue)
    if (timing) seekVideo(timing.start)
  }
  activeCueUid.value = uid
  await nextTick()
  const row = cueRow(uid)
  scrollCueRow(row)
  if (focusGrid) row?.focus({ preventScroll: true })
  if (focusEditor) textRef.value?.focus({ preventScroll: true })
}
async function selectAdjacent(delta, options) {
  const cue = props.cues[activeCueIndex.value + delta]
  if (!cue) return
  await selectCue(cue.uid, options)
}
async function onRowKey(event, uid) {
  if (props.loading) return
  const intent = subtitleGridIntent(event)
  if (!intent) return
  const rows = visibleCues.value
  const index = rows.findIndex(row => row.cue.uid === uid)
  if (index < 0 || (['play', 'seek', 'boundary'].includes(intent.action) && !videoReady.value)) return
  event.preventDefault()
  if (['move', 'first', 'last'].includes(intent.action)) {
    const i = intent.action === 'first' ? 0 : intent.action === 'last' ? rows.length - 1 : index + intent.delta
    if (rows[i]) await selectCue(rows[i].cue.uid, { focusGrid: true })
  } else if (intent.action === 'edit') {
    await selectCue(uid, { focusEditor: true, seek: false })
  } else if (intent.action === 'play') {
    playCue(rows[index].cue)
  } else if (intent.action === 'seek') {
    seekVideo(playerTime() + intent.delta)
  } else if (intent.action === 'boundary') {
    setCueBoundary(uid, intent.edge)
  } else if (intent.action === 'insert') {
    emit('insert-cue', uid, intent.direction)
  } else if (intent.action === 'delete') {
    emit('delete-cue', uid)
    await nextTick()
    if (activeCueUid.value) await selectCue(activeCueUid.value, { focusGrid: true, seek: false })
  } else if (intent.action === 'search') {
    cueSearchRef.value?.focus()
    cueSearchRef.value?.select()
  }
}
function beginField(uid, field) {
  emit('begin-cue-edit', { uid, field })
}
function endField(uid, field) {
  emit('end-cue-edit', { uid, field })
}
function updateField(uid, field, value) {
  emit('update-cue', { uid, patch: { [field]: value } })
}
function commitCue(advance) {
  if (!activeCue.value || props.loading) return
  const uid = activeCueUid.value
  endField(uid, 'text')
  if (advance && activeCueIndex.value < props.cues.length - 1) {
    selectAdjacent(1, { focusEditor: true })
  } else {
    textRef.value?.focus({ preventScroll: true })
    beginField(uid, 'text')
  }
}
function onTextKey(event) {
  const action = subtitleEditIntent(event)
  if (!action) return
  event.preventDefault()
  commitCue(action === 'next')
}
function onWorkspaceKey(event) {
  if (event.defaultPrevented || event.isComposing || event.keyCode === 229 || props.loading) return
  const alt = subtitleAltIntent(event)
  if (alt) {
    const fromText = event.target === textRef.value
    const fromGrid = Boolean(event.target?.closest?.('tr[data-subtitle-cue]'))
    if (!activeCue.value || (!fromText && !fromGrid)) return
    if (alt.action === 'adjacent') {
      event.preventDefault()
      selectAdjacent(alt.delta, { focusEditor: fromText, focusGrid: fromGrid })
    } else if (videoReady.value) {
      event.preventDefault()
      playCue(activeCue.value)
    }
    return
  }
  if (event.altKey || !(event.ctrlKey || event.metaKey) || event.key.toLowerCase() !== 's') return
  if (!props.loading && props.saveReady && props.cues.length) {
    event.preventDefault()
    emit('save-subtitle-as')
  }
}
function insertAfterSelection() {
  if (activeCue.value) emit('insert-cue', activeCueUid.value, 'after')
  else emit('add-cue-at-time', playerTime())
}
function gridText(text) {
  return text?.trim() ? text.trim().replace(/\s*\n\s*/g, ' ↵ ') : '（空字幕）'
}
function durationFor(cue) {
  const timing = subtitleBounds(cue)
  return timing ? `${(timing.end - timing.start).toFixed(3)} s` : '—'
}
async function openVideoFile() {
  const input = document.getElementById('subtitleEditorVideoPath')
  input?.closest('details')?.setAttribute('open', '')
  await nextTick()
  input?.focus()
}
async function revealCue(uid) {
  await selectCue(uid, { seek: false })
}
defineExpose({ revealCue })

const videoRef = ref(null)
const currentTime = ref(0)
const videoDuration = ref(0)
const videoReady = ref(false)
const videoError = ref('')
const previewCueUid = ref('')
const previewWindow = ref(null)
const previewError = ref('')
let previewPlayToken = 0

const videoUrl = computed(() => {
  const path = String(props.videoPath || '').trim()
  return path ? `/api/file?path=${encodeURIComponent(path)}` : ''
})
const selectedSpeakerCandidateCount = computed(() => props.selectedSpeakerCandidateIds.length)
const pairAutoRepairCount = computed(() => props.pairIssues.filter((issue) => issue.autoRepairable).length)

function pairIssueLabel(issue) {
  if (issue.type === 'mismatched_close') {
    return `全/半角错配：${issue.actualSymbol} 应为 ${issue.replacementSymbol} · ${issue.pairName}`
  }
  if (issue.type === 'distant_pair') {
    return `配对跨度异常：#${issue.relatedCueNumber} → #${issue.cueNumber}，跨 ${issue.cueSpan} 条 · ${issue.pairName}`
  }
  if (issue.type === 'crossed_pair') return `符号嵌套顺序交叉 · ${issue.pairName}`
  if (issue.type === 'missing_close') return `缺右符号：${issue.missingSymbol} · ${issue.pairName}`
  return `缺左符号：${issue.missingSymbol} · ${issue.pairName}`
}

function pairRepairActionLabel(issue) {
  if (issue.type === 'mismatched_close') return `替换为 ${issue.replacementSymbol}`
  if (issue.type === 'missing_close') return `补到本条末尾 ${issue.missingSymbol}`
  return `补到本条开头 ${issue.missingSymbol}`
}
const currentTimeLabel = computed(() => formatSrtTime(currentTime.value))
const durationLabel = computed(() => videoDuration.value > 0 ? formatSrtTime(videoDuration.value) : '')
const previewCue = computed(() => props.cues.find((cue) => cue.uid === previewCueUid.value) || null)
const currentCue = computed(() => {
  if (!videoReady.value) return null
  const seconds = currentTime.value
  return props.cues.find(cue => {
    const start = cue.start
    const end = cue.end
    return start <= seconds && seconds < end
  }) || null
})
const videoOverlayText = computed(() => {
  if (!previewWindow.value) return currentCue.value?.text || ''
  return getSubtitlePreviewState(previewWindow.value, currentTime.value).active ? previewCue.value?.text || '' : ''
})

watch(() => props.videoPath, () => resetVideoState({ pause: true }))
watch(previewCue, (cue) => {
  if (!cue && previewCueUid.value) clearCuePreview()
})

onBeforeUnmount(() => clearCuePreview({ pause: true }))

function resetVideoState({ pause = false } = {}) {
  clearCuePreview({ pause })
  currentTime.value = 0
  videoDuration.value = 0
  videoReady.value = false
  videoError.value = ''
  previewError.value = ''
}

function onVideoLoaded() {
  const player = videoRef.value
  if (!player) return
  const firstMetadata = !videoReady.value
  const duration = Number(player.duration)
  videoDuration.value = Number.isFinite(duration) && duration > 0 ? duration : 0
  videoReady.value = true
  videoError.value = ''
  const timing = firstMetadata && autoSeek.value ? subtitleBounds(activeCue.value) : null
  if (timing) seekVideo(timing.start)
  syncVideoTime()
}

function syncVideoTime() {
  const seconds = Number(videoRef.value?.currentTime)
  if (Number.isFinite(seconds) && seconds >= 0) currentTime.value = seconds
}

function onVideoTimeUpdate() {
  syncVideoTime()
  const preview = previewWindow.value
  if (!preview) return
  const seconds = currentTime.value
  if (seconds + 0.02 < preview.seekTime) {
    clearCuePreview()
    return
  }
  if (getSubtitlePreviewState(preview, seconds, { tolerance: 0.02 }).shouldStop) {
    const player = videoRef.value
    clearCuePreview({ pause: true })
    if (!player) return
    player.currentTime = preview.stopTime
    currentTime.value = preview.stopTime
  }
}

function onVideoSeeking() {
  syncVideoTime()
  const preview = previewWindow.value
  if (!preview) return
  if (currentTime.value < preview.seekTime || currentTime.value >= preview.stopTime) {
    clearCuePreview()
  }
}

function onVideoError() {
  clearCuePreview()
  videoReady.value = false
  previewError.value = ''
  videoError.value = '视频加载失败，请检查路径或视频格式。'
}

function playerTime() {
  syncVideoTime()
  return currentTime.value
}

function seekVideo(seconds) {
  const player = videoRef.value
  if (!player || !videoReady.value || !Number.isFinite(seconds)) return
  clearCuePreview({ pause: true })
  const time = Math.min(videoDuration.value || seconds, Math.max(0, seconds))
  player.currentTime = time
  currentTime.value = time
}

function addCueAtCurrentTime() {
  emit('add-cue-at-time', playerTime())
}

function setCueBoundary(uid, boundary) {
  emit('set-cue-boundary', uid, boundary, playerTime())
}

function setWaveformBoundary({ edge, time }) {
  if (activeCue.value && !props.loading) emit('set-cue-boundary', activeCueUid.value, edge, time)
}

function playCue(cue) {
  const player = videoRef.value
  if (!player || !videoReady.value || !cue) return
  let preview
  try {
    preview = buildSubtitleCuePreview(cue, { videoDuration: videoDuration.value })
  } catch (error) {
    clearCuePreview()
    previewError.value = error.message || '这条字幕的时间无效，无法播放。'
    return
  }
  previewPlayToken += 1
  const token = previewPlayToken
  previewError.value = ''
  previewCueUid.value = preview.cueUid
  previewWindow.value = preview
  player.pause()
  player.currentTime = preview.seekTime
  currentTime.value = preview.seekTime
  const playResult = player.play()
  if (playResult?.catch) {
    playResult.catch((error) => {
      if (token !== previewPlayToken || error?.name === 'AbortError') return
      clearCuePreview()
      previewError.value = '浏览器未能开始播放，请点击视频后再试。'
    })
  }
}

function clearCuePreview({ pause = false } = {}) {
  previewPlayToken += 1
  if (pause) videoRef.value?.pause()
  previewCueUid.value = ''
  previewWindow.value = null
}
</script>
