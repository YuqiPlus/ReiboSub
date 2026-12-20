"""Control-action labels are not subtitle translations or approval evidence."""

ACTION_LABELS=frozenset({'删除该条','删除这条字幕','作为噪声删除该条','保留现有译文','保留当前译文','保留原文'})


def source_question_key(state, question):
    source_id = question.get('source_id') or state.get('selected')
    sources = state.get('sources', {})
    if not source_id and len(sources) == 1:
        source_id = next(iter(sources))
    if source_id is not None and not isinstance(source_id, str):
        return None
    cue_id = question.get('cue_id')
    if type(cue_id) is int:
        return ('cue', source_id, cue_id)
    message = question.get('message', '')
    return ('message', ''.join(message.split()).casefold()) if isinstance(message, str) and message.strip() else None


def answered_sources(state):
    """Recover the question/answer pairing even for sessions saved before this fix."""
    events = state.get('events', [])
    replies = [e for e in events if e.get('tool') == 'user_input' and e.get('status') == 'received']
    clues = state.get('user_clues', [])
    # Old records omitted the answer body. Only associate a text when there
    # is a one-to-one history; the answered marker itself does not need it.
    legacy_count = sum('question_type' not in e for e in replies)
    new_clue_count = sum(e.get('has_clue') is True for e in replies)
    legacy_clues = clues if len(clues) == legacy_count + new_clue_count else None
    result = {}
    pending = None
    reply_index = 0
    for event in events:
        if event.get('tool') == 'ask_user' and event.get('status') == 'done':
            pending = event.get('args', {})
        if event.get('tool') != 'user_input' or event.get('status') != 'received':
            continue
        recorded = event.get('source_reply')
        if not recorded and 'question_type' not in event and pending and pending.get('question_type', 'source') == 'source':
            recorded = {**pending, 'clue': legacy_clues[reply_index] if legacy_clues is not None else ''}
        if recorded and (key := source_question_key(state, recorded)):
            result[key] = {**result.get(key, {}), **recorded}
        pending = None
        if 'question_type' not in event or event.get('has_clue') is True:
            reply_index += 1
    return result


def clean(question, verification=None):
    if question.get('question_type')!='translation' or not any(c in ACTION_LABELS for c in question.get('candidates',[])):
        return question
    cue_id=question.get('cue_id')
    issue=next((row for row in (verification or {}).get('issues',[]) if row.get('id')==cue_id),{})
    source=issue.get('source_quote','')
    message=f'第{cue_id}条仍无法确认原文含义。'
    if source:message+=f'当前识别原文为“{source}”。'
    message+='请播放下面的原画面或原音，补充你看到的文字、听到的内容或意思线索。已有译稿保留；不会把“删除/保留”等动作标签写进字幕，也不会自动删除原文。'
    return {**question,'message':message,'candidates':[],'candidate_details':[]}
