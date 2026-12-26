const freezeEntries = (entries) => Object.freeze(
  Object.fromEntries(
    Object.entries(entries).map(([key, value]) => [key, Object.freeze({ ...value })]),
  ),
)

export const AGENT_FLOW_STAGES = Object.freeze([
  Object.freeze({ id: 'analyze', label: '分析素材' }),
  Object.freeze({ id: 'decide', label: '确定路线' }),
  Object.freeze({ id: 'source', label: '取得原文' }),
  Object.freeze({ id: 'glossary', label: 'Glossary 审核' }),
  Object.freeze({ id: 'translate', label: '翻译字幕' }),
  Object.freeze({ id: 'deliver', label: '交付结果' }),
])

/**
 * Presentation-only grouping for Agent phases.
 *
 * Backend phases are deliberately more detailed and branch-specific. The UI
 * should not arrange those phases into one long linear pipeline, because doing
 * so marks unvisited branches as complete. Every real phase instead belongs to
 * one of six stable user-facing stages.
 */
export const AGENT_PHASE_PRESENTATIONS = freezeEntries({
  created: { stageId: 'analyze', label: '等待启动' },
  probe: { stageId: 'analyze', label: '检测视频和字幕' },
  download_video_for_project: { stageId: 'source', label: '下载工程视频' },
  download_video_for_audio_probe: { stageId: 'analyze', label: '下载视频用于音源检测' },
  probe_audio_language: { stageId: 'analyze', label: '检测音源语言' },

  confirm_subtitle: { stageId: 'decide', label: '等待确认字幕源' },
  diagnose_ocr_asr: { stageId: 'decide', label: '等待选择 OCR / ASR 路线' },
  download_video_for_preview: { stageId: 'decide', label: '下载视频用于 OCR 预览' },
  confirm_hybrid_ocr_settings: { stageId: 'decide', label: '等待确认 OCR 范围' },
  confirm_ocr_reuse: { stageId: 'decide', label: '等待确认是否复用 OCR' },

  download_subtitle: { stageId: 'source', label: '下载原文字幕' },
  download_video_for_subtitle: { stageId: 'source', label: '下载字幕路线视频' },
  download_video_for_manual: { stageId: 'source', label: '下载手动处理视频' },
  download_video_for_ocr: { stageId: 'source', label: '下载视频用于 OCR' },
  download_reference_subtitle: { stageId: 'source', label: '下载参考字幕' },
  dual_subtitle_reference: { stageId: 'source', label: '合并原声主字幕与英文参考' },
  download_anchor_subtitle: { stageId: 'source', label: '下载定轴字幕' },
  download_video_for_hybrid: { stageId: 'source', label: '下载视频用于定轴 OCR' },
  hybrid_anchor_ocr: { stageId: 'source', label: '英文定轴 + 原声 OCR' },
  ocr_full: { stageId: 'source', label: 'OCR 提取原文字幕' },
  inplace_recognition: { stageId: 'source', label: '原位识别与角色核对' },
  inplace_recognition_recovery: { stageId: 'source', label: '原位识别 · 等待恢复' },
  inplace_review: { stageId: 'translate', label: '原位翻译 · 待确认对白' },
  inplace_recovery: { stageId: 'translate', label: '原位翻译 · 等待恢复' },
  autonomous_inplace: { stageId: 'translate', label: '原位翻译与排版' },
  download_video_for_asr: { stageId: 'source', label: '下载视频用于 ASR' },
  audio_asr: { stageId: 'source', label: 'ASR 提取完整台词' },
  ocr_reference: { stageId: 'source', label: '提取 OCR 参考字幕' },
  asr_ocr_refine: { stageId: 'source', label: '使用 OCR 校准 ASR 原文' },

  generate_glossary: { stageId: 'glossary', label: '生成 Glossary' },
  prepare_glossary_candidates: { stageId: 'glossary', label: '准备审核用原句参考译文' },
  review_glossary: { stageId: 'glossary', label: '等待 Glossary 审核' },
  download_video_for_translation: { stageId: 'translate', label: '下载视频用于字幕交付' },
  translate: { stageId: 'translate', label: '翻译字幕' },
  done: { stageId: 'deliver', label: '已完成' },

  // A cancelled session no longer carries the phase at which it stopped, so
  // it must not imply that any particular stage was reached.
  cancelled: { stageId: null, label: '已中断' },
})

const ROUTE_LABELS = Object.freeze({
  download_target_subtitle: '直接下载中文字幕',
  translate_source_subtitle: '原声字幕翻译',
  translate_auto_subtitle: '自动字幕纠错翻译',
  translate_fallback_subtitle: '中转字幕翻译',
  dual_subtitle_reference: '原声主字幕 + 英文参考',
  hybrid_anchor_ocr: '英文定轴 + 原声 OCR',
  probe_audio_language: '先检测音源语言',
  ocr: 'OCR 复刻画面字幕',
  asr: 'ASR 完整听译',
  asr_ocr_reference: 'ASR 主导 + OCR 参考',
  diagnose_ocr_asr: '等待路线诊断',
})

const OCR_WORKBENCH_QUESTION_KINDS = new Set([
  'diagnose_ocr_asr',
  'confirm_hybrid_ocr_settings',
  'confirm_ocr_settings',
])

const RUNNING_OPERATION_PRESENTATIONS = freezeEntries({
  created: { title: 'Agent 正在启动', message: '正在准备任务环境。' },
  autonomous_probe: { title: '正在检测链接', message: '读取视频时长和可用字幕。' },
  autonomous_sample_frames: { title: '正在抽帧', message: '从不同时间点取样，检查内嵌字幕。' },
  autonomous_analyze_frames: { title: '正在分析画面', message: '核对画面中的对白、配字和固定标识。' },
  autonomous_review_screen_roles: { title: '正在区分画面文字', message: '核对对白、配字与背景文字。' },
  autonomous_ocr_trial: { title: '正在试读画面文字', message: '检查文字识别和遮罩效果。' },
  autonomous_check_dialogue: { title: '正在核对对白', message: '对照抽样画面与原声，判断是否需要补充对白。' },
  autonomous_ocr4: { title: 'OCR 4.0 · 提取内嵌字幕', message: '正在识别画面文字。' },
  autonomous_inspect: { title: '正在检查原文', message: '核对字幕正文和时间轴。' },
  autonomous_glossary: { title: '正在准备术语审核', message: '提取人名和专名，准备审核候选。' },
  autonomous_translate: { title: '正在翻译', message: '按已确认的术语表翻译字幕。' },
  autonomous_verify: { title: '正在验收译文', message: '核对译文和原文的对应关系。' },
  autonomous_review_translation: { title: '正在局部复核', message: '结合前后文核查有分歧的译文。' },
  autonomous_scene_layout: { title: '正在编排场景与分栏排版', message: '结合画面位置与说话人校准同屏花字和分栏，不改动已验收译文。' },
  autonomous_finish: { title: '正在生成交付文件', message: '整理字幕并保存到素材库。' },
  autonomous_download: { title: '正在保存工程视频', message: '视频保存后继续处理；已有字幕会保留，不会因此重新翻译。', download: true },
  autonomous_asr: { title: '本地识别对白', message: '正在从原声提取对白和时间轴。' },
  autonomous_hybrid23: { title: 'Hybrid 2.3 · 提取对白和画面字幕', message: '画面和口语不完全对应，正分别追踪两条时间轴，再合并去重和核查噪声。' },
  autonomous_screen_supplement: { title: '单独核查画面配字', message: '对白已保留；只补原帧能确认的配字。' },
  probe: { title: '正在检测素材', message: '正在读取视频信息和可用字幕。' },
  download_video_for_project: { title: '正在下载工程视频', message: '路线已确定，视频保存后会继续当前处理。', download: true },
  download_video_for_audio_probe: { title: '正在下载视频', message: '下载完成后将继续检测音源语言。', download: true },
  probe_audio_language: { title: '正在检测音源语言', message: '正在分析音频样本。' },
  download_video_for_preview: { title: '正在下载 OCR 预览视频', message: '下载完成后会自动抽帧并打开字幕区域。', download: true },
  download_subtitle: { title: '正在下载原文字幕', message: '正在取得字幕文件。' },
  download_video_for_subtitle: { title: '正在下载工程视频', message: '字幕路线已确定，视频保存后会继续取得原文字幕。', download: true },
  download_video_for_manual: { title: '正在下载工程视频', message: '视频保存后会进入手动处理页面。', download: true },
  download_video_for_ocr: { title: '正在下载 OCR 视频', message: 'OCR 路线已确定，视频保存后会开始提取字幕。', download: true },
  download_reference_subtitle: { title: '正在下载参考字幕', message: '正在取得参考字幕文件。' },
  download_anchor_subtitle: { title: '正在下载定轴字幕', message: '正在准备 OCR 所需的时间轴。' },
  download_video_for_hybrid: { title: '正在下载视频', message: '下载完成后将运行定轴 OCR。', download: true },
  download_video_for_asr: { title: '正在下载视频', message: '下载完成后将继续 ASR 听译。', download: true },
  dual_subtitle_reference: { title: '正在整理双字幕', message: '正在以原声字幕为主、英文字幕为参考整理原文。' },
  hybrid_anchor_ocr: { title: '正在运行定轴 OCR', message: '正在按字幕时间轴识别画面原文。' },
  ocr_full: { title: '正在提取画面字幕', message: 'OCR 正在逐帧识别，耗时取决于视频长度。' },
  audio_asr: { title: '正在听译音频', message: 'ASR 正在提取完整台词。' },
  ocr_reference: { title: '正在提取 OCR 参考', message: '正在识别画面字幕以校准 ASR 原文。' },
  asr_ocr_refine: { title: '正在校准原文', message: '正在用 OCR 结果纠正 ASR 人名、术语和短语。' },
  generate_glossary: { title: '正在生成 Glossary', message: '正在整理人名、作品名和固定译法。' },
  download_video_for_translation: { title: '正在补全工程视频', message: '视频保存后会继续翻译并把字幕放回素材目录。', download: true },
  translate: { title: '正在翻译字幕', message: '正在保留时间轴生成中文字幕。' },
})

function normalizeKey(value) {
  return String(value || '').trim()
}

export function getAgentPhasePresentation(phase) {
  const key = normalizeKey(phase)
  const known = AGENT_PHASE_PRESENTATIONS[key]
  if (known) return { phase: key, ...known, known: true }
  return {
    phase: key,
    stageId: null,
    label: key || '未开始',
    known: false,
  }
}

export function sessionPhaseLabel(phase) {
  return getAgentPhasePresentation(phase).label
}

export function routeLabel(route) {
  const key = normalizeKey(route)
  return ROUTE_LABELS[key] || key || '等待检测'
}

/**
 * Returns question actions tailored to the current Agent state without
 * mutating the backend snapshot retained by Vue.
 */
export function presentAgentQuestionOptions(session) {
  const question = session?.question && typeof session.question === 'object' ? session.question : {}
  const options = Array.isArray(question.options) ? question.options : []
  const isGlossaryQuestion = normalizeKey(session?.phase) === 'review_glossary'
    || normalizeKey(question.kind) === 'review_glossary'
  const hasInputVideo = Boolean(normalizeKey(session?.result?.input_video))

  return options.flatMap((rawOption) => {
    const option = rawOption && typeof rawOption === 'object' ? { ...rawOption } : {}
    const action = normalizeKey(option.action)
    if (isGlossaryQuestion && action === 'continue_after_glossary') return []
    if (action === 'download_video_for_preview') {
      if (hasInputVideo) return []
      return [{ ...option, label: '下载视频并打开裁框预览' }]
    }
    if (hasInputVideo && action === 'run_ocr') {
      return [{ ...option, label: '按当前字幕区域开始 OCR' }]
    }
    return [option]
  })
}

export function shouldShowAgentOcrWorkbench(session, inputVideo) {
  const kind = normalizeKey(session?.question?.kind)
  const video = normalizeKey(inputVideo) || normalizeKey(session?.result?.input_video)
  return Boolean(
    video
    && normalizeKey(session?.status).toLowerCase() === 'waiting'
    && OCR_WORKBENCH_QUESTION_KINDS.has(kind),
  )
}

function safeDownloadLogProgress(logs) {
  const lines = Array.isArray(logs) ? logs : []
  for (let index = lines.length - 1; index >= 0; index -= 1) {
    const line = String(lines[index] || '')
    if (/already\s+(?:been\s+)?downloaded/i.test(line)) return { alreadyDownloaded: true }
    const match = line.match(/\[download\][^\r\n]*?\b(\d{1,3}(?:\.\d+)?)%/i)
    if (!match) continue
    const value = Number(match[1])
    if (!Number.isFinite(value) || value < 0 || value > 100) continue
    return { percent: Number(value.toFixed(1)) }
  }
  return {}
}

function downloadOperationMessage(session, fallback) {
  const result = session?.result && typeof session.result === 'object' ? session.result : {}
  const jobStatus = normalizeKey(result.current_job_status).toLowerCase()
  if (jobStatus === 'cancel_requested') return '正在停止视频下载。'
  if (jobStatus === 'done') return '视频下载完成，正在整理本地文件。'

  const progress = safeDownloadLogProgress(result.current_job_logs)
  if (progress.alreadyDownloaded) return '检测到视频已在本地，正在直接使用。'
  if (progress.percent !== undefined) return `视频下载进度 ${progress.percent}%。${fallback}`
  return `正在下载视频。${fallback}`
}

const speechSteps = ['原声识别与对齐', '上下文复核', '重叠语音分离', '说话人分析', '分窗复听',
  '整片语义纠错', '称呼与多人对白', '抢话复核', '双人语音融合与验收']
const extractionSteps = ['画面文字追踪', '说话人及抢话检测', 'Whisper 词级识别', 'Qwen 词级识别', '局部分轨']

// Only display known worker markers. In particular, ASR's "9/turn_asr" is
// an internal script name, not the ninth stage of the enclosing Hybrid job.
function extractionProgress(phase, result) {
  const hybrid = phase === 'autonomous_hybrid23'
  const ocr = phase === 'autonomous_ocr4'
  if (!hybrid && !ocr && phase !== 'autonomous_asr') return null
  const engine = hybrid ? 'Hybrid 2.3' : ocr ? 'OCR 4.0' : 'ASR 3.10'
  if (result.current_job_name && !result.current_job_name.includes(engine)) return null
  const logs = Array.isArray(result.current_job_logs) ? result.current_job_logs : []
  const title = RUNNING_OPERATION_PRESENTATIONS[phase].title
  for (let i = logs.length - 1; i >= 0; i--) {
    const line = String(logs[i])
    // The API only sends a rolling tail, so stage headings may already be gone.
    const batch = hybrid && /^llm_done (?:retry-scene|scene|reconcile)-(\d{1,6})\s/.exec(line)
    if (batch) return {
      title: 'Hybrid 2.3 · 阶段 9/9 · 画面与对白融合',
      message: `正在结合上下文核对分歧并去重，已处理到第 ${Math.floor(Number(batch[1]) / 10) + 1} 批。`,
    }
    const speech = !ocr && /^ASR 3\.10 · ([1-9])\/9 /.exec(line)
    if (speech) return {
      title: hybrid ? 'Hybrid 2.3 · 阶段 8/9 · 独立识别对白' : '韩语语音识别 · ASR 3.10',
      message: `${hybrid ? 'ASR 3.10 · ' : ''}阶段 ${speech[1]}/9 · ${speechSteps[Number(speech[1]) - 1]}`,
    }
    const marker = /^(Hybrid 2\.3|OCR 4\.0) · ([1-9])\/([789]) /.exec(line)
    if (!marker || marker[1] !== engine) continue
    const step = Number(marker[2]), total = Number(marker[3])
    const stages = hybrid
      ? [...extractionSteps, total === 9 ? '独立提取画面对白与配字' : '整理画面与对白', '校准时间轴、去噪与配字复核',
        ...(total === 9 ? ['ASR 3.10 独立识别整片对白', '按场景核对画面和语音，整句纠错与去重'] : [])]
      : [...extractionSteps, '对白与配字分层', ...(total === 8 ? ['检查漏句'] : []), '合并与验收']
    if (total === stages.length && step <= total) return { title, message: `阶段 ${step}/${total} · ${stages[step - 1]}` }
  }
  return null
}

function batchProgress(phase, result) {
  const stage = ['generate_glossary', 'autonomous_glossary'].includes(phase) ? 'glossary'
    : ['translate', 'autonomous_translate'].includes(phase) ? 'translate' : ''
  if (!stage || !Array.isArray(result.current_job_logs)) return null
  const title = RUNNING_OPERATION_PRESENTATIONS[phase].title
  if (result.current_job_status === 'done') {
    return { title, message: stage === 'glossary' ? '正在整理术语和审核候选。' : '正在整理译文。' }
  }
  // Parallel requests can finish out of order. A batch starting isn't progress.
  if (stage === 'translate') {
    for (let i = result.current_job_logs.length - 1; i >= 0; i--) {
      const counts = /^(translate|translation_audit)_progress: (\d+)\/(\d+) reused=(\d+) elapsed=[\d.]+s$/.exec(result.current_job_logs[i])
      if (!counts) continue
      const [done, total, reused] = counts.slice(2).map(Number)
      if (reused <= done && done <= total && total > 0) {
        if (counts[1] === 'translation_audit') {
          return { title, message: `核对术语和分行 · 已完成 ${done}/${total} 批` }
        }
        const detail = reused ? ` · 断点复用 ${reused} 批` : ''
        return { title, message: `已完成 ${done}/${total} 批${detail}${done === total ? ' · 正在整理译文' : ''}` }
      }
    }
  }
  for (let i = result.current_job_logs.length - 1; i >= 0; i--) {
    const line = String(result.current_job_logs[i])
    const match = /^(glossary|translate)_batch: (\d+)\/(\d+) cues (\d+)-(\d+)$/.exec(line)
    if (match && match[1] === stage && Number(match[2]) > 0 && Number(match[2]) <= Number(match[3])) {
      return { title, message: `第 ${match[2]}/${match[3]} 批 · 字幕 ${match[4]}–${match[5]}` }
    }
  }
  return null
}

/**
 * Builds a safe, user-facing description of a currently running Agent step.
 * Raw job logs, shell commands and file paths are intentionally never copied.
 */
export function agentOperationPresentation(session) {
  if (normalizeKey(session?.status).toLowerCase() !== 'running') return null
  const queue = session?.result?.resource_queue
  if (queue?.state === 'waiting') return {
    title: queue.resource === 'local_asr' ? '正在排队等待本地语音识别' : '正在排队等待 GPU',
    message: queue.resource === 'local_asr' ? '本地语音模型正在处理其他任务，轮到后自动继续；不会计为失败。'
      : 'OCR 资源正被其他任务使用，轮到后自动继续；不会计为失败，也不会改走其他识别路线。',
    detail: Number.isInteger(queue.position) && queue.position > 0 ? `当前队列位置：${queue.position}` : '',
  }
  const phase = normalizeKey(session?.phase)
  if (phase === 'autonomous_inplace' || phase === 'inplace_recognition') {
    const logs = session.result?.current_job_logs || []
    const progress = [...logs].reverse().find(line => /^(OCR |ASR 3\.10 · |visual |scan |translate |proof |located |原声语义复核|原位翻译 · |Rechecking speech windows)/.test(line))
    return {
      title: session.result?.inplace_step || '正在准备独立识别',
      message: progress || (phase === 'inplace_recognition' ? '正在核对画面字和原声，术语确认后才开始翻译。' : '画面按原位置翻译，未上屏的口语补在下方。'),
    }
  }
  const progress = extractionProgress(phase, session.result || {}) || batchProgress(phase, session.result || {})
  if (progress) return progress
  if (phase === 'autonomous_asr' && session.result?.current_job_name?.includes('ASR 3.10')) {
    return {
      title: '韩语语音识别 · ASR 3.10',
      message: '正在用 Whisper 和 Qwen 处理原声，整片复核需要一些时间。',
    }
  }
  const presentation = RUNNING_OPERATION_PRESENTATIONS[phase]
  if (!presentation) {
    return {
      title: 'Agent 正在处理',
      message: '正在执行当前任务，请稍候。',
    }
  }
  return {
    title: presentation.title,
    message: presentation.download
      ? downloadOperationMessage(session, presentation.message)
      : presentation.message,
  }
}

export function buildAgentFlowSteps(phase, sessionStatus = '') {
  const presentation = getAgentPhasePresentation(phase)
  const activeIndex = AGENT_FLOW_STAGES.findIndex((stage) => stage.id === presentation.stageId)
  const status = normalizeKey(sessionStatus).toLowerCase()
  const isComplete = presentation.phase === 'done' || status === 'done'

  return AGENT_FLOW_STAGES.map((stage, index) => {
    let state = 'upcoming'
    if (isComplete) state = 'done'
    else if (activeIndex >= 0 && index < activeIndex) state = 'done'
    else if (activeIndex >= 0 && index === activeIndex) {
      state = status === 'failed' || status === 'cancelled' ? 'failed' : 'active'
    }
    return {
      ...stage,
      index: index + 1,
      state,
    }
  })
}
