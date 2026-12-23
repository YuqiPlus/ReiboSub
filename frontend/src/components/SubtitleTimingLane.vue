<template>
  <section class="aegi-audio" aria-label="音频波形校时">
    <div class="aegi-audio-head">
      <strong>音频波形</strong>
      <span v-if="status" role="status">{{ status }}</span>
      <span v-else>点击定位 · 拖动边界改时间</span>
      <button v-if="failed" type="button" class="ghost mini" @click="refreshVersion += 1">重试</button>
    </div>
    <div v-if="windowRange" ref="track" class="aegi-audio-track"
      @pointerdown="trackPointerDown" @pointermove="moveBoundary" @pointerup="finishBoundary" @pointercancel="cancelBoundary" @lostpointercapture="cancelBoundary">
      <svg v-if="peaks.length" class="aegi-waveform" viewBox="0 0 640 64" preserveAspectRatio="none" aria-hidden="true">
        <path :d="waveformPath" />
      </svg>
      <div class="aegi-audio-midline" aria-hidden="true" />
      <div class="aegi-audio-selection" :style="{ left: pct(selection?.start), right: `${100 - relative(selection?.end)}%` }" aria-hidden="true" />
      <div v-if="inside(currentTime)" class="aegi-audio-playhead" :style="{ left: pct(currentTime) }" aria-hidden="true" />
      <template v-for="edge in edges" :key="edge">
        <button v-if="inside(selection?.[edge])" type="button" class="aegi-audio-handle" :class="`edge-${edge}`"
          :style="{ left: pct(selection[edge]) }" :aria-label="`调整${edge === 'start' ? '开始' : '结束'}时间`"
          :title="`${formatSrtTime(selection[edge])} · ← / → 微调 0.1 秒，按住 Shift 微调 0.01 秒`"
          aria-keyshortcuts="ArrowLeft ArrowRight Shift+ArrowLeft Shift+ArrowRight" :disabled="disabled"
          @pointerdown.stop.prevent="startBoundary(edge, $event)" @keydown="nudgeBoundary(edge, $event)" />
      </template>
    </div>
    <div v-if="windowRange" class="aegi-audio-scale" aria-hidden="true">
      <span>{{ formatSrtTime(windowRange.start) }}</span>
      <span>{{ formatSrtTime(windowRange.start + windowRange.duration) }}</span>
    </div>
    <p v-else class="aegi-audio-placeholder">{{ mediaPath ? '视频就绪且当前条目时间有效后显示波形' : '添加配套视频后，可用波形校时' }}</p>
  </section>
</template>

<script setup>
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import { formatSrtTime } from '../subtitleEditorTools.js'
import { clampBoundary, subtitleBounds, waveformWindow } from '../subtitleWorkspace.js'

const props = defineProps({
  mediaPath: { type: String, default: '' },
  cue: { type: Object, default: null },
  duration: { type: Number, default: 0 },
  currentTime: { type: Number, default: 0 },
  disabled: { type: Boolean, default: false },
})
const emit = defineEmits(['seek', 'set-boundary'])
const edges = ['start', 'end']
const track = ref(null)
const peaks = ref([])
const status = ref('')
const failed = ref(false)
const drag = ref(null)
const refreshVersion = ref(0)
let controller
const bounds = computed(() => subtitleBounds(props.cue))
const windowRange = computed(() => waveformWindow(props.cue, props.duration))
const requestKey = computed(() => windowRange.value && props.mediaPath
  ? JSON.stringify([props.mediaPath, windowRange.value.start, windowRange.value.duration]) : '')
const selection = computed(() => drag.value ? { ...bounds.value, [drag.value.edge]: drag.value.time } : bounds.value)
const waveformPath = computed(() => {
  const gain = Math.max(.12, ...peaks.value)
  return peaks.value.map((p, i) => {
    const x = (i + .5) * 640 / peaks.value.length
    const half = Math.max(.5, p / gain * 28)
    return `M${x.toFixed(1)},${(32 - half).toFixed(1)}V${(32 + half).toFixed(1)}`
  }).join('')
})

watch([requestKey, refreshVersion], async ([key]) => {
  controller?.abort()
  cancelBoundary()
  peaks.value = []
  status.value = ''
  failed.value = false
  if (!key || typeof window === 'undefined') return
  const [path, start, duration] = JSON.parse(key)
  const request = new AbortController()
  controller = request
  status.value = '读取原音…'
  try {
    const res = await fetch(`/api/subtitle-editor/waveform?${new URLSearchParams({ path, start, duration })}`, { signal: request.signal })
    const data = await res.json()
    if (!res.ok || !Array.isArray(data.peaks)) throw new Error(data.error || '未能读取波形')
    if (controller !== request || request.signal.aborted) return
    peaks.value = data.peaks.filter(n => Number.isFinite(n) && n >= 0 && n <= 1)
    status.value = ''
  } catch (error) {
    if (controller !== request || request.signal.aborted) return
    status.value = error.message
    failed.value = true
  }
}, { immediate: true })
watch(() => props.cue?.uid, cancelBoundary)
onBeforeUnmount(() => controller?.abort())

function relative(time) {
  const frame = windowRange.value
  return frame && Number.isFinite(time) ? Math.max(0, Math.min(100, 100 * (time - frame.start) / frame.duration)) : 0
}
function pct(time) { return `${relative(time)}%` }
function inside(time) {
  const frame = windowRange.value
  return frame && Number.isFinite(time) && time >= frame.start - .001 && time <= frame.start + frame.duration + .001
}
function timeAt(event) {
  const rect = track.value?.getBoundingClientRect()
  const frame = windowRange.value
  if (!frame || !rect?.width) return null
  return frame.start + Math.max(0, Math.min(1, (event.clientX - rect.left) / rect.width)) * frame.duration
}
function trackPointerDown(event) {
  if (event.button !== 0 || props.disabled) return
  const time = timeAt(event)
  if (time !== null) emit('seek', time)
}
function startBoundary(edge, event) {
  if (event.button !== 0 || props.disabled || !bounds.value) return
  drag.value = { edge, time: bounds.value[edge], pointerId: event.pointerId }
  track.value?.setPointerCapture?.(event.pointerId)
}
function moveBoundary(event) {
  if (!drag.value || event.pointerId !== drag.value.pointerId) return
  const time = clampBoundary(timeAt(event), drag.value.edge, bounds.value, props.duration)
  if (time !== null) drag.value.time = time
}
function finishBoundary(event) {
  if (!drag.value || event.pointerId !== drag.value.pointerId) return
  const { edge, time } = drag.value
  cancelBoundary()
  if (time !== bounds.value?.[edge]) emit('set-boundary', { edge, time })
}
function cancelBoundary() { drag.value = null }
function nudgeBoundary(edge, event) {
  if (!['ArrowLeft', 'ArrowRight'].includes(event.key) || props.disabled || !bounds.value) return
  event.stopPropagation()
  event.preventDefault()
  const time = clampBoundary(bounds.value[edge] + (event.key === 'ArrowLeft' ? -1 : 1) * (event.shiftKey ? .01 : .1),
    edge, bounds.value, props.duration)
  if (time !== null) emit('set-boundary', { edge, time })
}
</script>
