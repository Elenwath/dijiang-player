"""本地音乐歌单。只保存曲目 ID，文件暂时离线时也保留歌单中的位置。"""
import json
from pathlib import Path
import re
import secrets
import threading

FILE = Path(__file__).resolve().parent.parent / 'data' / 'playlists.json'
LOCK = threading.RLock()


def _ids(items):
    if not isinstance(items, list) or any(
            not isinstance(i, str) or not re.fullmatch('[0-9a-f]{24}', i) for i in items):
        raise ValueError('曲目编号无效。')
    return list(dict.fromkeys(items))


def _normalize(data):
    entries = data.get('playlists')
    if not isinstance(entries, list):
        raise ValueError('歌单格式错误。')
    result, seen, names = [], set(), set()
    for entry in entries:
        if not isinstance(entry, dict):
            raise ValueError('无效的歌单。')
        uid, name = entry.get('id'), entry.get('name')
        if not isinstance(uid, str) or not re.fullmatch('[0-9a-f]{24}', uid) or uid in seen:
            raise ValueError('歌单编号无效。')
        if not isinstance(name, str) or not 1 <= len(name.strip()) <= 60 or not name.isprintable():
            raise ValueError('请填写 1 到 60 个字符的歌单名称。')
        name = name.strip()
        if name.casefold() in names:
            raise ValueError('已有同名歌单，请换个名称。')
        seen.add(uid)
        names.add(name.casefold())
        result.append(dict(id=uid, name=name, tracks=_ids(entry.get('tracks'))))
    return dict(playlists=result, favorites=_ids(data.get('favorites')))


def read():
    with LOCK:
        if not FILE.exists():
            return dict(revision='', playlists=[], favorites=[])
        try:
            data = json.loads(FILE.read_text(encoding='utf-8'))
            if not isinstance(data, dict) or not isinstance(data.get('revision'), str):
                raise ValueError()
            return dict(revision=data['revision'], **_normalize(data))
        except (OSError, ValueError):
            raise ValueError('歌单文件读取失败，原文件已保留。请检查 data 下的 playlists.json。')


def write(data):
    with LOCK:
        if data.get('revision') != read()['revision']:
            raise ValueError('其他窗口已更新歌单，请刷新后重新编辑。')
        state = dict(revision=secrets.token_hex(12), **_normalize(data))
        tmp = FILE.with_suffix('.new')
        try:
            tmp.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding='utf-8')
            tmp.replace(FILE)
        except OSError:
            raise ValueError('歌单无法保存，请检查 data 目录的可用空间和写入权限。')
        return state
