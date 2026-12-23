import { isAgentWorkCheckpoint, isArchivedTask } from './taskLifecycle.js'

export function canOpenBackgroundGlossaryReview(activeView) {
  return activeView === 'agent'
}

export function glossaryReviewKey(session) {
  if (isArchivedTask(session)) return ''
  const glossaryPath = session?.question?.glossary_path || session?.result?.glossary_path || ''
  if (session?.status !== 'waiting' || session?.phase !== 'review_glossary' || !session?.id || !glossaryPath) return ''
  return `${session.id}:${glossaryPath}`
}

export function glossaryReviewPresentation(item) {
  if (isArchivedTask(item)) return { state: 'archived', label: '已归档', message: '暂不处理，不再提示审核；视频、字幕和记录均已保留，可恢复后继续。' }
  if (item?.glossary_review_status) return item.glossary_review_status
  const result = item?.result || {}
  const phase = item?.phase || item?.current_stage || ''
  const path = item?.question?.glossary_path || result.glossary_path || item?.stages?.glossary?.glossary_path || ''
  const total = result.glossary_review_summary?.total
  const value = (state, label, message) => ({ state, label, message, path, total })
  if (['generate_glossary', 'prepare_glossary_candidates', 'glossary_candidates_running', 'glossary_rerun'].includes(phase)) {
    return value('generating', '正在生成', '正在准备术语和参考译文，完成后会打开审核。')
  }
  if (path && total === 0) return value('empty', '没有待审术语', '本次提取到0条术语，不是加载失败；可核对原文后确认继续。')
  if (path) return value('ready', '待审核', '术语表已生成，保存审核结果后继续。')
  if (isAgentWorkCheckpoint(item)) return value('not_generated', '尚未生成', '原文处理进度已保存，继续处理后再生成术语表。')
  if (item?.status === 'failed' || phase.endsWith('_failed')) return value('failed', '审核前失败', '原文处理尚未完成，未生成审核表；请修复或重试任务。')
  return value('not_generated', '尚未生成', '先完成原文提取与检查，再生成术语表；目前不是等待你审核。')
}

export function findGlossaryReviewSession(sessions, preferredSessionId = '', { allowFallback = true } = {}) {
  const reviewSessions = (sessions || []).filter((session) => glossaryReviewKey(session))
  if (!reviewSessions.length) return null
  return reviewSessions.find((session) => session.id === preferredSessionId) || (allowFallback ? reviewSessions[0] : null)
}

export function isGlossaryReviewPathForSession(session, glossaryPath) {
  const expectedPath = session?.question?.glossary_path || session?.result?.glossary_path || ''
  return Boolean(glossaryReviewKey(session) && expectedPath && expectedPath === String(glossaryPath || '').trim())
}

export function canReuseOpenedGlossaryReview(session, openedKey, loadedPath, requestedPath) {
  const expectedPath = session?.question?.glossary_path || session?.result?.glossary_path || ''
  return Boolean(
    expectedPath
      && glossaryReviewKey(session) === openedKey
      && String(loadedPath || '').trim() === expectedPath
      && String(requestedPath || '').trim() === expectedPath,
  )
}

export function isCurrentGlossaryReviewTask(task) {
  return task?.current_stage === 'glossary_review'
}

export function taskHasCurrentTranslation(task) {
  if (isCurrentGlossaryReviewTask(task)) return false
  const stages = task?.stages || {}
  if (stages.translate?.status === 'done') return true
  return (task?.stage_items || []).some((stage) => stage.id === 'translate' && stage.status === 'done')
}

export function effectiveTaskStageStatus(stage, task) {
  if (isCurrentGlossaryReviewTask(task) && stage?.id === 'translate' && stage?.status === 'done') {
    return 'pending'
  }
  return stage?.status
}

export function taskGlossaryOpenPayload(task, stage) {
  return {
    path: stage?.glossary_path || '',
    ...(task?.current_stage === 'glossary_review' && task?.id ? { taskId: task.id } : {}),
  }
}
