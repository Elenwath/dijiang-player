"""只读桌面版曲库，导出可从 iPhone「文件」中选择的本地文件夹。"""
import argparse
import json
import math
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import unicodedata
from contextlib import ExitStack

# Only the indexer and playlist reader. No Qt startup, model, network or cache writes.
sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "app"))
import music
import playlists

FORMATS = {"flac", "m4a", "mp3", "aiff", "aac", "alac", "wav", "caf", "aif", "mp4"}
MANIFEST = "library.json"
BLOCK = 1024 * 1024


def read_data(name):
    path = ROOT / "data" / (name + ".json")
    if not path.exists():
        return {}
    try:
        data = json.loads(path.read_text("utf-8-sig"))
        if isinstance(data, dict):
            return data
    except ValueError:
        pass
    raise ValueError(f"无法读取 {path}，请先检查此文件。")


def number(value):
    return type(value) in (float, int) and math.isfinite(value)


def bounds(row, fingerprint, duration):
    """Mirror MarkerStore.state, including a legacy opening with a corrected ending."""
    if isinstance(row, dict) and row.get("file") == fingerprint:
        a, b = row.get("start"), row.get("end")
        if (number(a) and number(b) and 0 <= a < b <= duration
                and all(type(row.get(k, True)) is bool for k in ("enabled", "auto", "analyzed"))):
            limit = row.get("concertEnd")
            if number(limit) and a < limit < b:
                b = limit
            return a, b, row.get("enabled", True)
    return 0.0, duration, False


def chapters(row, path, fingerprint, start, end, duration):
    if not isinstance(row, dict):
        return []
    for suffix in (".cue", path.suffix + ".cue"):
        try:
            fingerprint += "-" + str(path.with_suffix(suffix).stat().st_mtime_ns)
        except FileNotFoundError:
            pass
    if row.get("file") != fingerprint:
        return []
    # Absolute hand edits remain valid after the yellow playback bounds move.
    if "adjusted" in row:
        points = row["adjusted"]
    elif row.get("v") == 3 and row.get("bounds") == [round(start, 3), round(end, 3)]:
        points = row.get("auto")
    else:
        return []
    if not isinstance(points, list):
        return []
    valid = [dict(title=str(p.get("title", "乐章"))[:180], start=p["start"])
             for p in points if isinstance(p, dict) and number(p.get("start"))
             and 0 <= p["start"] < duration]
    return sorted(valid, key=lambda p: p["start"])


def levels(row, signature):
    # Desktop loudness-v1 uses (mtime_ns, size), the reverse of the hex marker key.
    if (isinstance(row, list) and len(row) == 4 and tuple(row[:2]) == signature
            and all(type(x) is int for x in row[:2]) and all(number(x) for x in row[2:])
            and -70 < row[2] < 30 and -100 < row[3] < 30):
        return row[2], row[3]
    return None, None


def tags(row):
    """Explicit labels, including an empty selection, override older field edits."""
    if not isinstance(row, dict):
        return []
    fields = [row["labels"]] if "labels" in row else [
        v for k, v in row.items() if not k.startswith("_")]
    unique = {}
    for values in fields:
        if isinstance(values, str):
            values = re.split(r"[;；、，\n]+", values)
        if isinstance(values, list):
            for v in values:
                if isinstance(v, str) and v.strip():
                    text = " ".join(v.split())
                    unique.setdefault(unicodedata.normalize("NFKC", text).casefold(), text)
    return list(unique.values())


def display_credit(track):
    """The desktop display_metadata rules, without importing the Qt application."""
    title, artist = track["title"], track.get("artist") or ""
    if not re.search(r"\[BV[0-9a-zA-Z]{10}", track["filename"]):
        return title, artist
    title = re.sub(r"^(?:\[(?:\d{3,4}p[^\]]*|[48]K)\]|【(?:钢琴|小提琴|交响乐|古典音乐)】)\s*",
                   "", title, flags=re.I)
    if re.search(r"[\u4e00-\u9fff]", title):
        title = re.split(r"[｜|]\s*[A-Za-z]", title)[0].strip()
        artist = re.split(r"\s*⧸\s*[A-Za-z]", artist)[0].strip()
        match = re.fullmatch(r"(.+?)\s+&\s+([^-]+)-(.+(?:协奏曲|交响曲|奏鸣曲|变奏曲).*)", title)
        if match and not artist:
            artist, title = match[1].strip(), match[2] + " · " + match[3]
        match = re.fullmatch(r"(.+?)\s*[(（]([^（）()]+?)演奏[)）]", title)
        if match and not artist:
            title, artist = match[1], match[2]
    return title or track["title"], artist


def describe(track, data, path, signature):
    uid, duration = track["id"], track["duration"]
    if not re.fullmatch("[0-9a-f]{24}", uid):
        raise ValueError("桌面版曲目编号无效。")
    original, artist = display_credit(track)
    title = data["track-titles"].get(uid)
    if not isinstance(title, str) or not title.strip():
        title = original or path.stem
    fingerprint = f"{signature[1]:x}-{signature[0]:x}"
    start, end, enabled = bounds(data["markers"].get(uid), fingerprint, duration)
    lufs, peak = levels(data["loudness-v1"].get(uid), signature)
    sections = chapters(data["movements"].get(uid), path, fingerprint, start, end, duration)
    return dict(id=uid, title=title, artist=artist,
                file=uid + "." + track["ext"], duration=duration,
                start=start, end=end, trimEnabled=enabled, lufs=lufs, peak=peak,
                tags=tags(data["cluster-tags"].get(uid)), chapters=sections)


def select(entries, choices):
    if not choices:
        return entries
    result = []
    for choice in choices:
        item = next((p for p in entries if choice.casefold() in
                     (p["name"].casefold(), p["id"])), None)
        if item is None and choice.isdecimal() and 1 <= int(choice) <= len(entries):
            item = entries[int(choice) - 1]
        if item is None:
            raise ValueError(f"找不到歌单「{choice}」，可用 --list 查看名称和序号。")
        if item not in result:
            result.append(item)
    return result


def native(item):
    codec = item["codec"]
    return item["ext"] in FORMATS and (
        codec in {"aac", "alac", "flac", "mp3"} or codec.startswith("pcm_"))


def valid_source(item):
    # Both the Downloads-only and multi-folder desktop index expose these checks.
    source = music._sources.get(item["src"])
    return bool(source and source[2] == item["id"] and music._valid(*source[:2]))


def build_library(state, selected, whole, convert=False):
    data = {k: read_data(k) for k in ("track-titles", "markers", "movements",
                                      "loudness-v1", "cluster-tags")}
    wanted = {uid for p in selected for uid in p["tracks"]}
    if whole:
        wanted.update(state["favorites"])
    sources, tracks, skipped = {}, [], []
    for item in music.library():
        uid = item["id"]
        if not whole and uid not in wanted:
            continue
        wanted.discard(uid)
        if not number(item["duration"]) or item["duration"] <= 0 or not item["codec"]:
            skipped.append(f'{item["filename"]}（无法读取时长或音频编码）')
            continue
        if not native(item) and not convert:
            skipped.append(f'{item["filename"]}（可加 --convert 转为 FLAC）')
            continue
        if not valid_source(item):
            raise OSError(f'扫描时文件有变化，请重新导出。{item["filename"]}')
        path, signature, _ = music._sources[item["src"]]
        record = describe(item, data, path, signature)
        if not native(item):
            if not shutil.which(music._tool("ffmpeg")):
                raise OSError("找不到 FFmpeg，无法转换音频。可去掉 --convert 跳过不兼容格式。")
            record["file"] = uid + ".flac"
        tracks.append(record)
        sources[uid] = (item, path, signature)
    for uid in sorted(wanted):
        skipped.append(f'{data["track-titles"].get(uid, uid)}（文件离线或未收录）')
    lists = [dict(id=p["id"], name=p["name"], tracks=[u for u in p["tracks"] if u in sources])
             for p in selected]
    favorites = [uid for uid in state["favorites"] if uid in sources]
    return dict(version=1, tracks=tracks, playlists=lists, favorites=favorites), sources, skipped


def destination(output, selected, whole):
    if output:
        folder = Path(output).expanduser()
    elif whole:
        folder = ROOT / "iPhone曲库"
    else:
        label = "、".join(p["name"] for p in selected)
        label = re.sub(r'[<>:"/\\|?*]', "_", label)[:52].rstrip(". ")
        folder = ROOT / ("iPhone曲库-" + label + "-" + selected[0]["id"][:6])
    absolute = Path(os.path.abspath(folder))
    if absolute.resolve() != absolute:
        raise ValueError("请直接选择实际导出目录，避免使用链接或目录联接。")
    paths = getattr(music, "download_paths", None)
    roots = paths.music_roots(ROOT) if paths else (ROOT / "Downloads",)
    protected = (ROOT / "data", ROOT / "app", ROOT / "iPhone", *roots)
    if absolute == ROOT or any(absolute.is_relative_to(p) for p in protected):
        raise ValueError("请选择源曲库、播放器和 iPhone 源码目录之外的专用文件夹。")
    return absolute


def check_output(folder, manifest):
    """A narrower export must not silently transfer the previous selection's audio."""
    if not folder.exists():
        return
    entries = list(folder.iterdir())
    if not entries:
        return
    message = "目标中有其他文件或旧版曲目。请用 --output 选择新的空文件夹。"
    path = folder / MANIFEST
    if not path.is_file() or path.resolve() != path:
        raise ValueError(message)
    try:
        old = json.loads(path.read_text("utf-8"))
        old_files = {t["file"] for t in old["tracks"]
                     if t["file"] == t["id"] + Path(t["file"]).suffix}
        if old["version"] != 1 or len(old_files) != len(old["tracks"]):
            raise ValueError(message)
    except (KeyError, TypeError, ValueError):
        raise ValueError(message) from None
    allowed = (old_files & {t["file"] for t in manifest["tracks"]}) | {MANIFEST}
    if any(p.name not in allowed or not p.is_file() or p.resolve() != p
           or p.stat().st_nlink != 1 for p in entries):
        raise ValueError(message)


def ffmpeg(path, duration, output):
    # Use the player's file-only demuxer whitelist. No URL protocols, artwork or chapters.
    args = ["-nostdin", "-xerror", "-i", str(path), "-map", "0:a:0", "-vn",
            "-map_metadata", "-1", "-map_chapters", "-1", "-threads", "2", *output]
    try:
        return music._run("ffmpeg", args, max(60, int(duration)))
    except (OSError, subprocess.SubprocessError) as exc:
        raise OSError(f"FFmpeg 无法处理音频 {path.name}。请检查文件及剩余磁盘空间。") from exc


def matches_flac(item, src, dst):
    """Compare decoded 24-bit samples, never reuse converted audio by filename alone."""
    info = music._probe(dst)
    if info["codec"] != "flac" or info["rate"] != item["rate"]:
        return False
    digest = ["-c:a", "pcm_s24le", "-f", "hash", "-hash", "sha256", "-"]
    try:
        return ffmpeg(src, item["duration"], digest) == ffmpeg(dst, item["duration"], digest)
    except OSError:
        return False


def same_audio(source, dst):
    item, src, _ = source
    if not native(item):
        return dst.exists() and matches_flac(item, src, dst)
    if not dst.exists() or dst.stat().st_size != src.stat().st_size:
        return False
    # Compare even equal timestamps. A failed phone/cloud sync can leave a partial copy.
    with src.open("rb") as left, dst.open("rb") as right:
        while True:
            block = left.read(BLOCK)
            if block != right.read(BLOCK):
                return False
            if not block:
                return True


def commit(folder, manifest, sources, changed):
    """Stage changed audio only. Commit library.json last and roll back rename failures."""
    folder.mkdir(parents=True, exist_ok=True)
    check_output(folder, manifest)
    with tempfile.TemporaryDirectory(prefix=".export-", dir=folder) as tmp:
        stage = Path(tmp)
        for record in changed:
            item, path, signature = sources[record["id"]]
            if not valid_source(item):
                raise OSError(f"文件已改变，请重新导出。{path}")
            if not native(item):
                dest = stage / record["file"]
                print("正在转换为 FLAC", record["title"], flush=True)
                ffmpeg(path, item["duration"], ["-c:a", "flac", "-sample_fmt", "s32",
                                               "-compression_level", "5", "-n", str(dest)])
                if not matches_flac(item, path, dest):
                    raise OSError(f"转换后采样数据校验失败。{path}")
                continue
            with path.open("rb") as src, (stage / record["file"]).open("xb") as dst:
                info = os.fstat(src.fileno())
                if not os.path.samestat(info, path.lstat()) or music._signature(info) != signature:
                    raise OSError(f"文件已改变，请重新导出。{path}")
                shutil.copyfileobj(src, dst, BLOCK)
                if dst.tell() != signature[1]:
                    raise OSError(f"复制未完成。{path}")
        (stage / MANIFEST).write_text(json.dumps(manifest, indent=2, ensure_ascii=False,
                                                 allow_nan=False) + "\n", encoding="utf-8")
        for item, path, _ in sources.values():
            if not valid_source(item):
                raise OSError(f"文件已改变，请重新导出。{path}")
        with ExitStack() as rollback:
            for record in changed:
                target = folder / record["file"]
                if target.exists():
                    backup = stage / (target.name + ".old")
                    target.rename(backup)
                    rollback.callback(backup.replace, target)
                else:
                    rollback.callback(target.unlink, missing_ok=True)
                (stage / target.name).rename(target)
            (stage / MANIFEST).replace(folder / MANIFEST)
            rollback.pop_all()


def print_lists(entries):
    for i, p in enumerate(entries, 1):
        print(f'{i:2}. {p["name"]}（{len(p["tracks"])} 首）')
    if not entries:
        print("还没有自建歌单，可选择全部曲目。")


def run(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--list", action="store_true", help="显示歌单与序号")
    mode.add_argument("--interactive", action="store_true", help="按提示选择歌单")
    mode.add_argument("--playlist", "-p", action="append", help="按名称、序号或 ID 选择，可重复")
    mode.add_argument("--all", action="store_true", help="导出整个曲库（默认）")
    parser.add_argument("--output", "-o", help="指定导出文件夹的完整路径")
    parser.add_argument("--convert", action="store_true",
                        help="用 FFmpeg 将不兼容格式转为 FLAC 副本")
    parser.add_argument("--dry-run", action="store_true", help="仅检查和统计，不写入文件")
    args = parser.parse_args(argv)
    state = playlists.read()
    entries = state["playlists"]
    if args.list or args.interactive:
        print_lists(entries)
    if args.list:
        return 0
    choices = args.playlist
    if args.interactive:
        raw = input("\n输入歌单序号（可用空格或逗号分隔），A 导出全部，回车取消 > ").strip()
        if not raw:
            return 0
        if raw.casefold() not in ("a", "all"):
            choices = re.split(r"[\s,，、]+", raw)
            if not all(v.isdecimal() and 1 <= int(v) <= len(entries) for v in choices):
                raise ValueError("请使用列表中的歌单序号。")
            choices = [entries[int(v) - 1]["id"] for v in choices]
    whole = not choices
    selected = select(entries, choices)
    folder = destination(args.output, selected, whole)
    print("正在读取本机曲库…", flush=True)
    manifest, sources, skipped = build_library(state, selected, whole, args.convert)
    if args.interactive and any("--convert" in reason for reason in skipped):
        if input("发现不兼容格式。输入 Y 转为 FLAC 副本，回车跳过 > ").strip().casefold() == "y":
            manifest, sources, skipped = build_library(state, selected, whole, True)
    tracks = manifest["tracks"]
    for reason in skipped:
        print("跳过", reason)
    if not tracks:
        raise ValueError("没有可导出的曲目。请检查音频文件、歌单及 ffprobe 是否可用。")
    check_output(folder, manifest)
    changed = [t for t in tracks if not same_audio(sources[t["id"]], folder / t["file"])]
    converted = [t for t in changed if not native(sources[t["id"]][0])]
    size = sum(row[2][1] for row in sources.values())
    needed = sum(sources[t["id"]][2][1] for t in changed)
    print(f'共 {len(tracks)} 首，源文件 {size / 2**20:,.1f} MiB，{len(selected)} 个歌单，'
          f'{len(manifest["favorites"])} 首收藏，跳过 {len(skipped)} 首。')
    print(f'含 {sum(t["lufs"] is not None for t in tracks)} 首响度记录，'
          f'{sum(bool(t["tags"]) for t in tracks)} 首已存标签，'
          f'{sum(bool(t["chapters"]) for t in tracks)} 首乐章记录。')
    print(f"需写入 {len(changed)} 首（源文件 {needed / 2**20:,.1f} MiB），"
          f"复用 {len(tracks) - len(changed)} 首。")
    for record in converted:
        print("将转为 FLAC，导出大小可能增加。", record["title"])
    print("导出目录", folder)
    if args.dry_run:
        print("试运行结束，未写入文件。")
        return 0
    if args.interactive and input("输入 Y 开始导出，回车取消 > ").strip().casefold() != "y":
        return 0
    print("正在复制并更新曲库…", flush=True)
    commit(folder, manifest, sources, changed)
    print("导出完成。请将整个文件夹传到 iPhone，在播放器中导入该文件夹。")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(run())
    except (OSError, ValueError, EOFError) as exc:
        print("导出失败。", exc, file=sys.stderr)
        sys.exit(1)
    except KeyboardInterrupt:
        sys.exit("导出已取消。")
