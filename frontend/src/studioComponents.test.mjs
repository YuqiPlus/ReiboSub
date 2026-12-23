import test, { after, before } from 'node:test'
import assert from 'node:assert/strict'
import { fileURLToPath } from 'node:url'
import { createServer } from 'vite'
import vue from '@vitejs/plugin-vue'
import { createSSRApp, h } from 'vue'
import { renderToString } from '@vue/server-renderer'

let server
before(async () => {
  server = await createServer({ configFile: false, root: fileURLToPath(new URL('..', import.meta.url)), plugins: [vue()], server: { middlewareMode: true, watch: null }, appType: 'custom' })
})
after(async () => { await server?.close() })

test('hybrid extraction shows the route and can resume at a saved checkpoint', async () => {
  const session = { id: 'hybrid', status: 'running', phase: 'autonomous_hybrid23',
    payload: { agent_mode: 'autonomous' }, result: { screen_source_assessment: { enabled: true, status: 'present' },
      dialogue_check: { route: 'hybrid23' } } }
  const running = await render('AgentSessionPanel', { session })
  assert.match(running, /画面与对白不完全对应，使用 Hybrid 2\.3 分轨提取/)
  const paused = await render('AgentSessionPanel', { session: { ...session, status: 'waiting', phase: 'autonomous_checkpoint' } })
  assert.match(paused, />继续处理<\/button>/)
  assert.doesNotMatch(paused, /提交线索并继续/)
})

test('Hybrid displays actual nested stage, keeps old decisions inside history and separates offline notices', async () => {
  const session = { id: 'hybrid', status: 'running', phase: 'autonomous_hybrid23',
    payload: { agent_mode: 'autonomous' }, result: {
      autonomous_controller_version: 2, autonomous_decision: { tool: 'analyze_frames', summary: '尚未分析画面' },
      current_job_logs: ['Hybrid 2.3 · 8/9 ASR', 'ASR 3.10 · 8/9 test', 'ASR 3.10 · 9/turn_asr wh'],
    } }
  const html = await render('AgentSessionPanel', { session, connectionNotice: '正在自动重连' })
  assert.match(html, /阶段 8\/9 · 独立识别对白/)
  assert.match(html, /ASR 3\.10 · 阶段 8\/9 · 抢话复核/)
  assert.match(html, /正在自动重连/)
  assert.doesNotMatch(html, /agent-current-summary|role="alert"/)
  assert.ok(html.indexOf('尚未分析画面') > html.indexOf('处理过程'))
})

async function render(name, props) {
  const { default: component } = await server.ssrLoadModule(`/src/components/${name}.vue`)
  return renderToString(createSSRApp({ render: () => h(component, props) }))
}

test('segmented replay is available only for registered original tasks', async () => {
  const task = { id: 'registered', title: '可复用的证据', workflow_status: 'completed', current_stage: 'done' }
  const withReplay = await render('TaskHistoryPanel', { tasks: [{ ...task, segment_rerun_available: true }] })
  assert.match(withReplay, /分段重跑（实验）/)
  const normal = await render('TaskHistoryPanel', { tasks: [task] })
  assert.doesNotMatch(normal, /分段重跑（实验）/)
})

test('completed task details expose the same opt-in segmented replay action', async () => {
  const session = { id: 'registered', status: 'done', phase: 'done', result: { task_id: 'original' } }
  const eligible = await render('AgentSessionPanel', { session, segmentReplayAvailable: true })
  assert.match(eligible, /segment-replay-action[^>]*>.*?分段重跑（实验）/)
  const unregistered = await render('AgentSessionPanel', { session })
  assert.doesNotMatch(unregistered, /分段重跑（实验）/)
  const running = await render('AgentSessionPanel', { session: { ...session, status: 'running' }, segmentReplayAvailable: true })
  assert.doesNotMatch(running, /分段重跑（实验）/)
})

test('both older slice failures and new checkpoints offer a clear resume action, not another review', async () => {
  for (const [status, phase, result] of [
    ['waiting', 'autonomous_checkpoint', {}],
    ['failed', 'autonomous_review_screen_cues', { autonomous_internal_error: { code: 'tool_budget_exhausted' } }],
  ]) {
    const html = await render('AgentSessionPanel', { session: { id: 'paused', status, phase, result, retryable: status === 'failed' } })
    assert.match(html, /已暂停 · 可继续/)
    assert.match(html, />继续处理<\/button>/)
    assert.doesNotMatch(html, /重试当前阶段|审核前失败|待你处理/)
  }
  const history = await render('TaskHistoryPanel', { tasks: [{ id: 'paused', workflow_status: 'active', current_stage: 'autonomous_checkpoint' }] })
  assert.match(history, /已暂停 · 可继续/)
  assert.match(history, /继续任务/)
})

test('a newer segmented experiment does not become the preferred library subtitle', async () => {
  const { preferredProjectSubtitle } = await server.ssrLoadModule('/src/studioTools.js')
  const original = { path: '/old.srt', role: 'translated', delivered_at: 1 }
  const experiment = { path: '/new.srt', role: 'translated', delivered_at: 2, experimental: true }
  assert.equal(preferredProjectSubtitle({ subtitles: [experiment, original] }).path, original.path)
})

test('concluded reply review shows reasons and saved clues, never another reply form or a passing delivery', async () => {
  const html = await render('AgentSessionPanel', { session: { id: 'reviewed', status: 'waiting', phase: 'autonomous_review_result',
    payload: { agent_mode: 'autonomous' }, result: { translated_srt: '/draft.srt' }, question: { kind: 'autonomous_review_result',
      title: '第83条复核已结束', message: '原文证据不足，未验收通过', review: { independent_reason_zh: '不能据中文线索编造原文',
        after: '旧译文', guidance: [{ clue: '已提交的线索' }] }, options: [] } } })
  for (const text of ['复核结论', '处理字幕未确认项', '已提交的线索', '不能据中文线索编造原文', '不再重复索要线索']) assert(html.includes(text), text)
  assert.doesNotMatch(html, /提交线索并继续|给自主Agent的线索|待你处理|中文字幕已生成/)
})

test('ended tasks with issues are terminal in the cockpit and history without claiming review passed', async () => {
  const result={completion_status:'completed_with_issues',review_passed:false,unresolved_cue_ids:[83],translated_srt:'/zh.draft.srt',
    quality_warning:'任务已结束，第83条未确认，草稿未通过验收。',human_reply_review:{cue_id:83,independent_reason_zh:'原文证据不足',guidance:[{clue:'已保存线索'}]}}
  const html=await render('AgentSessionPanel',{session:{id:'ended',status:'done',phase:'done',payload:{agent_mode:'autonomous'},result,question:{}}})
  for(const text of ['已结束 · 有未确认项','任务已结束 · 1 条未确认','未通过验收','下载字幕草稿']) assert(html.includes(text),text)
  assert.doesNotMatch(html,/提交线索并继续|待你处理|等待确认|中文字幕已生成/)
  const history=await render('TaskHistoryPanel',{tasks:[{id:'ended',title:'有未决项的任务',workflow_status:'completed',current_stage:'done',
    completion_status:'completed_with_issues',review_passed:false,quality_warning:result.quality_warning}]})
  assert.match(history,/已结束 · 有未确认项/)
  assert.doesNotMatch(history,/继续任务|全部完成/)
})

test('issue controls make not translating explicit and manual translation optional', async () => {
  const html = await render('AgentIssueReview', { session: { id: 'issues', status: 'waiting', result: {} } })
  assert.match(html, /BGM、听不清或不需要的条目/)
  assert.match(html, /不必填写译文/)
})

test('Agent questions expose explicit segment playback and independent original-video and audio fallbacks', async () => {
  const question = { kind: 'autonomous_question', question_type: 'translation', video_path: '/video #10.mp4',
    video_start: 183.833, video_end: 188.127, audio_path: '/clip.wav', options: [] }
  const html = await render('AgentSessionPanel', { session: { id: 'question', status: 'waiting', phase: 'autonomous_question',
    payload: { agent_mode: 'autonomous' }, result: {}, question } })
  for (const text of ['播放疑点片段', '单独打开原片', '单独打开原音', '只听这一段原音', '3:03', '3:08']) assert(html.includes(text), text)
  assert.match(html, /aria-label="疑句原画面"/)
  assert.match(html, /%23.*#t=183.833,188.127/)
  assert.doesNotMatch(html, /不是重新识别原文|undefined/)
})

test('subtitle toolbox directly uploads files and retains all three independent operations', async () => {
  const html = await render('SubtitleToolbox', {})
  for (const text of ['上传字幕', '字幕翻译', '格式转换', '简繁转换', 'Big5', '不需要视频', '不强制生成或审核术语表']) assert(html.includes(text), text)
  assert.match(html, /accept=".srt,.vtt,.ass,.ssa,.bcc,.json,.lrc,.txt"/)
  assert.match(html, /翻译字幕<\/button>/)
  assert.match(html, /disabled[^>]*>翻译字幕/)
})

test('toolbox offers standalone translation, dialogue and local subtitle text tools', async () => {
  const html = await render('ToolboxPanel', { assets: { videos: [{ path: '/safe/video.mp4', name: '示例视频' }], audios: [{ path: '/safe/audio.wav', name: '示例音频' }] } })
  for (const label of ['工具箱', '文本翻译', '提取对话', '字幕转纯文本', '示例视频', '示例音频', '上传音视频', 'ASR 2.2', 'CPU · 较慢', '字幕翻译与转换']) assert(html.includes(label), label)
  assert.match(html, /role="tablist"/)
  assert.match(html, /role="tabpanel"/)
  assert.match(html, /只在浏览器里处理/)
  assert.match(html, /不翻译，不进入术语审核/)
  assert.match(html, /对话提取中文输出/)
  assert.match(html, /繁體中文/)
  assert.doesNotMatch(html, /不会改动术语表/)
})

test('stable ASR Lab exposes script choices but Korean-only experiments do not', async () => {
  const stable = await render('AsrLabPanel', { asrVersion: '2.0', sourceLanguage: 'chinese', chineseScript: 'traditional' })
  assert.match(stable, /ASR 中文输出/)
  assert.match(stable, /aria-label="ASR 中文输出" value="traditional"/)
  assert.match(stable, /保留识别原样/)
  const experiment = await render('AsrLabPanel', { asrVersion: 'agent-experimental' })
  assert.doesNotMatch(experiment, /ASR 中文输出/)
})

test('linked task subtitles expose their language and version without a misleading Chinese label', async () => {
  const html = await render('AssetList', { items: [{ path: '/tasks/en.review.srt', name: 'en.review.srt', role: 'translated', language: 'en', linked: true, version_label: '第 2 轮', is_archived: true }] })
  assert.match(html, /英文译文/)
  assert.match(html, /任务结果 · 第 2 轮 · 历史版本/)
  assert.doesNotMatch(html, /中文译文/)
})

test('glossary scratchpad offers independently selectable languages and never auto-applies a translation', async () => {
  const html = await render('ReferenceTranslator', { targetLanguage: 'en' })
  assert.match(html, /随手翻译/)
  assert.match(html, /翻译器原文语言/)
  assert.match(html, /翻译器译文语言/)
  assert.match(html, /<option value="en"[^>]* selected>英语/)
  assert.match(html, /自动识别/)
  assert.match(html, /交换翻译语言与文本/)
  assert.match(html, /不会改动术语表/)
  assert.match(html, /readonly[^>]*aria-label="翻译器译文"/)
  const glossary = await render('GlossaryReviewPanel', { reviewReady: true, glossaryItems: [{ section: 'terms', index: 0, source: '안녕', context_text: '안녕!', reviewed: false }] })
  assert.match(glossary, /放入翻译器/)
})

test('Agent language selector and English delivery never claim a Chinese artifact', async () => {
  const composer = await render('AgentSessionPanel', { url: 'https://www.bilibili.com/video/BV1GJ411x7h7', sourceLanguage: 'chinese', targetLanguage: 'en' })
  assert.match(composer, /目标字幕语言/)
  assert.match(composer, /<select[^>]*value="en"[^>]*>/)
  const delivery = await render('AgentSessionPanel', { session: { id: 'sample', status: 'done', phase: 'done', payload: { target_language: 'en', agent_mode: 'autonomous' }, result: { translated_srt: '/sample/en.srt' } } })
  assert.match(delivery, /英文字幕已生成/)
  assert.match(delivery, /下载英文字幕/)
  assert.doesNotMatch(delivery, /下载中文字幕/)
})

test('glossary review labels confirmed names in the task target language', async () => {
  const html = await render('GlossaryReviewPanel', { targetLanguage: 'en', reviewReady: true,
    glossaryItems: [{ section: 'characters', index: 0, source: '小王', zh: 'Xiao Wang', reviewed: false }] })
  assert.match(html, /英语译名/)
  assert.doesNotMatch(html, /中文译名/)
})

test('quiet header retains an accessible sidebar toggle without global counters', async () => {
  const html = await render('HeaderBar', { title: '字幕助手', sidebarOpen: true })
  assert.match(html, /字幕助手/)
  assert.match(html, /aria-controls="main-sidebar"/)
  assert.match(html, /aria-expanded="true"/)
  assert.doesNotMatch(html, /topbar-metrics|metric-chip/)
})

test('console header displays the selected task title and short id', async () => {
  const html = await render('HeaderBar', { title: '术语审核', taskTitle: '[Beside BESTie] 第6集', taskId: '8fe30a5e1697' })
  assert.match(html, /<h1[^>]*>\[Beside BESTie\] 第6集<\/h1>/)
  assert.match(html, /任务 8fe30a5e/)
  assert.match(html, /术语审核/)
  assert.match(html, /title="\[Beside BESTie\] 第6集"/)
})

test('new task is a real link composer with optional settings, not a fake chat', async () => {
  const html = await render('AgentSessionPanel', { agentMode: 'autonomous', url: '', status: '请输入链接', statusClass: 'bad' })
  assert.match(html, /把视频交给我/)
  assert.match(html, /<form/)
  assert.match(html, /id="agentUrl"/)
  assert.match(html, /type="submit" disabled/)
  assert.match(html, /我只想下载视频/)
  assert.match(html, /请输入链接/)
  assert.doesNotMatch(html, /暂无运行中|六阶段流程|本次服务运行记录/)
})

test('active task preserves question, draft links and diagnostics without a second composer', async () => {
  const html = await render('AgentSessionPanel', { session: {
    id: 'safe-fixture', status: 'waiting', phase: 'autonomous_verification_review', payload: { agent_mode: 'autonomous', url: 'javascript:alert(1)' },
    question: { kind: 'autonomous_verification_review', title: '尚有疑点', message: '尚未验收', verification_issues: [{ id: 7, source_quote: '원문', reason_zh: '局部核查' }] },
    result: { translated_srt: '/example/zh.srt', source_srt: '/example/source.srt' },
  } })
  assert.match(html, /尚有疑点/)
  assert.match(html, /第 7 条/)
  assert.match(html, /下载中文字幕/)
  assert.match(html, /文件与运行详情/)
  assert.doesNotMatch(html, /id="agentUrl"|href="javascript:/)
})

test('classic workflow controls remain available', async () => {
  const html = await render('AgentSessionPanel', { agentMode: 'workflow', url: 'example', ocrPipelineVersion: 'v3' })
  assert.match(html, /OCR 3.0（稳定）/)
  assert.match(html, /复刻画面/)
  assert.match(html, /高级设置/)
})

test('Agent and history prefer one formatted SRT, keep optional ASS and never promote a draft', async () => {
  const result = { translated_srt: '/plain.srt', playback_srt: '/stable.srt', playback_ass: '/fixed.ass' }
  const session = { id: 'fixed', status: 'done', phase: 'done', payload: { agent_mode: 'autonomous' }, result }
  const html = await render('AgentSessionPanel', { session })
  assert.match(html, /delivery-primary[^>]*stable\.srt/)
  assert.match(html, /delivery-secondary[^>]*fixed\.ass/)
  assert.doesNotMatch(html, /普通 SRT/)
  const standard = await render('AgentSessionPanel', { session: { ...session, result: {
    translated_srt: '/internal.srt', translated_sidecar: '/video.zh.srt', playback_ass: '/fixed.ass',
  } } })
  assert.match(standard, /delivery-primary[^>]*video\.zh\.srt/)
  assert.match(standard, /delivery-secondary[^>]*fixed\.ass/)
  const history = await render('TaskHistoryPanel', { tasks: [{ id: 'fixed', title: '演示', workflow_status: 'completed',
    current_stage: 'done', stage_items: [{ id: 'translate', status: 'done', ...result }] }] })
  assert.match(history, /history-primary-actions.*?下载稳定排版 SRT/s)
  const draft = await render('AgentSessionPanel', { session: { ...session, result: { ...result, completion_status: 'completed_with_issues' } } })
  assert.match(draft, /delivery-primary[^>]*plain\.srt/)
  const legacy = await render('AgentSessionPanel', { session: { ...session, result: { ...result, playback_ass: '' } } })
  assert.match(legacy, /delivery-primary[^>]*stable\.srt/)
})

test('completed agent puts downloads before closed process and review disclosures', async () => {
  const html = await render('AgentSessionPanel', { session: {
    id: 'complete', status: 'done', phase: 'done', payload: { agent_mode: 'autonomous' },
    result: {
      probe: { title: '已经完成的视频' }, source_kind: 'ocr', translated_srt: '/sample/zh.srt', source_srt: '/sample/ko.srt', input_video: '/sample/video.mp4',
      autonomous_controller_version: 2, autonomous_decision: { summary: '冗长的最终决策', reason: '&#x5C40;部复核已完成' },
      autonomous_actions: [{ tool: 'finalize_screen_ocr', status: 'done', reason: '整理保存的原文' }],
      autonomous_verification: { structure: { target_count: 303 } },
      local_translation_review_current: true,
      local_translation_review: { decisions: [{ id: 136, action: 'keep', before: '保留字幕', after: '保留字幕', reason_zh: '核查依据' }] },
    },
  } })
  assert.ok(html.indexOf('下载中文字幕') < html.indexOf('处理过程'))
  assert.match(html, /303 条 · SRT/)
  assert.match(html, /原文字幕<\/a>/)
  assert.match(html, /核查依据/)
  assert.match(html, /整理内嵌字幕/)
  assert.doesNotMatch(html, /agent-current-summary|已执行 1 项操作|<h3>文件与运行详情/)
  assert.doesNotMatch(html, /<details[^>]*class="[^"]*(?:agent-activity-details|agent-review-details)[^"]*"[^>]*\bopen/)
  assert.match(html, /局部复核已完成/)
})

test('running task keeps its immediate decision visible above the closed history', async () => {
  const html = await render('AgentSessionPanel', { session: {
    id: 'running', status: 'running', phase: 'autonomous_decide', payload: { agent_mode: 'autonomous' },
    result: { autonomous_controller_version: 2, autonomous_decision: { summary: '正在检查画面中的字幕' } },
  } })
  assert.match(html, /class="agent-current-summary">正在检查画面中的字幕/)
  assert.match(html, /处理过程/)
  assert.doesNotMatch(html, /中文字幕已生成/)
})

test('composer keeps creation receipts separate from the next link and exposes explicit navigation', async () => {
  const html = await render('AgentSessionPanel', {
    url: 'https://youtu.be/next', starting: false,
    submissions: [
      { id: 1, url: 'https://youtu.be/a', status: 'submitting' },
      { id: 2, url: 'https://youtu.be/b', status: 'accepted', sessionId: 'b' },
      { id: 3, url: 'https://youtu.be/c', status: 'failed', error: '请检查任务列表' },
    ], sessions: [{ id: 'b', result: { title: '后台任务 B' } }],
  })
  for (const text of ['可继续添加其他链接', '已交给后台处理', '后台任务 B', '查看任务', '重新填入链接', '请检查任务列表']) assert(html.includes(text), text)
  assert.match(html, /type="submit" aria-label="开始制作字幕"/)
  assert.doesNotMatch(html, /type="submit" disabled/)
})

test('archived console retains records but hides review questions and retry prompts', async () => {
  const html = await render('AgentSessionPanel', { session: {
    id: 'archived', status: 'archived', phase: 'autonomous_ask_user', retryable: true,
    payload: { agent_mode: 'autonomous' },
    result: { task_id: 'one', task_archived: true, autonomous_actions: [{ tool: 'ask_user', status: 'rejected_or_failed' }] },
    question: { kind: 'review_glossary', title: '旧审核要求', message: '不应显示' },
  } })
  for (const text of ['已归档', '恢复任务', '处理过程', '不再提示审核']) assert(html.includes(text), text)
  assert.doesNotMatch(html, /旧审核要求|待你处理|重试当前阶段|已发现内嵌字幕，优先提取画面文字/)
  const failed = await render('AgentSessionPanel', { session: { id: 'failed', status: 'failed', result: { task_id: 'one' }, payload: {} } })
  assert.match(failed, />归档<\/button>/)
})

test('completed delivery makes server saving explicit and exposes the optional BCC', async () => {
  const html = await render('AgentSessionPanel', { session: { id: 'done', status: 'done', payload: { agent_mode: 'autonomous' },
    result: { translated_srt: '/safe/zh.srt', translated_bcc: '/safe/zh.bcc', input_video: '/safe/video.mp4', subtitle_library_linked: true } } })
  assert.match(html, /字幕已自动保存并关联素材库/)
  assert.match(html, /无需点击下载才会保存/)
  assert.match(html, /BCC 字幕/)
  assert.match(html, /打开素材库/)
})

test('navigation retains tools, settings and recent tasks with full accessible titles', async () => {
  const html = await render('SideNav', {
    activeView: 'glossary', items: [
      { id: 'agent', label: '字幕助手', group: '日常流程' },
      { id: 'glossary', label: '术语审核', group: '字幕工具' },
      { id: 'settings', label: '设置', group: '系统' },
    ], sessions: [{ id: 'one', status: 'waiting', result: { probe: { title: '<a>很长的标题</a>' } } }],
  })
  assert.match(html, /新建字幕任务/)
  assert.match(html, /<details open/)
  assert.match(html, /nav-footer/)
  assert.match(html, /aria-current="page"/)
  assert.match(html, /&lt;a&gt;很长的标题&lt;\/a&gt;/)
  assert.match(html, /待你确认/)
})

test('glossary keeps evidence playback and explicit approval while folding file metadata', async () => {
  const html = await render('GlossaryReviewPanel', {
    glossaryPath: '/example/glossary.yaml', reviewReady: true, agentReview: true,
    glossaryItems: [{ section: 'characters', index: 0, source: '이름', romanized: 'ireum', zh: '', reviewed: false, note: '保留的识别说明' }],
  })
  assert.match(html, /一起确认这些名字/)
  assert.match(html, /<details class="glossary-file-details studio-disclosure">/)
  assert.match(html, /播放证据片段/)
  assert.match(html, /保留的识别说明/)
  assert.match(html, /还有 1 条待确认/)
})

test('subtitle workstation shows a fixed editor and a row for each cue', async () => {
  const cues = [1, 2, 3].map(index => ({ uid: `cue-${index}`, text: `字幕 ${index}`, start_time: '00:00:01,000', end_time: '00:00:02,000' }))
  const html = await render('SubtitleEditorPanel', { cues, subtitlePath: '/sample/zh.srt', saveReady: true, canUndo: true })
  assert.equal((html.match(/data-subtitle-textarea=/g) || []).length, 1)
  assert.equal((html.match(/data-subtitle-cue=/g) || []).length, 3)
  assert.match(html, /<table role="grid"/)
  assert.match(html, /音频波形校时/)
  assert.match(html, /下一条 <kbd>Enter<\/kbd>/)
  assert.match(html, /<kbd>Shift\+Enter<\/kbd> 换行/)
  assert.match(html, /<summary>快捷键<\/summary>/)
  assert.match(html, /aria-keyshortcuts="Control\+S Meta\+S"/)
  assert.match(html, /提前 \/ 延后 0\.01 秒/)
  assert.match(html, /Alt \+ Enter/)
  assert.match(html, /移动播放头 0\.1 秒/)
  assert.match(html, /删除本条（可撤回）/)
  assert.doesNotMatch(html, /aegi-shortcuts[^>]* open/)
  assert.match(html, /后面新增/)
  assert.match(html, /另存副本/)
  assert.match(html, /覆盖原字幕/)
  assert.match(html, /<details class="editor-batch studio-disclosure">/)
  assert.doesNotMatch(html, /editor-batch[^>]*open/)
})

test('external cue focus opens the requested row rather than the first row', async () => {
  const cues = [1, 2].map(index => ({ uid: `cue-${index}`, text: `字幕 ${index}`, start_time: '00:00:01,000', end_time: '00:00:02,000' }))
  const html = await render('SubtitleEditorPanel', { cues, focusedCueUid: 'cue-2', saveReady: true })
  assert.match(html, /data-subtitle-textarea="cue-2"/)
  assert.doesNotMatch(html, /data-subtitle-textarea="cue-1"/)
})

test('library opens on searchable visual cards, not upload forms and file paths', async () => {
  const html = await render('AssetLibrary', { assets: { projects: [{ name: '示例视频', path: '/sample', videos: [{ path: '/sample/video.mp4' }], modified_at: 10 }], ocr_jobs: [] } })
  assert.match(html, /搜索素材/)
  assert.match(html, /打开素材：示例视频/)
  assert.match(html, /导入素材/)
  assert.doesNotMatch(html, /id="localVideo"|删除素材目录|library-import"/)
})

test('term context and romanization remain visible even when a recommendation exists', async () => {
  const html = await render('GlossaryReviewPanel', { reviewReady: true, glossaryItems: [{ section: 'characters', index: 0, source: '이름', romanized: 'ireum', suggested_zh: '名字', context_text: '证据原句', blind_candidate_zh: '原句参考译文' }] })
  assert.match(html, /ireum/)
  assert.match(html, /证据原句/)
  assert.match(html, /填入推荐：名字/)
  assert.doesNotMatch(html, /无推荐|原句参考译文已就绪/)
})

test('OCR corrections are separate from history and one-off translations', async () => {
  const line = { id: 12, original: '[한 아람]' }
  const item = { section: 'characters', source: '아람', index: 0, source_lines: [line], zh: '[一个人]' }
  const html = await render('GlossaryReviewPanel', { reviewReady: true, glossaryItems: [item] })
  assert.match(html, /确认并记忆/)
  assert.match(html, /仅本次/)
  assert.match(html, /原文有误/)
  assert.match(html, /这像整句配字/)
  const edited = await render('GlossaryReviewPanel', { reviewReady: true,
    glossaryItems: [{ ...item, zh: '', ocr_corrections: [{ ...line, corrected: '[한 사람]' }] }] })
  assert.match(edited, /AI 复核原帧/)
  assert.match(edited, /确认修正/)
  assert.match(edited, /한 사람/)
})

test('batch download starts with a preview, not an automatic download', async () => {
  const html = await render('BatchDownloadPanel', { modelValue: 'https://youtube.com/@Follow_Rei' })
  assert.match(html, /解析列表/)
  assert.doesNotMatch(html, /<textarea[^>]*disabled/)
  assert.doesNotMatch(html, /加入队列/)
})

test('links provide direct download and preserve every OCR/cover option behind disclosures', async () => {
  const html = await render('VideoInputPanel', { url: 'https://youtube.com/watch?v=example', availableVideoFormats: [{ id: 'video-1', label: '2160p · WebM · AV1' }] })
  assert.match(html, /<form class="links-composer"/)
  assert.match(html, /type="submit"/)
  assert.match(html, /2160p · WebM · AV1/)
  assert.match(html, /查看字幕与视频信息/)
  assert.match(html, /封面与下载说明/)
  assert.match(html, /OCR 3.0 几何精修/)
  assert.match(html, /下载视频并运行 OCR/)
  assert.match(html, /<details class="link-tool-section link-tool-ocr-section"[^>]*>/)
  assert.doesNotMatch(html, /<details class="link-tool-section link-tool-ocr-section"[^>]*\bopen/)
})

test('probe result retains subtitles, title tools and source details without metric cards', async () => {
  const html = await render('VideoInfoPanel', { probe: { title: '示例视频', webpage_url: 'https://youtube.com/watch?v=example', subtitles: [{ lang: 'zh', kind: 'manual' }], agent_plan: { route: 'download_target_subtitle', selected_subtitle: { lang: 'zh', kind: 'manual' }, reasons: ['检测依据'] } } })
  assert.match(html, /下载推荐字幕/)
  assert.match(html, /下载字幕/)
  assert.match(html, /填入任务提示/)
  assert.match(html, /检测依据/)
  assert.doesNotMatch(html, /summary-grid|class="metric"/)
})

test('task cards surface stage status, artifacts and deletion while folding reruns and archives', async () => {
  const html = await render('TaskHistoryPanel', { tasks: [{ id: 'fixture', title: '历史任务', status: 'waiting', current_stage: 'glossary_review', run_generation: 2, stage_items: [{ id: 'glossary', status: 'waiting_review', glossary_path: '/sample/glossary.yaml' }, { id: 'translate', status: 'done', translated_srt: '/sample/zh.srt', can_rerun: true }], archived_runs: [{ generation: 1, artifacts: [{ kind: 'translated_srt', path: '/sample/old.srt' }] }] }] })
  assert.match(html, /继续任务/)
  assert.match(html, /打开中文字幕/)
  assert.match(html, /查看术语表/)
  assert.match(html, /<details class="history-task-details">/)
  assert.match(html, /从头重跑…/)
  assert.match(html, /重跑此阶段/)
  assert.match(html, /旧版中文字幕/)
  assert.match(html, /删除任务…/)
  assert.ok(html.indexOf('删除任务…') < html.indexOf('class="history-task-details"'))
  assert.match(html, /aria-label="各阶段状态"/)
  assert.match(html, /第 2 轮/)
})

test('media rows expose useful actions without needing to open the detail inspector', async () => {
  const html = await render('AssetLibrary', { assets: { projects: [
    { name: '带字幕的视频', path: '/one', source_type: 'youtube', videos: [{ path: '/one.mp4' }], subtitles: [{ path: '/one.zh.srt', role: 'translated' }] },
    { name: '尚未识别的视频', path: '/two', videos: [{ path: '/two.mp4' }] },
    { name: '音频素材', path: '/three', audios: [{ path: '/three.wav' }] },
  ] } })
  assert.equal((html.match(/class="library-card-actions"/g) || []).length, 3)
  assert.match(html, /载入项目/)
  assert.match(html, /精修字幕/)
  assert.match(html, /提取画面字幕/)
  assert.match(html, /语音识别/)
  assert.match(html, /文件与更多/)
  assert.match(html, /1 视频 · 1 字幕/)
  assert.doesNotMatch(html, /aria-label="所选素材详情"/)
})

test('running task deletion is visible but disabled, with real errors kept on failed cards', async () => {
  const html = await render('TaskHistoryPanel', { tasks: [
    { id: 'running', title: '正在处理', status: 'running', current_stage: 'autonomous_running', stage_items: [] },
    { id: 'failed', title: '失败任务', status: 'failed', current_stage: 'ocr_failed', stage_items: [{ id: 'ocr', status: 'failed', error: '具体失败原因' }] },
  ] })
  assert.match(html, /history-delete-task"[^>]*disabled[^>]*title="请先中断正在运行的任务"/)
  assert.match(html, /class="history-card-error"/)
  assert.match(html, /具体失败原因/)
})

test('settings show a shared model, optional vision and folded module overrides without exposing stored keys', async () => {
  const html = await render('SettingsPanel', { settings: { defaults: { provider_profile: 'sample' } }, providers: [{ id: 'sample', label: '示例服务', models: ['example-model'], key_configured: true }], selectedProviderId: 'sample', connection: { provider_id: 'sample', key_configured: true, api_key: 'must-not-be-rendered', key_write_allowed: true }, providerManagementAllowed: true })
  assert.match(html, /常用设置/)
  assert.match(html, /服务商管理/)
  assert.equal((html.match(/class="settings-model-row"/g) || []).length, 9)
  assert.match(html, /<details class="studio-disclosure settings-extra-models">/)
  assert.match(html, /名称与默认模型/)
  assert.match(html, /新增服务商/)
  assert.match(html, /删除当前服务商…/)
  assert.match(html, /type="password"/)
  assert.doesNotMatch(html, /must-not-be-rendered/)
  assert.match(html, /id="settingsDefaultModel"/)
  assert.match(html, /视觉模型（可选）/)
  assert.match(html, /按模块单独指定（高级）/)
  assert.match(html, /8 个文本模块共用通用模型/)
})

test('model picker is a closed searchable combobox and safely escapes model IDs', async () => {
  const html = await render('ModelPicker', { id: 'picker', label: '通用模型', modelValue: '<model-id>', models: ['<model-id>'] })
  assert.match(html, /role="combobox"/)
  assert.match(html, /aria-expanded="false"/)
  assert.match(html, /&lt;model-id&gt;/)
  assert.doesNotMatch(html, /<select|model-picker-popover/)
})

test('failed task does not offer viewing a stale running stage as its main action', async () => {
  const html = await render('TaskHistoryPanel', { tasks: [{ id: 'failed', status: 'failed', current_stage: 'autonomous_failed', stage_items: [{ id: 'translate', status: 'running' }] }] })
  assert.match(html, /继续任务/)
  assert.match(html, /Agent 处理失败/)
  assert.doesNotMatch(html, /查看运行/)
})

test('a task awaiting user review offers continuation despite a stale running stage', async () => {
  const html = await render('TaskHistoryPanel', { tasks: [{ id: 'waiting', status: 'waiting', current_stage: 'autonomous_review_required', stage_items: [{ id: 'translate', status: 'running' }] }] })
  assert.match(html, /继续任务/)
  assert.match(html, /字幕疑点待复核/)
  assert.doesNotMatch(html, /查看运行/)
})

test('translation separates operations and retains all eight conversion formats and timing modes', async () => {
  const html = await render('TranslationFlow', { sourceSrt: '/sample/source.srt', glossaryPath: '/sample/terms.yaml', extraHint: '固定译法' })
  for (const text of ['翻译为中文', '原文纠错', '格式转换', '生成术语表', '打开术语审核', 'readability_retime', 'standard_cleanup', 'translate_only', 'WebVTT', 'Bilibili BCC', 'SSA', 'JSON', 'LRC', 'TXT', 'ASS', 'SRT']) assert(html.includes(text), text)
  assert.match(html, /translation-timing/)
  assert.match(html, /固定译法/)
})

test('video processing keeps transforms and both overlay layers without a duplicate page header', async () => {
  const html = await render('VideoOverlayPanel', { inputVideo: '/sample/video.mp4' })
  for (const text of ['调整画面，保留原片', '水平镜像翻转', '裁掉画面边缘', '设置最终输出尺寸', '水印', '遮 Logo', '重置贴图位置', '生成处理后视频']) assert(html.includes(text), text)
  assert.match(html, /<details class="studio-disclosure overlay-stickers">/)
  assert.doesNotMatch(html, /type="file"/)
})

test('OCR version and reuse tools remain separate, including every V2/V3 refinement action', async () => {
  const common = { has_ocr_boxes: true, has_tracks: true, has_machine_source: true, source_srt: '/sample/source.srt', v3_refined_srt: '/sample/refined.srt' }
  const html = await render('OcrDevPanel', { ocrExtractionMode: 'region_v3', debugFolders: [{ ...common, path: '/sample/v2', name: 'V2', ocr_lab_version: 'v2' }, { ...common, path: '/sample/v3', name: 'V3', ocr_lab_version: 'v3' }] })
  assert.equal((html.match(/class="[^"]*\blab-version-card\b[^"]*"/g) || []).length, 3)
  for (const text of ['2.0 从 JSON 重建', '3.0 几何精修', '3.0 文字 + 分层精修', '3.0 仅重跑分层', '2.0 分层精修', '直接 LLM 去噪', '采样帧率', '短闪段平滑', '精确时间轴']) assert(html.includes(text), text)
  assert.match(html, /<details class="studio-disclosure lab-advanced">/)
})

test('OCR 4.0 has independent controls and original-language downloads', async () => {
  const html = await render('OcrDevPanel', { ocrExtractionMode: 'ocr4', inputVideo: '/v.mp4',
    result4: { input_video: '/v.mp4', play_srt: '/play', source_srt: '/combined', dialogue_srt: '/dialogue', caption_srt: '/caption' } })
  assert.match(html, /运行 OCR 4.0/)
  assert.doesNotMatch(html, /采样帧率|精确时间轴/)
  assert.equal((html.match(/\/api\/file\?path=/g) || []).length, 4)
})

test('compact crop controls fold numeric adjustments without removing any drag or nudge tools', async () => {
  const compact = await render('OcrCropControls', { compact: true, ocrExcludeEnabled: true })
  assert.match(compact, /<details class="crop-tune-panel crop-tune-compact">/)
  for (const text of ['上移亮区', '缩小亮区', '减少排除框上边界', '关闭排除框']) {
    assert(compact.includes(text), text)
  }
  const original = await render('OcrCropControls', {})
  assert.doesNotMatch(original, /<details class="crop-tune-panel/)
})

test('ASR Lab exposes all four versions and experiments retain their bounded ranges', async () => {
  const html = await render('AsrLabPanel', { asrVersion: 'autonomous-experimental', inputVideo: '/sample/video.mp4' })
  assert.equal((html.match(/class="[^"]*\blab-version-card\b[^"]*"/g) || []).length, 4)
  for (const text of ['ASR 2.2', 'ASR 1.0', '多模型 Agent', '自主字幕 Agent', '每段5秒到3分钟', '最多3段', '添加测试区间']) assert(html.includes(text), text)
  assert.match(html, /片段1开始/)
})

test('ASR previous results keep their own version and every diagnostic download', async () => {
  const result = { asr_version: '2.0', source_srt: '/sample/source.srt', speaker_srt: '/sample/speaker.srt', raw_source_srt: '/sample/raw.srt', recovery_raw_source_srt: '/sample/recovery.srt', words_path: '/sample/words.json', recovery_words_path: '/sample/recovery-words.json', focused_words_path: '/sample/focused-words.json', segments_path: '/sample/segments.json', recovery_segments_path: '/sample/recovery-segments.json', focused_segments_path: '/sample/focused-segments.json', quality_path: '/sample/quality.json', transcript_text: '识别全文内容', suspected_missing_regions: [{ review_id: 'one', text: '候选', start: 1, end: 2 }] }
  const html = await render('AsrLabPanel', { asrVersion: '1.0', result })
  assert.match(html, /本次结果 · ASR 2.2/)
  for (const text of ['采纳', '忽略', '试听', '识别全文内容', 'Words JSON', '定向重听 Segments', '补漏 SRT', '带说话人 SRT', '全部产物、原始数据与路径']) assert(html.includes(text), text)
})
