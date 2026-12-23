import test from 'node:test'
import assert from 'node:assert/strict'
import { currentLocalReview, autonomousDraftMessage, publicAgentDecision, friendlyAgentText, evidenceRefLabel, subtitleSourceLabel } from './autonomousPresentation.js'

test('source label distinguishes screen extraction from audio and external captions', () => {
  assert.match(subtitleSourceLabel({extraction_preference:'screen', source_kind:'ocr', source_pipeline:'hybrid23'}), /不补口语/)
  assert.match(subtitleSourceLabel({extraction_preference:'speech'}), /只识别原声/)
  for (const [source_pipeline, pattern] of [['ocr4', /OCR 4\.0/], ['anchor_ko', /韩语人工/], ['anchor_en', /英语人工/]]) {
    assert.match(subtitleSourceLabel({ source_kind: 'ocr', source_pipeline }), pattern)
  }
  assert.match(friendlyAgentText('check_dialogue anchor_ocr ocr4'), /画面与语音.*人工字幕轴.*OCR 4\.0/)
  assert.match(friendlyAgentText('hybrid23'), /Hybrid 2\.3/)
  assert.match(subtitleSourceLabel({ source_kind: 'ocr', source_pipeline: 'hybrid23' }), /Hybrid 2\.3/)
  assert.match(subtitleSourceLabel({ screen_source_assessment: { enabled: true, status: 'present' },
    dialogue_check: { route: 'hybrid23' } }), /不完全对应.*Hybrid 2\.3/)
  assert.match(subtitleSourceLabel({ source_kind: 'ocr' }), /画面内嵌字幕/)
  assert.match(subtitleSourceLabel({ source_kind: 'asr' }), /语音识别/)
  assert.match(subtitleSourceLabel({ source_kind: 'asr', source_pipeline: 'asr310' }), /ASR 3\.10/)
  assert.match(subtitleSourceLabel({ source_kind: 'asr' }), /ASR 2\.2/)
  assert.match(subtitleSourceLabel({ source_kind: 'captions' }), /外挂字幕/)
  assert.equal(subtitleSourceLabel({ source_kind: 'captions', source_pipeline: 'manual_ko' }), '原文来源：韩语人工字幕')
  assert.match(subtitleSourceLabel({ source_kind: 'captions', source_pipeline: 'manual_ko', english_reference_count: 42 }), /韩语人工字幕.*英文人工字幕参考/)
  assert.match(subtitleSourceLabel({ screen_source_assessment: { enabled: true, status: 'present' } }), /对白字幕和独立配字需区分/)
  assert.match(subtitleSourceLabel({ screen_source_assessment: { enabled: true, status: 'present', screen_text_role: 'dialogue' } }), /内嵌对白.*优先用 OCR/)
  const voiceFirst = { enabled: true, status: 'present', screen_text_role: 'supplementary_only', primary_source_required: 'voice_with_screen_supplement' }
  assert.match(subtitleSourceLabel({ screen_source_assessment: voiceFirst }), /对白用本地语音识别/)
  assert.match(subtitleSourceLabel({ screen_source_assessment: voiceFirst, source_kind: 'asr' }), /未核实的配字未写入/)
  assert.match(subtitleSourceLabel({ screen_source_assessment: voiceFirst, source_kind: 'mixed' }), /已核实的画面配字/)
  assert.equal(subtitleSourceLabel({ screen_source_assessment: { enabled: true, status: 'unknown' } }), '')
  assert.match(subtitleSourceLabel({ delivery_mode: 'existing_target_subtitle', source_kind: 'ocr' }), /现成中文字幕/)
})

test('old review is not shown against a newer downloaded translation', () => {
  assert.equal(currentLocalReview({translated_srt:'zh_2.srt',local_translation_review:{translated_srt:'local_1.srt'}}), null)
  assert.equal(currentLocalReview({local_translation_review_current:false,local_translation_review:{translated_srt:'zh_2.srt'},translated_srt:'zh_2.srt'}), null)
})
test('verified current review remains visible after materialized delivery', () => {
  const review={translated_srt:'work/local.srt'}
  assert.equal(currentLocalReview({translated_srt:'delivery.srt',local_translation_review:review,local_translation_review_current:true}),review)
})
test('failed task is not presented as waiting for detection', () => {
  assert.match(autonomousDraftMessage({status:'failed'}),/最终检查尚未完成/)
  assert.match(autonomousDraftMessage({status:'running'}),/不重翻整片/)
  assert.match(autonomousDraftMessage({status:'done',result:{}}),/抽查/)
})

test('goal-driven decision shows evidence and revisable plan, not a fixed stage rail', () => {
  assert.equal(publicAgentDecision({}), null)
  assert.equal(publicAgentDecision({autonomous_controller_version:1,autonomous_decision:{summary:'legacy'}}), null)
  const decision=publicAgentDecision({autonomous_controller_version:2,autonomous_decision:{
    summary:'发现有现成中文字幕',reason:'检查正文',next_check:'确认正文和时间范围',
    plan:['判断能否直接交付'],unknowns:['是否只覆盖片头'],evidence_refs:['metadata'],
  }})
  assert.equal(decision.summary,'发现有现成中文字幕')
  assert.deepEqual(decision.plan,['判断能否直接交付'])
  assert.deepEqual(decision.unknowns,['是否只覆盖片头'])
})

test('public decisions use readable tool and evidence names', () => {
  assert.equal(friendlyAgentText('调用 deliver_target，并用 read_subtitles 查上下文'), '调用 交付现成目标字幕，并用 查看字幕上下文 查上下文')
  assert.equal(evidenceRefLabel('event:12'), '操作记录 #12')
  assert.equal(evidenceRefLabel('metadata'), '视频信息')
  assert.equal(evidenceRefLabel('source:captions_2'), '原文来源 #2')
})

test('model numeric entities become readable text without interpreting HTML', () => {
  assert.equal(friendlyAgentText('&#x5C40;部复核，&#26597;看字幕'), '局部复核，查看字幕')
  assert.equal(friendlyAgentText('&#x110000; &#xD800; &#0;'), '&#x110000; &#xD800; &#0;')
  assert.equal(friendlyAgentText('&#60;script&#62;'), '<script>')
})

test('video backfill does not claim to be rechecking or retranslating ready captions', () => {
  assert.match(autonomousDraftMessage({status:'running',phase:'autonomous_download'}),/正在保存视频素材/)
  assert.match(autonomousDraftMessage({status:'running',phase:'autonomous_download'}),/不会重新翻译/)
})
