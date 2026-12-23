"""Read-only presentation of glossary readiness, distinct from approval."""


def glossary_path(data):
    return (data.get('question',{}).get('glossary_path')
            or data.get('result',{}).get('glossary_path')
            or data.get('stages',{}).get('glossary',{}).get('glossary_path') or '')


def describe(data,file_info=None):
    result=data.get('result',{})
    phase=data.get('phase') or data.get('current_stage') or ''
    path=glossary_path(data)
    info=file_info or {}
    summary=info.get('summary') or result.get('glossary_review_summary') or {}
    status=data.get('status')
    total=summary.get('total')
    def output(state,label,message):
        return {'state':state,'label':label,'message':message,'path':path,
                'total':total,'reviewed':summary.get('reviewed')}
    if data.get('workflow_status')=='archived' or status=='archived' or result.get('task_archived'):
        return output('archived','已归档','暂不处理，不再提示审核；视频、字幕和记录均已保留，可恢复后继续。')
    translation=data.get('stages',{}).get('translate',{})
    if (result.get('requires_translation') is False or result.get('delivery_mode')=='existing_target_subtitle'
            or translation.get('requires_translation') is False or translation.get('delivery_mode')=='existing_target_subtitle'):
        return output('not_required','无需术语审核','直接采用已有目标语言字幕，没有重新翻译。')
    if phase in {'generate_glossary','prepare_glossary_candidates','glossary_running','glossary_candidates_running','glossary_rerun'}:
        if status=='failed':return output('failed','生成失败','术语或参考译文准备失败，已有文件会保留；重试后继续。')
        return output('generating','正在生成','正在整理术语和参考译文，准备完成后会打开审核。')
    if path:
        if info.get('exists') is False or info.get('error'):
            return output('missing','审核表不可用','审核表文件缺失或无法读取，不是没有术语；请检查文件或重新生成。')
        if phase in {'done','translate','glossary_reviewed','translate_running'} or (phase!='review_glossary' and result.get('translated_srt')):
            return output('approved','已审核','本轮术语表已用于翻译，文件仍可查看。')
        glossary=data.get('stages',{}).get('glossary',{})
        frozen=(result.get('translation_use_glossary') and result.get('translation_glossary_path')
                and result.get('glossary_digest'))
        if phase!='review_glossary' and (frozen or glossary.get('status')=='reviewed'):
            return output('approved','已审核','本轮术语表已确认，无需重复审核。')
        if total==0:
            return output('empty','没有待审术语','本次提取到0条术语，不是加载失败；可核对原文后确认继续。')
        count=f'{total}条术语已就绪，' if type(total)is int else '术语表已生成，'
        pending=len((result.get('caption_quality') or {}).get('unresolved_ids', []))
        note=f' {pending} 处配字证据不足，已保留原读法。' if pending else ''
        return output('ready','待审核',count+'请确认人名和固定译法；保存后才开始翻译。'+note)
    if phase=='autonomous_checkpoint' or (status=='failed' and (result.get('autonomous_internal_error') or {}).get('code')=='tool_budget_exhausted'):
        return output('not_generated','尚未生成','原文处理进度已保存。点击继续处理，完成原文检查后再生成术语表。')
    if status=='failed' or phase.endswith('_failed') or phase.endswith('_interrupted'):
        return output('failed','审核前失败','任务在生成术语表前停止，尚无审核表；修复或重试后继续。')
    if status=='cancelled':return output('not_generated','尚未生成','任务已中断，尚未生成审核表。')
    if status=='done' or phase=='done':return output('not_required','本轮未使用术语表','字幕已完成，本轮没有关联术语审核文件。')
    return output('not_generated','尚未生成','先完成原文字幕提取与检查，再生成术语表；目前不是等待你审核。')
