"""Explicit caption identities; generated translations are not source captions."""
from video_translate.video_source import caption_language


def identity(caption):
    return f'{caption["kind"]}:{caption["lang"]}'


def source_code(state):
    language=state.get('language','auto')
    return {'korean':'ko','japanese':'ja','english':'en','chinese':'zh'}.get(language,caption_language(language))


def allowed(state,caption):
    if caption.get('kind')=='manual':return True  # Other-language human captions may be useful references.
    language=caption_language(str(caption.get('lang') or '')).split('-')[0]
    source=source_code(state).split('-')[0]
    if source not in {'','auto'}:return language==source
    # Without an identified source language, only explicitly original automatic
    # tracks are safe; never choose a machine-translated language by guesswork.
    return (str(caption.get('lang','')).endswith('-orig')
            or (state.get('probe',{}).get('source_type')=='bilibili' and str(caption.get('lang','')).startswith('ai-')))


def catalog(state):
    return [{'track_id':identity(c),'language':caption_language(c['lang']),'kind':c['kind'],
             'source_language_match':caption_language(c['lang']).split('-')[0]==source_code(state).split('-')[0]}
            for c in state.get('captions',[]) if allowed(state,c)]


def resolve(state,args):
    captions=state.get('captions',[])
    if 'track_id' in args:
        if set(args)!={'track_id'} or not isinstance(args['track_id'],str):raise ValueError('请选择一个明确的字幕track_id，不要同时提交索引')
        matches=[i for i,c in enumerate(captions) if identity(c)==args['track_id']]
        if len(matches)!=1:raise ValueError('字幕track_id不在当前目录中或不唯一，请从caption_catalog选择')
        index=matches[0]
    else:
        # Compatibility with persisted pre-ID calls. New planners are never
        # offered this argument, and it gets exactly the same language guard.
        index=args.get('index')
        if set(args)!={'index'} or type(index)is not int or not 0<=index<len(captions):raise ValueError('字幕索引无效，请从caption_catalog选择明确track_id')
    caption=captions[index]
    if not allowed(state,caption):
        choices=', '.join(c['track_id'] for c in catalog(state))
        raise ValueError(f'所选字幕是{caption["lang"]}，与音源语言{source_code(state)}不一致；不能把自动翻译轨道当原文。可用track_id：{choices}')
    return index,caption
