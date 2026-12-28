"""Automatic local tags from file credits and sampled stereo audio."""
import json
import math
from pathlib import Path
import re
import subprocess
import threading
import unicodedata

import numpy as np

import music


DIMENSIONS = ('曲风', '时期', '体裁', '时长', '作者', '歌手', '演奏者', '乐器', '语言',
              '专辑', '系列', '调性', '版本', '情绪', '音色', '强弱', '动态', '节奏',
              '速度', '声场', '频段分布', '自定义')
DATA = Path(__file__).resolve().parent.parent / 'data'
FILE = DATA / 'cluster-tags.json'
CACHE = DATA / 'cluster-analysis.json'
_LOCK = threading.RLock()
_VERSION = 2


def _items(value):
    if isinstance(value, str):
        value = re.split(r'[;；、，\n]+', value)
    if not isinstance(value, (list, tuple)):
        return []
    return list(dict.fromkeys(s.strip() for s in value if isinstance(s, str) and s.strip()))


def _read(path, strict=False):
    try:
        obj = json.loads(path.read_text('utf-8'))
        if not isinstance(obj, dict):
            raise ValueError()
        if strict and not all(isinstance(entry, dict) for entry in obj.values()):
            raise ValueError()
        return obj
    except FileNotFoundError:
        return {}
    except (OSError, ValueError) as exc:
        if strict:
            raise ValueError('无法读取原有标签，已保留原文件。请检查 cluster-tags.json。') from exc
        return {}


def _write(path, obj):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix('.new')
    tmp.write_text(json.dumps(obj, ensure_ascii=False, indent=2), encoding='utf-8')
    tmp.replace(path)


def save_tags(track_id, manual, confirmed=None):
    """An omitted field uses automatic tags. An empty list explicitly hides one."""
    if not isinstance(track_id, str) or not track_id or not isinstance(manual, dict):
        raise ValueError('歌曲或标签无效。')
    if any(k not in DIMENSIONS or not isinstance(v, (str, list, tuple))
           for k, v in manual.items()):
        raise ValueError('标签维度或内容无效。')
    cleaned = {k: _items(v) for k, v in manual.items()}
    with _LOCK:
        tags = _read(FILE, strict=True)
        if cleaned or confirmed is not None:
            tags[track_id] = dict(cleaned, _confirmed=bool(cleaned) if confirmed is None else bool(confirmed))
        else:
            tags.pop(track_id, None)
        try:
            _write(FILE, tags)
        except OSError as exc:
            raise ValueError('无法保存标签，请检查 data 文件夹的写入权限和磁盘空间。') from exc
    return cleaned


def confirm_automatic(track_ids):
    """Accept suggestions together. Keep per-song edits and auto fields distinct."""
    with _LOCK:
        tags = _read(FILE, strict=True)
        for uid in track_ids:
            tags.setdefault(uid, {})['_confirmed'] = True
        try:
            _write(FILE, tags)
        except OSError as exc:
            raise ValueError('无法保存分类，请检查本地数据目录。') from exc


def unique_labels(values):
    result = {}
    for value in values:
        if not isinstance(value, str): continue
        text = ' '.join(value.split())
        key = unicodedata.normalize('NFKC',text).casefold()
        if key: result.setdefault(key,text)
    return list(result.values())


def suggestions_for(tags):
    # Credits can suggest words, but their source field never enters the model.
    items = []
    for key in ('作者','歌手','演奏者','乐器','体裁','系列','曲风','时期','专辑',
                '调性','语言','版本','情绪','自定义'):
        for text in tags.get(key,[]):
            if text in ('古典','角色歌曲'): continue
            items.append({'冬馬かずさ（冬马和纱）':'冬马和纱','拉赫':'拉赫玛尼诺夫'}.get(text,text))
    return unique_labels(items)


def save_labels(uid, labels, confirmed):
    """User-edited tags are a flat set and survive future background analysis."""
    if not uid or not isinstance(labels,(tuple,list)): raise ValueError('标签无效。')
    with _LOCK:
        tags = _read(FILE, strict=True)
        tags[uid] = dict(labels=unique_labels(labels),_confirmed=bool(confirmed))
        try:
            _write(FILE,tags)
        except OSError as exc:
            raise ValueError('标签未保存，请检查本地数据目录。') from exc


_FORMS = {
    '协奏曲': r'协奏曲|\bconcerto\b', '交响曲': r'交响曲|\bsymphony\b',
    '奏鸣曲': r'奏鸣曲|\bsonata\b', '组曲': r'组曲|\bsuite\b',
    '夜曲': r'夜曲|\bnocturne\b', '圆舞曲': r'圆舞曲|华尔兹|\bwaltz\b',
    '练习曲': r'练习曲|\b[ée]tude\b', '变奏曲': r'变奏曲|\bvariations\b',
    '前奏曲': r'前奏曲|\bprelude\b', '赋格': r'赋格|\bfugue\b',
    '四重奏': r'四重奏|\bquartet\b', '歌剧': r'歌剧|\bopera\b',
}
_INSTRUMENTS = {
    '钢琴': r'钢琴|ピアノ|\bpiano\b', '小提琴': r'小提琴|ヴァイオリン|\bviolin\b',
    '中提琴': r'中提琴|\bviola\b', '大提琴': r'(?<!低音)大提琴|\bcello\b',
    '吉他': r'吉他|ギター|\bguitar\b', '长笛': r'长笛|\bflute\b',
    '单簧管': r'单簧管|黑管|\bclarinet\b', '双簧管': r'双簧管|\boboe\b',
    '管风琴': r'管风琴|\borgan\b', '萨克斯': r'萨克斯|\bsaxophone\b',
    '二胡': '二胡', '古筝': '古筝', '古琴': '古琴', '琵琶': '琵琶',
}
_STYLES = {
    '古典': r'古典乐|古典音乐|\bclassical\b', '爵士': r'爵士|\bjazz\b',
    '摇滚': r'摇滚|\brock\b', '民谣': r'民谣|\bfolk\b',
    '流行': r'流行乐|\bpop\b', '电子': r'电子乐|\bedm\b|\belectronic\b',
    '原声': r'原声带|原声音乐|\b(?:soundtrack|ost)\b',
    '说唱': r'说唱|\b(?:hip[ -]?hop|rap)\b',
}
_LANG = {'zho':'中文', 'chi':'中文', 'zh':'中文', 'cmn':'普通话', 'yue':'粤语',
         'en':'英语', 'eng':'英语', 'ja':'日语', 'jpn':'日语', 'ko':'韩语',
         'kor':'韩语', 'fr':'法语', 'fra':'法语', 'fre':'法语', 'ger':'德语',
         'deu':'德语', 'de':'德语', 'ru':'俄语', 'rus':'俄语', 'ita':'意大利语',
         'it':'意大利语', 'es':'西班牙语', 'spa':'西班牙语'}


def _matches(rules, text):
    return [k for k, pattern in rules.items() if re.search(pattern, text, re.I)]


def _duration(seconds):
    if seconds<=0:
        return []
    for limit, name in [(2, '不到 2 分钟'), (4, '2–4 分钟'), (6, '4–6 分钟'),
                        (10, '6–10 分钟'), (20, '10–20 分钟')]:
        if seconds < limit * 60:
            return [name]
    return ['20 分钟以上']


_COMPOSERS = {
    '巴赫': r'(?<!芬)巴[赫哈]|(?<![a-z])bach(?![a-z])',
    '海顿': r'海[顿頓]|(?<![a-z])haydn(?![a-z])',
    '莫扎特': r'莫[扎札]特|(?<![a-z])mozart(?![a-z])',
    '贝多芬': r'[贝貝]多芬|(?<![a-z])beethoven(?![a-z])',
    '拉赫玛尼诺夫': r'拉赫[玛瑪马馬]尼[诺諾]夫|拉赫(?=\s*第)|\brachmanino(?:v|ff)\b',
    '西贝柳斯': r'西[贝貝]柳斯|\bsibelius\b',
    '普罗科菲耶夫': r'普[罗羅][科柯]菲[耶也]夫|(?<![a-z])prokofie(?:v|ff)(?![a-z])',
    '斯卡拉蒂': r'斯卡拉蒂|\bscarlatti\b',
    '肖邦': r'肖邦|萧邦|\bchopin\b',
    '舒伯特': r'舒伯特|\bschubert\b',
    '维瓦尔第': r'[维維]瓦[尔爾]第|\bvivaldi\b',
    '亨德尔': r'亨德[尔爾]|\bh(?:a|ä|ae)ndel\b',
    '勃拉姆斯': r'勃拉姆[斯士]|\bbrahms\b',
    '德彪西': r'德彪西|\bdebussy\b',
    '柴可夫斯基': r'柴[可科]夫斯基|\btchaikovsky\b',
    '门德尔松': r'[门門]德[尔爾]松|\bmendelssohn\b',
    '德沃夏克': r'德沃夏克|\bdvo[rř][aá]k\b',
    '肖斯塔科维奇': r'[肖萧]斯塔科[维維]奇|\bshostakovich\b',
}
_OTHER_BACH=re.compile(r'\b(?:c\.?\s*p\.?\s*e|j\.?\s*c|w\.?\s*f)\.?\s*bach|'
                       r'philipp|christian|friedemann|p\.?\s*d\.?\s*q\.?\s*bach|'
                       r'克里斯蒂安|菲利普|弗里德曼|小巴赫|巴赫家族|巴赫之子',re.I)
_OTHER_HAYDN=re.compile(r'\b(?:m\.?|michael)\s*haydn|米夏埃尔|迈克尔|邁克爾',re.I)
_OTHER_MOZART = re.compile(r'leopold|\bl\.\s*mozart|franz\s+xaver|maria\s+anna|利奥波德|利奧波德|莱奥波德|列奥波德|莫[札扎]特[之的]?父亲',re.I)
_CATALOG = re.compile(r'(?<![a-z0-9])(kv\.?|k\.)\s*[1-9]\d{0,2}[a-z]?(?![a-z0-9])',re.I)
_COLLECTION = re.compile(r'合集|合辑|精选集|串烧|集锦|选集|混剪|medley|compilation',re.I)


def _credited_name(value):
    """Normalize unambiguous credits, preserving unrelated names and co-credits."""
    name = unicodedata.normalize('NFKC',value).strip()
    if re.fullmatch(r'(?:沃尔夫冈(?:·阿[马玛]德[乌伍]斯)?·?)?莫[扎札]特|'
                    r'(?:wolfgang\s+amadeus\s+|w\.?\s*a\.?\s*)?mozart'
                    r'(?:,\s*(?:wolfgang\s+amadeus|w\.?\s*a\.?))?',name,re.I):
        return '莫扎特'
    if re.fullmatch(r'(?:路德维希·?范·?)?[贝貝]多芬|'
                    r'(?:(?:ludwig|l\.?)\s*(?:van|v\.?)\s*)?beethoven'
                    r'(?:,\s*ludwig\s+van)?',name,re.I):
        return '贝多芬'
    if name=='拉赫': return '拉赫玛尼诺夫'
    if re.fullmatch(r'(?:johann\s+sebastian|j\.?\s*s\.?)\s+bach|bach,\s*johann\s+sebastian|约翰·塞巴斯蒂安·巴赫',name,re.I):
        return '巴赫'
    if re.fullmatch(r'(?:(?:franz\s+)?joseph|(?:f\.?\s*)?j\.?)\s+haydn|haydn,\s*(?:franz\s+)?joseph|(?:弗朗茨·)?约瑟夫·海顿',name,re.I):
        return '海顿'
    if re.fullmatch(r'serge[iy]\s+prokofie(?:v|ff)|prokofie(?:v|ff),\s*serge[iy]',name,re.I):
        return '普罗科菲耶夫'
    return next((k for k,v in _COMPOSERS.items() if re.fullmatch(v,name,re.I)),value)


def _attribution(credits, sources, classical):
    if credits:
        return unique_labels([_credited_name(v) for v in credits]),'文件作曲字段'
    for source,text in sources:
        match = re.search(r'(?:^|[\s（(【\[|｜,，；;])(?:作曲(?:者)?|词曲|composer)\s*[:：]\s*'
                          r'([^\[\]【】（）()｜|,，；;]{1,64})',text,re.I)
        if match:
            names = re.split(r'\s+(?=\S+[:：]|\-\s)',match[1],maxsplit=1)[0]
            return unique_labels([_credited_name(v) for v in _items(names)]),source
    for source,text in sources:
        names = _matches(_COMPOSERS,text)
        if (len(names)>1 or ('莫扎特' in names and _OTHER_MOZART.search(text))
                or ('巴赫' in names and _OTHER_BACH.search(text))
                or ('海顿' in names and _OTHER_HAYDN.search(text))):
            return [],'未知'
        if names and (classical or _CATALOG.search(text) or re.search(
                r'(?:莫[扎札]特|[贝貝]多芬|巴赫|海[顿頓]|mozart|beethoven|bach|haydn|prokofiev)\s*[：:–—-]|'
                r'(?<![a-z])(?:WoO|Op\.?)\s*\d',text,re.I)):
            return names,source
    if not classical: return [],'未知'
    # Opus numbers and WoO aren't unique. Bare K. is also used by other
    # catalogues, so accept it only with clear orchestral/chamber context.
    text = ' '.join(s for _,s in sources)
    if not re.search(r'\b(?:BWV|WoO|Hob|Op)\b|作品号|斯卡拉蒂|巴赫|海顿|海頓|维瓦尔第|\b(?:bach|haydn|vivaldi)\b',text,re.I):
        for m in _CATALOG.finditer(text):
            if m[1].lower().startswith('kv') or re.search(
                    r'协奏曲|交响曲|四重奏|小夜曲|安魂曲|\b(?:concerto|symphony|quartet|serenade|requiem)\b',text,re.I):
                return ['莫扎特'],'目录号 '+m[0]
    return [],'未知'


def _metadata(track, fields, duration):
    title = track.get('title') or ''
    filename = Path(track.get('filename') or '')
    name = re.split(r'\[(?:BV\w{10}|av\d+)', filename.stem or title, flags=re.I)[0]
    sources = [('文件标题',title),('文件标题',name)]
    sources = [(k,v) for k,v in sources if v]
    text = ' '.join(v for _,v in sources)
    full = name
    tags = {k: [] for k in DIMENSIONS}
    raw = track.get('tags')
    data = {str(k).casefold(): v for k,v in (raw.items() if isinstance(raw,dict) else ())}
    data.update({str(k).casefold():v for k,v in fields.items()})

    def take(*keys):
        return list(dict.fromkeys(v for k in keys for v in _items(data.get(k))))

    def credit(names):
        # Restrict filename credits to explicit labels and bounded spans.
        m = re.search(r'(?:^|[\s（(【\[|｜,，；;])(?:'+names+r')\s*[:：]\s*'
                      r'([^\[\]【】（）()｜|,，；;]{1,64})(?=$|[\[\]【】（）()｜|,，；;])', full)
        if not m:
            return []
        people = re.split(r'\s+(?=\S+[:：])', m[1], maxsplit=1)[0]
        return _items(people)

    tags['时长'] = _duration(duration)
    tags['专辑'] = take('album') or _items(track.get('album'))
    tags['情绪'] = take('mood')
    tags['乐器'] = take('instrument') or _matches(_INSTRUMENTS, text)
    tags['调性'] = take('initial_key','initialkey','key')
    for value in take('bpm','tbpm','tempo'):
        match = re.fullmatch(r'(\d+(?:\.\d+)?)\s*(?:bpm)?',value,re.I)
        if match and 20<=float(match[1])<=400:
            tags['速度'] = [f'{float(match[1]):g} BPM']
            break
    if not tags['调性']:
        key = re.search(r'([升降]?[A-Ga-g][#♯♭b]?)\s*([大小])调', text)
        if key:
            tags['调性'] = [re.sub('[a-g]',lambda m:m[0].upper(),key[1],count=1) + key[2] + '调']
    tags['时期'] = take('period','era')
    if not tags['时期']:
        period = re.search(r'巴洛克|古典主义|浪漫主义|印象主义|\d{2}世纪|\d{4}年代', text)
        if period:
            tags['时期'] = [period[0]]
        else:
            years = take('originaldate','originalyear','date','year')
            if years:
                m = re.match(r'([12]\d{3})(?!\d)', years[0])
                if m:
                    tags['时期'] = [str(int(m[0]) // 10 * 10) + '年代']

    forms = _matches(_FORMS, text)
    tags['体裁'] = take('form') or forms
    genres = take('genre','style')
    classical = (any(form in ('协奏曲','交响曲','奏鸣曲','练习曲','赋格','四重奏') for form in tags['体裁'])
                 or bool(re.search(r'古典|小夜曲|安魂曲|弦乐|交响乐|无伴奏|平均律|大提琴组曲|独奏|'
                                   r'(?<![a-z])(?:BWV\s*\d|Hob\.\s*[IVX])|\b(?:classical|serenade|requiem|partita|fugue)\b',
                                   text+' '+' '.join(genres),re.I)))
    if _COLLECTION.search(full) or len(_matches(_COMPOSERS,full))>1:
        # Titles for an entire concert may contain unrelated composers.
        sources = []
    tags['作者'],composer_source = _attribution(take('composer'),sources,classical)
    tags['曲风'] = genres or _matches(_STYLES, text) or (['古典'] if classical else [])
    tags['版本'] = take('version') or _matches({
        '现场': r'现场版|音乐会|演唱会|\blive\b', '翻唱': r'翻唱|\bcover\b',
        '混音': r'混音版|\bremix\b', '伴奏': r'伴奏|\boff vocal\b',
        '器乐版': r'纯音乐|器乐版|\binstrumental\b',
    }, text)
    tags['系列'] = take('series','show')
    cv = re.search(r'[(（]\s*CV\s*[:：]\s*([^()（）]+)[)）]', full, re.I)
    if cv and not tags['系列']:
        series = re.match(r'\s*[(（]([^()（）]+)[)）]', full[cv.end():])
        if series:
            tags['系列'] = [series[1].strip()]
    tags['歌手'] = take('singer','vocalist') or credit('歌手|演唱|主唱|原唱')
    tags['演奏者'] = take('performer','conductor') or credit('演奏|独奏')
    artist = take('artist') or _items(track.get('artist'))
    def eligible_artist(v):
        return _credited_name(v) not in tags['作者']+tags['歌手']+list(_COMPOSERS)
    artist = [v for v in artist if eligible_artist(v)]
    if not cv and (classical or forms or tags['演奏者'] or tags['乐器'] or re.search(
            r'独奏|演奏|器乐|纯音乐|\b(?:solo|instrumental)\b',text,re.I)):
        if not tags['演奏者']:
            musicians = [s.strip() for a in artist for s in re.split(r'\s+[-–—&]\s+', a)]
            tags['演奏者'] = [re.sub(r'\s*(?:演奏|指挥)?【(?:Hi-Res|无损|高音质)】$|\s+演奏$','',s,flags=re.I)
                              for s in musicians if s and eligible_artist(s)]
    elif artist or cv:
        if not tags['歌手']:
            tags['歌手'] = artist or [cv[1].strip()]
        if not tags['体裁'] and cv:
            tags['体裁'] = ['角色歌曲']
    for lang in take('language','lang'):
        code = lang.lower().split('-')[0]
        if code not in ('und','zxx','mul','mis','unknown'):
            tags['语言'].append(_LANG.get(code, lang))
    if not tags['语言']:
        m = re.search(r'(日语|英语|国语|粤语|普通话|日文|中文|韩语|法语)(?:版|演唱)', text)
        if m:
            tags['语言'] = ['日语' if m[1]=='日文' else m[1]]
    return tags,composer_source


def _source(track):
    info = music._sources.get(track.get('src'))
    if not info or info[2] != track['id']:
        return None
    path, sig, _ = info
    if track.get('path') and Path(track['path']) != path:
        return None
    return path, sig


def _valid(entry, source):
    return (source and isinstance(entry, dict) and entry.get('v')==_VERSION
            and entry.get('signature')==list(source[1])
            and isinstance(entry.get('fields'), dict) and isinstance(entry.get('features'), dict))


def _feature_tags(features):
    def grade(key, a, b, labels):
        x = features[key]
        return [labels[0 if x < a else 1 if x < b else 2]]
    bands = [features[key]*1000 for key in ('bass','mid','high')]
    rounded = [round(x) for x in bands]
    rounded[rounded.index(max(rounded))] += 1000-sum(rounded)
    distribution = '  '.join(f'{name} {v/10:g}%' for name,v in zip(('低频','中频','高频'),rounded))
    result = dict(音色=grade('brightness',.40,.65,('偏暗','均衡','明亮')),
                  强弱=grade('level',.44,.73,('录音偏轻','录音强度适中','录音偏响')),
                  动态=grade('dynamics',.30,.58,('动态平稳','起伏适中','强弱分明')),
                  节奏=grade('activity',.32,.65,('重音稀疏','重音适中','重音密集')),
                  声场=grade('width',.31,.49,('声像集中','立体声适中','声场较宽')),
                  频段分布=[distribution])
    if 'tempo' in features:
        result['速度'] = [f'约 {round(features["tempo"]*200.)} BPM']
    elif 'periodicity' in features:
        result['速度'] = ['未检出稳定拍速']
    return result


def get_records(tracks):
    """Cheap first pass for immediate layout. No media subprocesses here."""
    with _LOCK:
        overrides = _read(FILE)
        cache = _read(CACHE)
    records = []
    for t in tracks:
        uid = t['id']
        duration = float(t.get('duration') or 0)
        entry = cache.get(uid)
        source = _source(t)
        if not _valid(entry, source):
            entry = {}
        auto,composer_source = _metadata(t,entry.get('fields',{}),duration)
        features = entry.get('features', {})
        if features:
            try:
                for key, values in _feature_tags(features).items():
                    if not auto[key]:
                        auto[key] = values
            except (KeyError, TypeError, ValueError):
                features = {}
        row = overrides.get(uid, {})
        manual = {k:_items(row[k]) for k in DIMENSIONS if isinstance(row,dict) and k in row}
        confirmed = row.get('_confirmed',bool(manual)) is True if isinstance(row,dict) else False
        suggestions = suggestions_for({**auto,**manual})
        saved = row.get('labels') if isinstance(row,dict) else None
        labels = unique_labels(saved) if isinstance(saved,list) else list(suggestions)
        records.append(dict(id=uid, title=t.get('title') or t.get('filename') or uid,
                            labels=labels, suggestions=suggestions,
                            confirmed=confirmed, composer_source='手动填写' if '作者' in manual else composer_source,
                            duration=duration, tags={**auto, **manual},
                            features=features, auto=auto, manual=manual))
    return records


def _probe(path):
    keys = ('genre,style,composer,performer,conductor,writer,songwriter,lyricist,author,'
            'singer,vocalist,language,lang,artist,album,date,year,originaldate,originalyear,'
            'era,period,form,version,series,show,instrument,mood,key,initial_key,initialkey,bpm,tbpm,tempo')
    raw = music._run('ffprobe', ['-select_streams','a:0','-show_entries',
                      f'stream_tags={keys}:format_tags={keys}','-of','json',str(path)], 8)
    data = json.loads(raw)
    return {k.lower():v.strip()[:512] for section in [*data.get('streams',[]),data.get('format',{})]
            for k,v in section.get('tags',{}).items() if isinstance(v,str) and v.strip()}


def _clips(path,duration):
    """Decode 30 s at most into RAM, seeking directly to three different passages."""
    multi = duration>=40.
    starts = [duration*x-5. for x in (.22,.5,.78)] if multi else [max(0.,duration*.5-15.)]
    args = ['-nostdin']
    for i,start in enumerate(starts):
        if i:
            args.extend(music.INPUT)   # _run restricts the first input to local files.
        args.extend(['-ss',str(start),'-t','10' if multi else '30','-threads','1','-i',str(path)])
    if multi:
        args.extend(['-filter_complex_threads','1','-filter_complex',
                     '[0:a:0][1:a:0][2:a:0]concat=n=3:v=0:a=1[a]','-map','[a]'])
    else:
        args.extend(['-map','0:a:0'])
    args.extend(['-vn','-sn','-dn','-ar','16000','-ac','2','-t','30','-f','s16le','pipe:1'])
    raw = music._run('ffmpeg', args, 14)
    pcm = np.frombuffer(raw,dtype='<i2').reshape(-1,2).astype(np.float32)/32768.
    return [pcm[i:i+160000] for i in range(0,len(pcm),160000)]


def _timing(flux):
    """Look for a repeated pulse at 55–188 BPM, rejecting weak periodic evidence."""
    centered = np.maximum(0.,flux-np.convolve(flux,np.ones(19)/19,mode='same'))
    centered -= centered.mean()
    corr = np.correlate(centered,centered,'full')[len(centered)-1:]
    if corr[0]<1e-6:
        return 0.,0.
    corr /= corr[0]
    lags = np.arange(16,56)
    score = corr[lags]+.48*np.maximum(corr[lags*2],0.)+.24*np.maximum(corr[lags*3],0.)
    # A broad preference for moderate tempi resolves common half/double ties.
    score *= np.exp(-.34*np.log2(lags/28.)**2)
    lag = lags[np.argmax(score)]
    left,center,right = corr[lag-1:lag+2]
    offset = .5*(right-left)/max(1e-8,2.*center-left-right)
    return max(0.,float(score.max())),3000./(lag+np.clip(offset,-.5,.5))


def _audio_features(path, duration):
    """Use stereo power, not a mono sum which can lose out-of-phase detail."""
    hz = np.arange(2,513)*(16000./1024)
    window = np.hanning(1024)
    levels, pulses = [], []
    power = np.zeros(len(hz))
    broad = np.zeros(len(hz))
    total = side = 0.
    accents = frames = 0
    for clip in _clips(path,duration):
        if len(clip)<16000:
            continue
        windows = np.lib.stride_tricks.sliding_window_view(clip,1024,axis=0)[::320]
        db = 10.*np.log10(np.maximum(np.mean(windows**2,axis=(1,2)),1e-12))
        audible = db>-70.
        if audible.sum()<30:
            continue
        levels.append(db[audible])
        total += float(np.sum(clip**2))
        side += float(np.sum((clip[:,0]-clip[:,1])**2))*.5
        spec = np.abs(np.fft.rfft(windows*window,axis=2))[:,:,2:]
        energy = (spec**2).sum(axis=1)
        power += energy[audible].sum(axis=0)
        mag = np.sqrt(energy)
        broad += mag[audible].sum(axis=0)
        # No flux across a gap between excerpts. Count each onset once.
        flux = np.maximum(np.diff(mag,axis=0),0.).sum(axis=1)
        flux /= np.maximum(1e-6,mag[1:].sum(axis=1))
        flux[~audible[1:]] = 0.
        floor = np.convolve(flux,np.ones(19)/19,mode='same')
        last = -5
        for i in np.nonzero((flux>floor+.095) & (flux>.21))[0]:
            if i-last>=5:
                accents+=1
                last=i
        frames+=len(db)
        if len(flux)>=290:
            pulses.append(_timing(flux))
    if not levels or power.sum()<=1e-10:
        return {}
    low,level,top = np.percentile(np.concatenate(levels), [10,50,90])
    centroid = (hz*broad).sum()/broad.sum()
    power /= power.sum()
    bass,high = power[hz<180].sum(),power[hz>=2200].sum()
    values = dict(brightness=(math.log2(max(1.,centroid))-8.4)/3.8, bass=bass,
                  mid=1.-bass-high, high=high, width=math.sqrt(side/total),
                  activity=accents/(frames*.02*5.), dynamics=(top-low)/20.,level=(level+45.)/36.)
    if pulses:
        values['periodicity'] = np.mean([q for q,_ in pulses])
        reliable = [(q,bpm) for q,bpm in pulses if q>.22]
        if reliable:
            strongest = max(reliable)[1]
            consistent = [bpm for _,bpm in reliable if abs(bpm/strongest-1)<.055]
            if len(consistent)>len(pulses)/2:
                values['tempo'] = np.median(consistent)/200.
    return {k:round(min(1.,max(0.,float(v))),5) for k,v in values.items()}


def analyze(tracks, cancelled=None):
    """Run in a worker after get_records. Cache keyed by file size and mtime."""
    tracks = list(tracks)
    with _LOCK:
        cache = _read(CACHE)
    changed = {}
    for t in tracks:
        if cancelled and cancelled():
            break
        uid = t['id']
        source = _source(t)
        if not source or _valid(cache.get(uid),source):
            continue
        path, sig = source
        try:
            if not music._valid(path,sig):
                continue
            fields = _probe(path)
            if cancelled and cancelled():
                break
            features = _audio_features(path, float(t.get('duration') or 0))
            if not music._valid(path,sig):
                continue
        except (ValueError,IndexError,OSError,subprocess.SubprocessError):
            continue
        changed[uid] = dict(v=_VERSION, signature=list(sig), fields=fields, features=features)
    if changed:
        with _LOCK:
            cache = _read(CACHE)
            cache.update(changed)
            _write(CACHE,cache)
    return get_records(tracks)
