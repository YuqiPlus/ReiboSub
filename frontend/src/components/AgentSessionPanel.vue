<template>
  <section class="agent-cockpit" :class="{ 'agent-home': !session }">
    <div v-if="!session" class="agent-welcome">
      <span class="welcome-mark"><AppIcon name="language" :size="30" /></span>
      <h2>把视频交给我，<br />把理解留给你。</h2>
      <p>从一个链接开始，得到一份看得懂的字幕。</p>
    </div>

    <div v-if="session" class="agent-current-panel" :class="{ 'agent-result-view': isAutonomous }">
      <div class="agent-hero">
        <div class="agent-hero-copy">
          <h2>{{ itemLabel(session) }}</h2>
          <a v-if="sourceLink" class="agent-source-link" :href="sourceLink" target="_blank" rel="noreferrer"><AppIcon name="link" :size="14" />查看原视频</a>
        </div>
        <div class="agent-header-actions">
          <div class="agent-live-chip" :class="session?.status || 'idle'">
            <span></span>
            <b>{{ statusLabel }}</b>
          </div>
          <div class="toolbar agent-current-actions">
            <button v-if="segmentReplayAvailable && !archived && session.status === 'done'" class="secondary mini segment-replay-action" type="button" :disabled="archiving" title="新建实验任务，不覆盖当前字幕" @click="emit('segment-replay')"><AppIcon name="history" :size="15" />分段重跑（实验）</button>
            <button class="secondary mini" type="button" @click="$emit('new-task')"><AppIcon name="compose" :size="15" />新建任务</button>
            <button v-if="session?.retryable && !archived && !workCheckpoint" class="secondary mini" type="button" @click="$emit('retry-agent')">重试当前阶段</button>
            <button v-if="session?.result?.task_id && !archived && session.status !== 'running' && session.status !== 'queued'" class="secondary mini" type="button" :disabled="archiving" title="暂不处理，保留全部文件和记录，不再提醒审核" @click="$emit('archive-task')">归档</button>
            <button v-if="archived" class="secondary mini" type="button" :disabled="archiving" @click="$emit('restore-task')">恢复任务</button>
            <button v-if="session?.cancellable" class="danger secondary mini" type="button" @click="$emit('cancel-agent')">中断</button>
          </div>
        </div>
      </div>

      <div class="agent-response-heading"><span class="assistant-avatar"><AppIcon name="language" :size="20" /></span><b>ReiboSub</b><span v-if="!operationStatus && session.status !== 'done'">{{ phaseLabel }}</span></div>
      <p v-if="connectionNotice" class="agent-sync-notice" role="status">{{ connectionNotice }}</p>
      <p v-if="!archived && subtitleSourceLabel(session.result)" class="agent-source-note" role="status">{{ subtitleSourceLabel(session.result) }}</p>
      <p v-if="session.payload?.segmented_experiment" class="agent-source-note" role="status">分段实验 · 独立保存，不覆盖旧任务。<a v-if="session.result.segment_report" :href="'/api/file?path=' + encodeURIComponent(session.result.segment_report)" download>查看分段证据</a></p>
      <p v-if="session.result.scene_coverage_report" class="agent-source-note" role="status">已按场景核查底本<span v-if="session.result.scene_uncertain_window_count"> · {{ session.result.scene_uncertain_window_count }} 个区间仍有未确认候选</span>。<a :href="'/api/file?path=' + encodeURIComponent(session.result.scene_coverage_report)" download>查看取证记录</a></p>
      <p v-if="!archived && session.result.local_voice_review" class="agent-source-note" role="status">
        {{ localVoiceStatus }}。<a v-if="session.result.local_voice_review.report_path" :href="'/api/file?path=' + encodeURIComponent(session.result.local_voice_review.report_path)" download>查看原音核查记录</a>
      </p>
      <aside v-if="session.payload?.extraction_preference !== 'inplace' || session.status !== 'done' || session.result.glossary_path" class="glossary-readiness" :class="`review-${glossaryStatus.state}`" role="status">
        <AppIcon name="book" :size="18" /><div><b>术语审核 · {{ glossaryStatus.label }}</b><p>{{ glossaryStatus.message }}</p></div>
      </aside>
      <section v-if="closedDraft" class="agent-question" aria-label="任务结束说明">
        <div class="question-pulse">{{ manuallyCompleted ? '任务已结束 · 人工已处理' : `任务已结束 · ${session.result.unresolved_cue_ids?.length || 1} 条未确认` }}</div>
        <h3>{{ manuallyCompleted ? '字幕已按你的选择保存' : '字幕草稿已保存，未通过验收' }}</h3>
        <p>{{ session.result.quality_warning }}</p>
        <details v-if="session.result.human_reply_review"><summary>查看第 {{ session.result.human_reply_review.cue_id }} 条的复核结论与已提交线索</summary>
          <p>{{ session.result.human_reply_review.independent_reason_zh }}</p>
          <p v-for="(row, i) in session.result.human_reply_review.guidance || []" :key="i">{{ row.clue || row.preferred_zh }}</p>
        </details>
        <AgentIssueReview :session="session" @updated="$emit('issue-review-updated', $event)" />
      </section>

      <div v-if="operationStatus" class="agent-operation-status" role="status" aria-live="polite">
        <span class="agent-operation-spinner" aria-hidden="true"></span>
        <div>
          <b>{{ operationStatus.title }}</b>
          <p>{{ operationStatus.message }}</p>
          <details v-if="operationStatus.detail"><summary>进度详情</summary><small>{{ operationStatus.detail }}</small></details>
        </div>
      </div>

      <section v-if="workCheckpoint" class="agent-question" aria-label="继续已保存的任务">
        <div class="question-pulse">已暂停</div>
        <h3>进度已保存，随时可以继续</h3>
        <p>这次到了处理步数上限。继续会用上已有的字幕和核查结果，不用从头重跑。</p>
        <div class="toolbar"><button type="button" :disabled="retrying" @click="emit('retry-agent')">{{ retrying ? '正在恢复…' : '继续处理' }}</button></div>
      </section>
      <div v-else-if="!archived && session?.question?.kind" class="agent-question">
        <div class="question-pulse">{{ session.question.kind === 'autonomous_review_result' ? '复核结论' : '待你处理' }}</div>
        <h3>{{ ['autonomous_review_result','autonomous_issue_review'].includes(session.question.kind) ? '处理字幕未确认项' : session.question.title || '需要确认' }}</h3>
        <p v-if="!['autonomous_review_result','autonomous_issue_review'].includes(session.question.kind)">{{ session.question.message }}</p>
        <template v-if="session.question.kind === 'autonomous_review_result'"><details><summary>上次复核结论</summary><p>{{ session.question.review?.independent_reason_zh }}</p><p v-for="(row, i) in session.question.review?.guidance || []" :key="i">{{ row.clue || row.preferred_zh }}</p></details></template>
        <AgentIssueReview v-if="['autonomous_review_result','autonomous_issue_review'].includes(session.question.kind)" :session="session" @updated="$emit('issue-review-updated', $event)" />
        <div v-if="session.question.kind === 'autonomous_verification_review'" class="autonomous-question">
          <details v-for="(issue, i) in session.question.verification_issues || []" :key="i">
            <summary>{{ issue.id ? `第 ${issue.id} 条` : '结构检查' }}<span v-if="issue.source_quote" class="issue-preview">{{ issue.source_quote.slice(0, 60) }}</span><span v-else>查看待核查问题</span></summary>
            <p>{{ issue.reason_zh }}</p>
            <p v-if="issue.source_quote">原文：{{ issue.source_quote }}</p>
            <p v-if="issue.translation_quote">译文：{{ issue.translation_quote }}</p>
          </details>
        </div>
        <div v-if="session.question.kind === 'inplace_review'" class="autonomous-question">
          <AgentQuestionMedia :question="session.question" />
          <small>{{ session.question.item.before.join(' / ') }}</small>
          <strong>原声：{{ session.question.item.ko }}</strong>
          <small>{{ session.question.item.after.join(' / ') }}</small>
          <p v-for="line in session.question.item.screen" :key="line[0]">
            {{ line[1] === 'dialogue' ? '画面对白' : '配字' }}：{{ line[2] }} · {{ line[3] }}
          </p>
          <p v-if="session.question.item.draft">当前译文：{{ session.question.item.draft }}</p>
          <input v-model="inplaceText" maxlength="300" placeholder="填写这句的中文译文" aria-label="修订原位对白" />
          <div class="toolbar">
            <button type="button" :disabled="!inplaceText.trim()" @click="submitInplace('edit')">用我的译文</button>
            <button v-if="session.question.item.draft" class="secondary" type="button" @click="submitInplace('keep')">保留当前译文</button>
            <button v-if="session.question.item.screen.some(s => s[1] === 'dialogue')" class="secondary" type="button" @click="submitInplace('covered')">画面已说完整</button>
            <button class="secondary" type="button" @click="submitInplace('skip')">不翻译这句原声</button>
          </div>
        </div>
        <div v-if="session.question.kind === 'autonomous_question'" class="autonomous-question">
          <p v-if="session.question.question_type === 'translation'">请结合原片补充线索或确认译法；只对这条继续复核，不会重翻整片。</p>
          <AgentQuestionMedia :question="session.question" />
          <button v-for="candidate in session.question.candidate_details || []" :key="candidate.text" class="secondary" type="button"
            @click="$emit('answer-agent', { action: 'autonomous_reply', confirmed_text: candidate.text })">
            <b>{{ candidate.text }}</b><br /><small>{{ candidate.romanization }}</small><br /><span>{{ candidate.meaning_zh }}</span><br />确认采用
          </button>
          <input v-model="autonomousClue" placeholder="补一句线索，或说明你的字幕要求" aria-label="给自主Agent的线索" />
          <p v-if="session.question.unverified_suggestions?.length" class="muted">未证实的猜测：{{ session.question.unverified_suggestions.join(' / ') }}。这些不是原文证据，需你听片段后补充线索，不会自动写入字幕。</p>
        </div>
        <div v-if="session.question.selected_subtitle" class="agent-selected">
          <span>字幕</span>
          <b>{{ session.question.selected_subtitle.label || session.question.selected_subtitle.lang }}</b>
        </div>
        <div v-if="session.question.candidate_subtitles?.length" class="agent-candidates">
          <span>可选字幕</span>
          <div class="candidate-list">
            <b v-for="item in session.question.candidate_subtitles" :key="`${item.kind}-${item.lang}`">
              {{ item.label || `${item.lang} · ${item.kind}` }}
            </b>
          </div>
        </div>
        <div v-if="session.question.glossary_path" class="agent-selected">
          <span>Glossary</span>
          <b>{{ session.question.glossary_path }}</b>
        </div>
        <div v-if="session.question.reusable_ocr" class="agent-selected">
          <span>可复用 OCR</span>
          <b>{{ session.question.reusable_ocr.source_srt }}</b>
          <small>{{ reuseLabel(session.question.reusable_ocr) }}</small>
        </div>
        <div v-if="showOcrWorkbench" class="agent-inline-ocr-workbench">
          <div class="agent-inline-ocr-head">
            <div>
              <span>位置操作</span>
              <b>视频已下载，调整 OCR 字幕区域</b>
              <p>首帧会自动加载。直接拖动绿色字幕框，或拖右下角改变大小；调整会自动带入下一步 OCR。</p>
            </div>
            <span class="badge done">视频已就绪 · {{ currentSessionOcrPipeline.label }}</span>
          </div>
          <OcrCropControls
            title="OCR 字幕位置预览"
            :input-video="inputVideo"
            :ocr-scope="currentSessionOcrScope"
            :ocr-extraction-mode="currentSessionOcrPipeline.ocrExtractionMode"
            :ocr-shape-mode="currentSessionOcrPipeline.ocrShapeMode"
            :source-language="sourceLanguage"
            :ocr-language="ocrLanguage"
            :ocr-crop-top-ratio="ocrCropTopRatio"
            :ocr-crop-bottom-ratio="ocrCropBottomRatio"
            :ocr-crop-left-ratio="ocrCropLeftRatio"
            :ocr-crop-right-ratio="ocrCropRightRatio"
            :ocr-exclude-enabled="ocrExcludeEnabled"
            :ocr-exclude-top-ratio="ocrExcludeTopRatio"
            :ocr-exclude-bottom-ratio="ocrExcludeBottomRatio"
            :ocr-exclude-left-ratio="ocrExcludeLeftRatio"
            :ocr-exclude-right-ratio="ocrExcludeRightRatio"
            auto-load-preview
            @update:ocr-crop-top-ratio="$emit('update:ocrCropTopRatio', $event)"
            @update:ocr-crop-bottom-ratio="$emit('update:ocrCropBottomRatio', $event)"
            @update:ocr-crop-left-ratio="$emit('update:ocrCropLeftRatio', $event)"
            @update:ocr-crop-right-ratio="$emit('update:ocrCropRightRatio', $event)"
            @update:ocr-exclude-enabled="$emit('update:ocrExcludeEnabled', $event)"
            @update:ocr-exclude-top-ratio="$emit('update:ocrExcludeTopRatio', $event)"
            @update:ocr-exclude-bottom-ratio="$emit('update:ocrExcludeBottomRatio', $event)"
            @update:ocr-exclude-left-ratio="$emit('update:ocrExcludeLeftRatio', $event)"
            @update:ocr-exclude-right-ratio="$emit('update:ocrExcludeRightRatio', $event)"
          />
        </div>
        <div class="toolbar">
          <button
            v-if="isGlossaryQuestion"
            type="button"
            @click="$emit('open-glossary', { path: session.question.glossary_path, sessionId: session.id })"
          >
            打开 Glossary 审核
          </button>
          <button
            v-for="option in questionOptions"
            :key="option.action"
            type="button"
            :disabled="option.action === 'autonomous_reply' && !autonomousClue.trim()"
            :class="{ secondary: !primaryActions.includes(option.action) }"
            @click="$emit('answer-agent', option.action === 'autonomous_reply' ? { action: option.action, clue: autonomousClue } : option.action)"
          >
            {{ option.label }}
          </button>
          <button
            v-if="!isGlossaryQuestion && session.question.glossary_path"
            class="secondary"
            type="button"
            @click="$emit('open-glossary', { path: session.question.glossary_path, sessionId: session.id })"
          >
            打开 Glossary 审核
          </button>
        </div>
      </div>

      <div v-if="session && session.payload?.agent_mode !== 'autonomous'" class="agent-stage-card">
        <div class="agent-stage-head">
          <span>六阶段流程</span>
          <b>{{ phaseLabel }}</b>
        </div>
        <div class="agent-rail">
          <div v-for="step in steps" :key="step.id" class="agent-step" :class="step.state">
            <span>{{ step.index }}</span>
            <b>{{ step.label }}</b>
          </div>
        </div>
      </div>

      <div v-if="session.status === 'done' && session.result?.inplace_ass" class="agent-decision-card agent-delivery-card">
        <h3>原位翻译 2.6 · ASS 已生成</h3>
        <p>{{ session.result.inplace_screen_count }} 条原位文字 · {{ session.result.inplace_voice_count }} 条底部对白 · 白字黑边</p>
        <a class="button-link delivery-primary" :href="`/api/file?path=${encodeURIComponent(session.result.playback_ass || session.result.inplace_ass)}`" download><AppIcon name="download" :size="15" />下载原位 ASS</a>
        <p class="delivery-quality-note">自动译稿，未经人工校订。请单独加载此 ASS。<button class="ghost mini" type="button" @click="$emit('open-view', 'assets')">打开素材库</button></p>
      </div>
      <div v-if="(isAutonomous || session.status === 'done') && session.result?.translated_srt" class="agent-decision-card agent-delivery-card">
        <div class="delivery-file-icon"><AppIcon name="log" :size="21" /></div>
        <div class="delivery-heading">
          <h3>{{ closedDraft ? '已保存的字幕草稿' : session.status === 'done' ? `${deliverySubtitleLabel}${session.result.delivery_mode === 'existing_target_subtitle' ? '已就绪' : '已生成'}` : '已有字幕草稿' }}</h3>
          <span v-if="deliveryCount" class="delivery-count">{{ deliveryCount }} 条 · SRT</span>
        </div>
        <div class="delivery-actions">
          <a class="button-link delivery-primary" :href="`/api/file?path=${encodeURIComponent(playback.srt || session.result.translated_srt)}`" download><AppIcon name="download" :size="15" />{{ closedDraft ? '下载字幕草稿' : `下载${deliverySubtitleLabel} SRT` }}</a>
          <a v-if="playback.ass" class="delivery-secondary" :href="`/api/file?path=${encodeURIComponent(playback.ass)}`" download>固定轨道 ASS</a>
          <a v-if="session.result.source_srt" class="delivery-secondary" :href="`/api/file?path=${encodeURIComponent(session.result.original_source_srt || session.result.source_srt)}`" download>{{ session.result.original_source_srt ? '完整原文' : '原文字幕' }}</a>
          <a v-if="session.result.input_video" class="delivery-secondary" :href="`/api/file?path=${encodeURIComponent(session.result.input_video)}`" download>视频</a>
          <a v-if="session.result.translated_bcc" class="delivery-secondary" :href="`/api/file?path=${encodeURIComponent(session.result.translated_bcc)}`" download>BCC 字幕</a>
        </div>
        <p v-if="session.status === 'done'" class="delivery-quality-note">字幕已自动保存{{ session.result.subtitle_library_linked || session.result.input_video ? '并关联素材库' : '到服务器任务目录' }}，无需点击下载才会保存。<span v-if="session.result.translated_sidecar">字幕副本已保存到视频目录，任务版本记录保留。</span><button v-if="session.result.input_video" class="ghost mini" type="button" @click="$emit('open-view', 'assets')">打开素材库</button></p>
        <p v-if="session.result.bcc_export?.status === 'failed'" class="delivery-quality-note" role="status">{{ session.result.bcc_export.message }}</p>
        <p v-if="session.result.subtitle_delivery_warning" class="delivery-quality-note" role="status">{{ session.result.subtitle_delivery_warning }}</p>
        <p v-if="session.result.playback_warning" class="delivery-quality-note" role="status">{{ session.result.playback_warning }}</p>
        <p v-if="session.result.thumbnail_warning" class="delivery-quality-note" role="status">{{ session.result.thumbnail_warning }}</p>
        <p v-if="isAutonomous" class="delivery-quality-note">{{ autonomousDraftMessage(session) }}</p>
        <p v-if="session.result.suppressed_cue_ids?.length" class="delivery-quality-note">交付副本已合并 {{ session.result.suppressed_cue_ids.length }} 条重复词尾；原稿与编号映射保留。</p>
        <p v-if="session.result.skipped_cue_ids?.length" class="delivery-quality-note">已按你的选择不翻译原第 {{ session.result.skipped_cue_ids.join('、') }} 条，当前输出已跳过；完整原文与旧版保留。</p>
      </div>
      <p v-if="!archived && agentDecision && session.status === 'running' && session.phase === 'autonomous_decide' && !session.result.autonomous_decision?.tool" class="agent-current-summary">{{ agentDecision.summary }}</p>
      <details v-if="agentDecision || session?.result?.autonomous_actions?.length" class="agent-decision-card agent-activity-details">
        <summary>处理过程<span class="agent-detail-count">{{ session.result.autonomous_actions?.length || 0 }} 项操作</span></summary>
        <template v-if="agentDecision">
          <details>
            <summary>上次决策时的计划与依据</summary>
            <p>{{ agentDecision.summary }}</p>
            <p><b>当时选择的行动：</b>{{ agentDecision.reason }}</p>
            <p v-if="agentDecision.nextCheck"><b>核对目标：</b>{{ agentDecision.nextCheck }}</p>
            <p>计划会随工具结果调整，不是固定执行流程。</p>
            <ol><li v-for="(item, i) in agentDecision.plan" :key="`plan-${i}`">{{ item }}</li></ol>
            <p v-for="(item, i) in agentDecision.unknowns" :key="`unknown-${i}`">待核查：{{ item }}</p>
            <small>依据记录：{{ agentDecision.evidenceRefs.join('、') }}</small>
          </details>
        </template>
        <p v-else>{{ session.result.autonomous_actions.at(-1)?.reason }}</p>
        <ol class="agent-activity-list">
          <li v-for="(event, i) in session.result.autonomous_actions" :key="i">
            <details>
              <summary><span class="activity-number">{{ i + 1 }}</span><span>{{ autonomousToolLabels[event.tool] || event.tool }}</span><span class="activity-state" :class="{ 'not-done': event.status !== 'done' }">{{ event.status === 'done' ? '完成' : '未完成' }}</span></summary>
              <p>{{ friendlyAgentText(event.reason) }}</p>
            </details>
          </li>
        </ol>
        <details v-if="session.result.autonomous_decisions?.length" class="agent-decision-archive"><summary>逐次判断依据</summary>
          <details v-for="(decision, i) in session.result.autonomous_decisions || []" :key="`decision-${i}`">
            <summary>{{ autonomousToolLabels[decision.tool] || decision.tool }} · {{ decision.status === 'done' ? '已执行' : '未完成' }}</summary>
            <p>{{ friendlyAgentText(decision.summary) }}</p>
            <p>预期核对：{{ friendlyAgentText(decision.next_check) }}</p>
            <small>依据：{{ (decision.evidence_refs || []).map(evidenceRefLabel).join('、') }}</small>
          </details>
        </details>
      </details>
      <details v-if="localReview" class="agent-decision-card agent-review-details">
        <summary>局部复核记录<span class="agent-detail-count">{{ localReview.decisions.length }} 条</span></summary>
        <p>只复核已授权条目，未重翻整片；未通过检查的修改不会写入。</p>
        <details v-for="row in localReview.decisions" :key="row.id">
          <summary>{{ row.suppressed_in_delivery ? '原字幕' : '字幕' }} {{ row.id }} · {{ row.suppressed_in_delivery ? '重复词尾已并入前句（仅交付副本）' : row.action === 'revise' ? '已局部修改' : row.action === 'keep' ? '保留当前译文' : concludedWithIssues ? '未确认，已随草稿结束' : '仍待确认，未修改' }}</summary>
          <p>原译：{{ row.before || '（空）' }}</p><p v-if="row.after !== row.before">修订：{{ row.after }}</p>
          <p>{{ row.reason_zh }}</p>
        </details>
      </details>
      <details v-if="session?.question?.kind !== 'autonomous_verification_review' && session?.result?.autonomous_verification?.status === 'complete' && session.result.autonomous_verification.issues?.length" class="agent-decision-card agent-review-details">
        <summary>{{ concludedWithIssues ? '保留的未确认项' : '检查结果' }} · {{ session.result.autonomous_verification.issues.length }} {{ concludedWithIssues ? '条' : '处待复核' }}</summary>
        <p v-if="session.result.autonomous_verification.structure">原文 {{ session.result.autonomous_verification.structure.source_count }} 条 · 译文 {{ session.result.autonomous_verification.structure.target_count }} 条</p>
        <details v-for="(issue, i) in session.result.autonomous_verification.issues.slice(0, 12)" :key="i">
          <summary>{{ issue.id ? `第 ${issue.id} 条：` : '' }}{{ issue.reason_zh }}</summary>
          <p v-if="issue.source_quote">原文：{{ issue.source_quote }}</p>
          <p v-if="issue.kind === 'empty_translation'">译文：当前为空，需要局部复核，不会因此重翻整片或重新对齐。</p>
          <p v-else-if="issue.translation_quote">译文：{{ issue.translation_quote }}</p>
        </details>
      </details>

      <div v-if="agentPlan && session?.payload?.agent_mode !== 'autonomous'" class="agent-decision-card">
        <div>
          <span>Agent 判断</span>
          <h3>{{ routeLabel }}</h3>
        </div>
        <p v-if="agentPlan.reasons?.length">{{ agentPlan.reasons[0] }}</p>
        <div v-if="detectedLanguage" class="agent-selected">
          <span>音源语言</span>
          <b>{{ detectedLanguage }}</b>
        </div>
        <div v-if="agentPlan.selected_subtitle" class="agent-selected">
          <span>推荐字幕</span>
          <b>{{ agentPlan.selected_subtitle.label || agentPlan.selected_subtitle.lang }}</b>
        </div>
        <div v-if="agentPlan.reference_subtitle" class="agent-selected">
          <span>参考字幕</span>
          <b>{{ agentPlan.reference_subtitle.label || agentPlan.reference_subtitle.lang }}</b>
        </div>
        <div v-if="candidateSubtitles.length" class="agent-candidates">
          <span>人工字幕候选</span>
          <div class="candidate-list">
            <b v-for="item in candidateSubtitles" :key="`${item.kind}-${item.lang}`">
              {{ item.label || `${item.lang} · ${item.kind}` }}
            </b>
          </div>
        </div>
      </div>

      <div v-if="!archived && status && statusClass === 'bad'" class="status agent-status" :class="statusClass" role="alert">{{ status }}</div>
    </div>

    <section v-if="!session" class="agent-launchpad agent-new-task" aria-label="新建字幕任务">
      <form class="agent-command" @submit.prevent="submitTask">
        <div class="agent-url-field">
          <label class="sr-only" for="agentUrl">YouTube / B 站链接或视频 ID，分 P 可带 ?p=2</label>
          <input id="agentUrl" :value="url" autocomplete="off" placeholder="粘贴 YouTube / B 站视频链接，分 P 可带 ?p=2…" @input="$emit('update:url', $event.target.value)" />
        </div>
        <div class="composer-controls">
          <label class="composer-select"><AppIcon name="spark" :size="16" /><span class="sr-only">处理模式</span><select aria-label="处理模式" :value="agentMode" @change="$emit('update:agentMode', $event.target.value)"><option value="autonomous">自主 Agent · 实验</option><option value="workflow">经典工作流</option></select></label>
          <label v-if="agentMode === 'autonomous'" class="composer-select">
            <span class="sr-only">字幕提取偏好</span>
            <select aria-label="字幕提取偏好" :value="extractionPreference" @change="$emit('update:extractionPreference', $event.target.value)">
              <option value="auto">智能提取</option>
              <option value="screen">仅内嵌字幕</option>
              <option value="speech">仅语音</option>
              <option value="inplace">原位翻译 2.6 · 独立识别</option>
            </select>
          </label>
          <label class="composer-select"><AppIcon name="language" :size="16" /><span class="sr-only">音源语言</span><select aria-label="音源语言" :value="sourceLanguage" @change="$emit('update:sourceLanguage', $event.target.value)"><option value="auto">自动识别语言</option><option value="korean">韩语</option><option value="japanese">日语</option><option value="english">英语</option><option value="chinese">中文</option></select></label>
          <label class="composer-select"><span>译成</span><select aria-label="目标字幕语言" :value="targetLanguage" @change="$emit('update:targetLanguage', $event.target.value)"><option v-for="language in targetLanguages" :key="language.id" :value="language.id">{{ language.label }}</option></select></label>
        </div>
        <div class="agent-submit">
          <button type="submit" :disabled="starting || !url.trim()" :aria-label="starting ? '正在启动任务' : '开始制作字幕'" :title="starting ? '正在启动' : '开始制作字幕'">
            <span v-if="starting" class="agent-operation-spinner"></span><AppIcon v-else name="arrow" :size="23" />
          </button>
        </div>
      </form>

      <p v-if="agentMode === 'autonomous'" class="agent-composer-help">
        {{ extractionPreference === 'inplace' ? '韩语 → 简体中文。独立识别画面和原声，不读外挂或旧译稿。参考历史术语，等你确认后再翻译并输出白字黑边 ASS。将调用付费模型。' :
           extractionPreference === 'screen' ? '只收录画面中的节目字幕和配字，语音仅辅助校对。' :
           extractionPreference === 'speech' ? '只转录原声对白，忽略画面文字和外挂字幕。' :
           '优先使用可靠字幕，按场景补充未被字幕表达的对白。' }}
      </p>
      <p class="agent-composer-help">提交后可继续粘贴下一个链接；任务在后台处理，GPU 忙时自动排队。</p>
      <div v-if="visibleSubmissions.length" class="agent-submission-receipts" aria-label="最近提交的任务" aria-live="polite">
        <div v-for="item in visibleSubmissions" :key="item.id" class="agent-submission-receipt" :class="item.status">
          <span v-if="item.status === 'submitting'" class="agent-operation-spinner" aria-hidden="true"></span>
          <div class="agent-submission-copy">
            <b>{{ item.status === 'submitting' ? '正在创建 · 可继续添加其他链接' : item.status === 'accepted' ? '已创建 · 已交给后台处理' : '创建未确认' }}</b>
            <span :title="item.url">{{ submissionTitle(item) }}</span>
            <small v-if="item.error">{{ item.error }}</small>
          </div>
          <button v-if="item.status === 'accepted'" class="secondary" type="button" @click="$emit('select-agent', item.sessionId)">查看任务</button>
          <button v-else-if="item.status === 'failed'" class="secondary" type="button" @click="$emit('update:url', item.url)">重新填入链接</button>
        </div>
      </div>
      <p v-if="status && statusClass === 'bad'" class="status bad" role="alert">{{ status }}</p>

      <div v-if="agentMode !== 'autonomous'" class="agent-context-strip agent-basic-settings">
        <div class="agent-setting">
          <span>字幕目标</span>
          <div class="segmented">
            <button type="button" :class="{ active: embeddedSubtitleGoal === 'screen_subtitle' }" @click="$emit('update:embeddedSubtitleGoal', 'screen_subtitle')">复刻画面</button>
            <button type="button" :class="{ active: embeddedSubtitleGoal === 'full_speech' }" @click="$emit('update:embeddedSubtitleGoal', 'full_speech')">完整听译</button>
          </div>
        </div>
        <div class="agent-setting agent-pipeline-setting">
          <span>需要 OCR 时使用</span>
          <div class="segmented">
            <button type="button" :class="{ active: ocrPipelineVersion === 'v1' }" @click="$emit('update:ocrPipelineVersion', 'v1')">OCR 1.0（旧版）</button>
            <button type="button" :class="{ active: ocrPipelineVersion === 'v2' }" @click="$emit('update:ocrPipelineVersion', 'v2')">OCR 2.0（稳定）</button>
            <button type="button" :class="{ active: ocrPipelineVersion === 'v3' }" @click="$emit('update:ocrPipelineVersion', 'v3')">OCR 3.0（稳定）</button>
          </div>
          <p class="agent-pipeline-note">{{ activeOcrPipeline.description }}</p>
          <p class="agent-pipeline-note">用于整片 OCR 与 ASR + OCR 参考路线；“英文定轴 + 原声 OCR”保留独立流程，直接采用人工字幕时不会运行 OCR。</p>
        </div>
      </div>

      <details v-if="agentMode === 'autonomous'" class="agent-advanced-settings">
        <summary>补充要求与能力说明 <span v-if="extraHint.trim()" class="composer-hint-set">已填写</span></summary>
        <label>补充要求<input :value="extraHint" placeholder="例如：对白和画面配字都保留，不要节目水印" @input="$emit('update:extraHint', $event.target.value)" /></label>
        <p>无需选择测试区间；按整片处理。首版视频下载与重识别工具限1小时以内，较长素材可先尝试已有外挂字幕。</p>
        <p>B 站默认自动识别音源，译成简体中文；两项可分别修改。先检查现成目标字幕。韩语内嵌对白优先参考韩英人工轴；没有可用参考轴时，画面与对白基本对应走 OCR 4.0，不完全对应走 Hybrid 2.3。无内嵌对白时用本地语音识别。翻译前仍由你确认术语；视觉分析需要支持图片的模型。</p>
      </details>
      <details v-else class="agent-advanced-settings">
        <summary>高级设置：语言、内嵌字幕、任务提示与 OCR 裁框</summary>
        <div class="agent-context-strip">
          <div class="agent-setting">
            <span>内嵌字幕提示</span>
            <div class="segmented">
              <button type="button" :class="{ active: embeddedSubtitleHint === 'unknown' }" @click="$emit('update:embeddedSubtitleHint', 'unknown')">不清楚</button>
              <button type="button" :class="{ active: embeddedSubtitleHint === 'yes' }" @click="$emit('update:embeddedSubtitleHint', 'yes')">有</button>
              <button type="button" :class="{ active: embeddedSubtitleHint === 'no' }" @click="$emit('update:embeddedSubtitleHint', 'no')">没有</button>
            </div>
          </div>
          <div class="agent-setting">
            <span>音源语言</span>
            <select :value="sourceLanguage" @change="$emit('update:sourceLanguage', $event.target.value)">
              <option value="auto">自动</option>
              <option value="korean">韩语</option>
              <option value="japanese">日语</option>
              <option value="english">英语</option>
              <option value="chinese">中文</option>
            </select>
          </div>
          <div class="agent-setting">
            <span>OCR 字幕语言</span>
            <select :value="ocrLanguage" @change="$emit('update:ocrLanguage', $event.target.value)">
              <option value="auto">跟随音源</option>
              <option value="korean">韩语</option>
              <option value="japanese">日语</option>
              <option value="english">英语</option>
              <option value="chinese">中文</option>
            </select>
          </div>
          <div v-if="ocrPipelineVersion === 'v1'" class="agent-setting">
            <span>OCR 模式</span>
            <div class="segmented">
              <button type="button" :class="{ active: ocrScope !== 'smart_full' }" @click="setOcrMode('limited')">限定区域</button>
              <button type="button" :class="{ active: ocrScope === 'smart_full' }" @click="setOcrMode('smart_full')">全屏辅助</button>
            </div>
          </div>
          <div v-if="inputVideo" class="agent-setting">
            <span>裁剪预设</span>
            <div class="segmented">
              <button type="button" :class="{ active: isCropPreset(0.58) }" @click="applyCropPreset(0.58)">底部</button>
              <button type="button" :class="{ active: isCropPreset(0.38) }" @click="applyCropPreset(0.38)">中下</button>
            </div>
          </div>
          <div class="agent-hint-field">
            <label for="agentHint">任务提示</label>
            <textarea id="agentHint" class="compact-textarea" :value="extraHint" placeholder="人名、节目名、固定译法" @input="$emit('update:extraHint', $event.target.value)" />
          </div>
        </div>

        <div v-if="inputVideo && !showOcrWorkbench" class="agent-ocr-workbench">
          <OcrCropControls
            title="OCR 裁剪预览"
            :input-video="inputVideo"
            :ocr-scope="effectiveOcrScope"
            :ocr-extraction-mode="activeOcrPipeline.ocrExtractionMode"
            :ocr-shape-mode="activeOcrPipeline.ocrShapeMode"
            :source-language="sourceLanguage"
            :ocr-language="ocrLanguage"
            :ocr-crop-top-ratio="ocrCropTopRatio"
            :ocr-crop-bottom-ratio="ocrCropBottomRatio"
            :ocr-crop-left-ratio="ocrCropLeftRatio"
            :ocr-crop-right-ratio="ocrCropRightRatio"
            :ocr-exclude-enabled="ocrExcludeEnabled"
            :ocr-exclude-top-ratio="ocrExcludeTopRatio"
            :ocr-exclude-bottom-ratio="ocrExcludeBottomRatio"
            :ocr-exclude-left-ratio="ocrExcludeLeftRatio"
            :ocr-exclude-right-ratio="ocrExcludeRightRatio"
            @update:ocr-crop-top-ratio="$emit('update:ocrCropTopRatio', $event)"
            @update:ocr-crop-bottom-ratio="$emit('update:ocrCropBottomRatio', $event)"
            @update:ocr-crop-left-ratio="$emit('update:ocrCropLeftRatio', $event)"
            @update:ocr-crop-right-ratio="$emit('update:ocrCropRightRatio', $event)"
            @update:ocr-exclude-enabled="$emit('update:ocrExcludeEnabled', $event)"
            @update:ocr-exclude-top-ratio="$emit('update:ocrExcludeTopRatio', $event)"
            @update:ocr-exclude-bottom-ratio="$emit('update:ocrExcludeBottomRatio', $event)"
            @update:ocr-exclude-left-ratio="$emit('update:ocrExcludeLeftRatio', $event)"
            @update:ocr-exclude-right-ratio="$emit('update:ocrExcludeRightRatio', $event)"
          />
        </div>
        <div v-else class="empty">Agent 下载视频后，这里会显示抽帧裁框预览。</div>
      </details>
      <p v-if="status" class="status" :class="statusClass" role="status">{{ status }}</p>
    </section>

    <div v-if="!session" class="agent-home-shortcuts">
      <button type="button" @click="$emit('open-view', 'new-task')"><AppIcon name="download" :size="17" />我只想下载视频</button>
      <button type="button" @click="$emit('open-view', 'assets')"><AppIcon name="folder" :size="17" />使用本地素材</button>
    </div>
    <p v-if="!session" class="agent-home-note">视频会保存到素材库。人名和专名，仍由你来决定。</p>

    <details v-if="session" class="agent-session-strip agent-technical-details">
      <summary>文件与运行详情</summary>
      <div class="agent-technical-stack">
        <div v-if="currentJobLabel" class="agent-monitor">
          <span>底层任务</span>
          <b>{{ currentJobLabel }}</b>
          <pre v-if="currentJobLogs.length">{{ currentJobLogs.join('\n') }}</pre>
        </div>

        <div v-if="resultItems.length" class="agent-outputs">
          <h3>产物</h3>
          <div v-for="item in resultItems" :key="item.label" class="path-row">
            <span>{{ item.label }}</span>
            <code>{{ item.value }}</code>
          </div>
        </div>

        <div class="agent-log">
          <h3>时间线</h3>
          <ol>
            <li v-for="(line, index) in sessionLogs" :key="`${index}-${line}`">{{ line }}</li>
          </ol>
        </div>
      </div>
    </details>
  </section>
</template>

<script setup>
import { computed, ref, watch } from 'vue'
import AppIcon from './AppIcon.vue'
import AgentQuestionMedia from './AgentQuestionMedia.vue'
import AgentIssueReview from './AgentIssueReview.vue'
import { taskDisplayTitle } from '../taskIdentity.js'
import { isAgentWorkCheckpoint, isArchivedTask } from '../taskLifecycle.js'
import { glossaryReviewPresentation } from '../glossaryReviewFlow.js'
import { targetLanguages, targetSubtitleLabel, sessionTargetLanguage } from '../translationLanguages.js'
import { currentLocalReview, autonomousDraftMessage, publicAgentDecision, friendlyAgentText, evidenceRefLabel, subtitleSourceLabel } from '../autonomousPresentation.js'
import OcrCropControls from './OcrCropControls.vue'
import { getAgentOcrPipeline, inferAgentOcrPipelineVersion } from '../agentOcrPipeline.js'
import {
  agentOperationPresentation,
  buildAgentFlowSteps,
  presentAgentQuestionOptions,
  routeLabel as formatRouteLabel,
  sessionPhaseLabel,
  shouldShowAgentOcrWorkbench,
} from '../agentFlowPresentation.js'

const props = defineProps({
  agentMode: { type: String, default: 'workflow' },
  extractionPreference: { type: String, default: 'auto' },
  url: { type: String, default: '' },
  embeddedSubtitleHint: { type: String, default: 'unknown' },
  embeddedSubtitleGoal: { type: String, default: 'screen_subtitle' },
  sourceLanguage: { type: String, default: 'auto' },
  targetLanguage: { type: String, default: 'zh' },
  ocrLanguage: { type: String, default: 'auto' },
  ocrScope: { type: String, default: 'bottom' },
  ocrPipelineVersion: { type: String, default: 'v3' },
  inputVideo: { type: String, default: '' },
  ocrCropTopRatio: { type: Number, default: 0.58 },
  ocrCropBottomRatio: { type: Number, default: 0 },
  ocrCropLeftRatio: { type: Number, default: 0 },
  ocrCropRightRatio: { type: Number, default: 0 },
  ocrExcludeEnabled: { type: Boolean, default: false },
  ocrExcludeTopRatio: { type: Number, default: 0.04 },
  ocrExcludeBottomRatio: { type: Number, default: 0.82 },
  ocrExcludeLeftRatio: { type: Number, default: 0.76 },
  ocrExcludeRightRatio: { type: Number, default: 0.02 },
  extraHint: { type: String, default: '' },
  session: { type: Object, default: null },
  sessions: { type: Array, default: () => [] },
  starting: { type: Boolean, default: false },
  archiving: { type: Boolean, default: false },
  retrying: { type: Boolean, default: false },
  segmentReplayAvailable: { type: Boolean, default: false },
  submissions: { type: Array, default: () => [] },
  status: { type: String, default: '' },
  statusClass: { type: String, default: '' },
  connectionNotice: { type: String, default: '' },
})

const emit = defineEmits([
  'update:agentMode',
  'update:extractionPreference',
  'update:url',
  'update:embeddedSubtitleHint',
  'update:embeddedSubtitleGoal',
  'update:sourceLanguage',
  'update:targetLanguage',
  'update:ocrLanguage',
  'update:ocrScope',
  'update:ocrPipelineVersion',
  'update:ocrCropTopRatio',
  'update:ocrCropBottomRatio',
  'update:ocrCropLeftRatio',
  'update:ocrCropRightRatio',
  'update:ocrExcludeEnabled',
  'update:ocrExcludeTopRatio',
  'update:ocrExcludeBottomRatio',
  'update:ocrExcludeLeftRatio',
  'update:ocrExcludeRightRatio',
  'update:extraHint',
  'start-agent',
  'answer-agent',
  'issue-review-updated',
  'cancel-agent',
  'retry-agent',
  'segment-replay',
  'archive-task',
  'restore-task',
  'select-agent',
  'open-task-history',
  'open-glossary',
  'new-task',
  'open-view',
])
function submitTask() {
  if (!props.starting && props.url.trim()) emit('start-agent')
}
const visibleSubmissions = computed(() => props.submissions.filter((item, index) => index < 5 || item.status === 'submitting'))
function submissionTitle(item) {
  const session = props.sessions.find((session) => session.id === item.sessionId)
  return session ? taskDisplayTitle(session) : item.url
}
const sourceLink = computed(() => {
  const value = props.session?.result?.probe?.webpage_url || props.session?.payload?.url || ''
  try { const parsed = new URL(value); return ['https:', 'http:'].includes(parsed.protocol) ? parsed.href : '' } catch { return '' }
})
const autonomousClue = ref('')
const inplaceText = ref('')
watch(() => props.session?.question?.item?.token, () => { inplaceText.value = '' })
function submitInplace(choice) {
  emit('answer-agent', { action: 'inplace_decision', choice,
    token: props.session.question.item.token, text: inplaceText.value })
}
const isAutonomous = computed(() => props.session?.payload?.agent_mode === 'autonomous')
const concludedWithIssues = computed(() => props.session?.result?.completion_status === 'completed_with_issues')
const manuallyCompleted = computed(() => props.session?.result?.completion_status === 'completed_manually')
const closedDraft = computed(() => concludedWithIssues.value || manuallyCompleted.value)
const playback = computed(() => {
  const result = props.session?.result
  if (props.session?.status !== 'done' || closedDraft.value || result?.review_passed === false) return {}
  return { srt: result?.playback_srt || result?.translated_sidecar, ass: result?.playback_ass }
})
const deliveryCount = computed(() => {
  const result = props.session?.result || {}
  const count = result.delivery_cue_count ?? result.autonomous_verification?.structure?.delivery_cue_count ?? result.autonomous_verification?.structure?.target_count
  return Number.isInteger(count) && count > 0 ? count : null
})
const localReview = computed(() => currentLocalReview(props.session?.result))
const agentDecision = computed(() => publicAgentDecision(props.session?.result))
watch(() => [props.session?.id, props.session?.question?.message], () => { autonomousClue.value = '' })

function setOcrMode(mode) {
  emit('update:ocrScope', mode === 'smart_full' ? 'smart_full' : 'bottom')
}

function applyCropPreset(topRatio) {
  emit('update:ocrCropTopRatio', topRatio)
  emit('update:ocrCropBottomRatio', 0)
}

function isCropPreset(topRatio) {
  return Math.abs(Number(props.ocrCropTopRatio || 0) - topRatio) < 0.005
}

const activeOcrPipeline = computed(() => getAgentOcrPipeline(props.ocrPipelineVersion))
const effectiveOcrScope = computed(() => ['v2', 'v3'].includes(props.ocrPipelineVersion) ? 'bottom' : props.ocrScope)
const currentSessionOcrPipelineVersion = computed(() => inferAgentOcrPipelineVersion(props.session?.payload || {}))
const currentSessionOcrPipeline = computed(() => getAgentOcrPipeline(currentSessionOcrPipelineVersion.value))
const currentSessionOcrScope = computed(() => (
  ['v2', 'v3'].includes(currentSessionOcrPipelineVersion.value)
    ? 'bottom'
    : (props.session?.payload?.ocr_scope || props.ocrScope)
))

const statusLabel = computed(() => {
  if (archived.value) return '已归档'
  if (!props.session) return ''
  if (workCheckpoint.value) return '已暂停 · 可继续'
  if (manuallyCompleted.value) return '已结束 · 人工已处理'
  if (concludedWithIssues.value) return '已结束 · 有未确认项'
  if (['autonomous_review_result','autonomous_issue_review'].includes(props.session.question?.kind)) return '待人工处理字幕疑点'
  if (props.session.status === 'running') return '运行中'
  if (props.session.status === 'waiting') return '等待确认'
  if (props.session.status === 'done') return '完成'
  if (props.session.status === 'failed') return '失败'
  if (props.session.status === 'cancelled') return '已取消'
  return props.session.status
})

const phaseLabel = computed(() => {
  if (archived.value) return '暂不处理 · 记录已保留'
  if (workCheckpoint.value) return '进度已保存'
  const phase = props.session?.phase || ''
  if (phase.startsWith('autonomous_')) return autonomousToolLabels[phase.slice(11)] || '自主检查与工具执行'
  return sessionPhaseLabel(phase)
})
const autonomousToolLabels = { decide: '判断下一步', planner: '检查下一步决策', probe: '检查链接', download: '下载视频', captions: '取得外挂字幕', sample_frames: '抽帧观察',
  review_screen_roles: '区分画面配字与对白', assemble_mixed_source: '合并画面配字与原声字幕', scoped_recovery: '复用结果恢复处理',
  review_screen_cues: '看原帧核查 OCR 疑点', apply_screen_cue_review: '另存清理后的原文',
  replay_segment_evidence: '复用分段证据并组装新原文',
  review_scene_source: '核查区间里的画面和对白', assemble_scene_source: '按场景组装原文',
  refine_screen_ocr: '核查画面文字候选', finalize_screen_ocr: '整理内嵌字幕', screen_supplement: '核查独立画面配字',
  voice_timeline_recovered: '复用对白并校正时间接缝', scene_evidence_recovery: '复用已有画面和音频证据',
  analyze_frames: '分析画面', ocr_trial: '试跑OCR与遮罩', ocr: '提取画面字幕', asr: '听取音频', detect_language: '判断音源语言',
  check_dialogue: '核对画面与语音', manual_ko: '核验韩语人工字幕和英文参考', anchor_ocr: '按人工字幕轴识别画面', ocr4: 'OCR 4.0 双轨提取',
  hybrid23: 'Hybrid 2.3 · 分轨融合与视觉去噪',
  select_source: '选择原文', inspect: '检查原文', review_audio: '局部重听', patch: '修正原文', translate: '翻译字幕',
  verify: '检查译文', align: '校准时间', question: '需要一点线索', review_result: '局部复核已结束', issue_review: '人工处理未确认项', finish: '交付字幕',
  inspect_target: '检查现成目标字幕', deliver_target: '直接交付现成目标字幕', ask_target: '确认现成字幕疑点', read_subtitles: '查看字幕上下文', review_target: '对照原文抽查现成目标字幕', transcribe_clip: '局部音频取证', target_review: '确认现成字幕覆盖', target_caption_choice: '选择现成字幕处理方式',
  internal_recovery: '恢复验收状态', format_recovery: '恢复已确认的格式清理', review_scope: '暂停于局部复核边界', internal_error: '内部错误（字幕已保留）', verification_review: '已有具体疑点，未改稿',
  review_translation: '局部复核译文（不重翻整片）', ask_user: '询问具体字幕疑点', reuse_source: '复用既有原字幕', reuse_translation: '复用既有译文字幕',
  glossary: '准备Glossary，等待人工审核', human_glossary_review: '用户已审核Glossary' }

const primaryActions = ['use_recommended', 'start_hybrid_anchor_ocr', 'use_cached_ocr', 'download_video_for_preview', 'run_ocr', 'run_asr', 'run_asr_with_ocr', 'probe_audio_language']
const isGlossaryQuestion = computed(() => props.session?.phase === 'review_glossary' || props.session?.question?.kind === 'review_glossary')
const glossaryStatus = computed(() => glossaryReviewPresentation(props.session))
const questionOptions = computed(() => presentAgentQuestionOptions(props.session))
const archived = computed(() => isArchivedTask(props.session))
const workCheckpoint = computed(() => isAgentWorkCheckpoint(props.session))
const localVoiceStatus = computed(() => {
  const report = props.session?.result?.local_voice_review
  const engines = report?.engines || {}
  if (engines.whisper === 'done' && engines.qwen === 'done') return '已用本地 Whisper 和 Qwen 复核疑句'
  if (engines.whisper === 'done') return '已用本地 Whisper 复核；Qwen 未提供有效候选'
  if (engines.qwen === 'done') return '已取得本地 Qwen 候选，未做双模型确认'
  return '本地复核未得到有效候选，原文已保留'
})
const operationStatus = computed(() => archived.value ? null : agentOperationPresentation(props.session))
const showOcrWorkbench = computed(() => shouldShowAgentOcrWorkbench(props.session, props.inputVideo))

function sessionStatusLabel(status) {
  const labels = {
    running: '运行中',
    waiting: '等待审核/确认',
    done: '完成',
    failed: '失败',
    cancelled: '已中断',
  }
  return labels[status] || status || '未知'
}

function sessionGlossaryActionLabel(item) {
  return item?.status === 'done' ? '查看 Glossary' : '审核 Glossary'
}

function itemLabel(item) {
  return taskDisplayTitle(item)
}

function reuseLabel(item) {
  const matchedBy = item.matched_by === 'url' ? '标准链接匹配' : '标题兼容匹配'
  return `${matchedBy} · ${item.job_id || '历史任务'}`
}

const agentPlan = computed(() => props.session?.result?.agent_plan || null)
const candidateSubtitles = computed(() => agentPlan.value?.candidate_subtitles || props.session?.question?.candidate_subtitles || [])
const detectedLanguage = computed(() => {
  const result = props.session?.result || {}
  if (!result.detected_source_language) return ''
  const confidence = result.detected_source_language_confidence
  if (confidence === undefined || confidence === null || confidence === '') return result.detected_source_language
  return `${result.detected_source_language} · ${(Number(confidence) * 100).toFixed(0)}%`
})

const routeLabel = computed(() => {
  const route = agentPlan.value?.route || ''
  return formatRouteLabel(route)
})

const steps = computed(() => buildAgentFlowSteps(props.session?.phase || 'created', props.session?.status || ''))

const deliverySubtitleLabel = computed(() => targetSubtitleLabel(sessionTargetLanguage(props.session)))
const resultItems = computed(() => {
  const result = props.session?.result || {}
  return [
    ['源字幕', result.source_srt],
    ['独立原位 ASS', result.inplace_ass],
    ['Glossary', result.glossary_path],
    [deliverySubtitleLabel.value, result.translated_srt],
    ['视频', result.input_video],
    ['BCC 字幕', result.translated_bcc],
    ['视频目录译文副本', result.translated_sidecar],
    ['视频目录原文副本', result.source_sidecar],
    ['视频目录 BCC 副本', result.bcc_sidecar],
    ['封面', result.thumbnail_path],
    ['标准链接', result.normalized_url],
  ]
    .filter(([, value]) => value)
    .map(([label, value]) => ({ label, value }))
})

const currentJobLabel = computed(() => {
  const result = props.session?.result || {}
  if (!result.current_job_name) return ''
  return `${result.current_job_name} · ${result.current_job_status || 'running'}`
})

const currentJobLogs = computed(() => props.session?.result?.current_job_logs || [])
const sessionLogs = computed(() => props.session?.logs || ['等待任务启动'])
</script>
