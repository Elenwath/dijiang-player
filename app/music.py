"""扫描本地曲库，以相对路径生成稳定标识。"""
import hashlib
import json
import os
import re
import secrets
import shutil
import stat
import subprocess
import threading
from concurrent.futures import ThreadPoolExecutor
from functools import lru_cache
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MIME = {
    'm4a': 'audio/mp4', 'm4b': 'audio/mp4', 'aac': 'audio/aac',
    'mp3': 'audio/mpeg', 'mp2': 'audio/mpeg', 'flac': 'audio/flac',
    'wav': 'audio/wav', 'wave': 'audio/wav', 'opus': 'audio/ogg',
    'ogg': 'audio/ogg', 'oga': 'audio/ogg', 'weba': 'audio/webm',
    'mka': 'audio/x-matroska', 'ac3': 'audio/ac3', 'eac3': 'audio/eac3',
    'wma': 'audio/x-ms-wma', 'ape': 'audio/x-ape', 'wv': 'audio/x-wavpack',
    'aiff': 'audio/aiff', 'aif': 'audio/aiff', 'alac': 'audio/mp4',
}
# 仅解析本地音频容器，排除外部播放列表。
INPUT = ['-protocol_whitelist', 'file', '-format_whitelist',
         'mov,mp4,m4a,3gp,3g2,mj2,mp3,aac,flac,wav,ogg,matroska,webm,ac3,eac3,asf,ape,wv,aiff']
_scan_lock = threading.Lock()
_index = {}
_sources = {}


@lru_cache
def _tool(name):
    exe = name + '.exe'
    local = ROOT / "bin" / exe
    if local.is_file():
        return str(local)
    found = shutil.which(exe)
    if found:
        return found
    appdata = os.environ.get("LOCALAPPDATA")
    if appdata:
        packages = Path(appdata) / "Microsoft/WinGet/Packages"
        for pattern in ("Gyan.FFmpeg*", "yt-dlp.FFmpeg*", "BtbN.FFmpeg*"):
            binaries = sorted(packages.glob(pattern + "/**/bin/" + exe))
            if binaries:
                return str(binaries[-1])
    raise FileNotFoundError(f"无法找到 {exe}，请安装 FFmpeg 并检查 bin 目录或 PATH。")


def _run(tool, args, timeout):
    proc = subprocess.run([_tool(tool), '-v', 'error', *INPUT, *args],
                          stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                          stderr=subprocess.DEVNULL, timeout=timeout, check=True,
                          creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
    return proc.stdout


def _probe(path):
    try:
        fields = ('stream=codec_name,sample_rate,bit_rate,duration:stream_tags=title,artist,album:'
                  'format=bit_rate,duration:format_tags=title,artist,album')
        data = json.loads(_run('ffprobe', ['-select_streams', 'a:0', '-show_entries',
                                          fields, '-of', 'json', str(path)], 10))
        stream = data.get('streams', [{}])[0]
        fmt = data.get('format', {})
        tags = {k.lower(): v.strip()[:512] for section in (stream, fmt)
                for k, v in section.get('tags', {}).items() if v.strip()}
        return dict(codec=stream.get('codec_name', ''), rate=int(stream.get('sample_rate', 0)),
                    duration=float(stream.get('duration') or fmt.get('duration') or 0),
                    bitrate=round(int(stream.get('bit_rate') or fmt.get('bit_rate') or 0) / 1000),
                    tags=tags)
    except (OSError, ValueError, IndexError, subprocess.SubprocessError):
        return dict(codec='', rate=0, duration=0, bitrate=0, tags={})


def _labels(stem, tags):
    suffix = re.search(r'\s*\[(?:BV[\da-z]{10}|av\d+)[^\]]*\](?:\s*\(\d+\))?$', stem, re.I)
    name = stem[:suffix.start()] if suffix else stem
    name = re.sub(r'^(?:\s*[\[【](?:Hi[- ]?Res|中字|中日字幕|无损|高音质|FLAC|4K)'
                  r'[^\]】]*[\]】])+', '', name, flags=re.I).strip() or stem
    title, artist = name, ''
    parts = re.split(r'\s+[-–—]\s+', name, maxsplit=1)
    if len(parts) == 2:
        if suffix or re.search(r'[(（]\s*CV[：:]', name, re.I):
            title, artist = parts
            artist = re.split(r'[(（]\s*CV[：:]', artist, maxsplit=1, flags=re.I)[0].strip()
        else:
            artist, title = parts
    return dict(title=tags.get('title') or title, artist=tags.get('artist') or artist,
                album=tags.get('album', ''))


def _visible(info):
    flags = stat.FILE_ATTRIBUTE_REPARSE_POINT | stat.FILE_ATTRIBUTE_HIDDEN | stat.FILE_ATTRIBUTE_SYSTEM
    return not getattr(info, 'st_file_attributes', 0) & flags


def _signature(info):
    return info.st_mtime_ns, info.st_size


def _walk(folder):
    try:
        entries = list(folder.iterdir())
    except OSError:
        return
    for p in entries:
        if p.name.startswith(('.', '~$')) or '.part.' in p.name.lower():
            continue
        try:
            info = p.lstat()
        except OSError:
            continue
        if not _visible(info):
            continue
        if stat.S_ISDIR(info.st_mode):
            yield from _walk(p)
        elif stat.S_ISREG(info.st_mode) and info.st_size and p.suffix[1:].lower() in MIME:
            yield p, _signature(info)


def _read(item):
    path, signature = item
    relative = path.relative_to(ROOT / 'Downloads').as_posix()
    uid = hashlib.sha256(relative.encode('utf-8')).hexdigest()[:24]
    props = _probe(path)
    labels = _labels(path.stem, props.pop('tags'))
    track = dict(id=uid, filename=path.name, ext=path.suffix[1:].lower(),
                 src='/audio/' + secrets.token_urlsafe(24), **labels, **props)
    return signature, track


def library():
    """歌单按 id 引用曲目，src 仅在本次运行中有效。"""
    global _index, _sources
    with _scan_lock:
        folder = ROOT / 'Downloads'
        if not folder.is_dir() or not _visible(folder.lstat()) or folder.is_symlink():
            _index, _sources = {}, {}
            return []
        items = sorted(_walk(folder), key=lambda p: (-p[1][0], str(p[0]).casefold()))
        found = {}
        changed = []
        for p, sig in items:
            if p in _index and _index[p][0] == sig:
                found[p] = _index[p]
            else:
                changed.append((p, sig))
        if changed:
            with ThreadPoolExecutor(max_workers=4) as pool:
                for (p, _), entry in zip(changed, pool.map(_read, changed)):
                    found[p] = entry
        _index = found
        _sources = {t['src']: (p, sig, t['id']) for p, (sig, t) in found.items()}
        return [dict(found[p][1]) for p, _ in items]


def _valid(path, signature):
    info = path.lstat()
    return (stat.S_ISREG(info.st_mode) and _visible(info) and _signature(info) == signature
            and path.resolve(strict=True) == path and path.is_relative_to(ROOT / 'Downloads'))
