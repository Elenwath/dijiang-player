"""Small, local timing index. Never read ahead on the sound-card thread."""
from pathlib import Path
import hashlib
import json
import math
import os
import tempfile
import threading

from strike import Score, VERSION, measure, decide
from pulse import track


def signature(path):
    info = Path(path).stat()
    return info.st_size, info.st_mtime_ns


def filename(folder, path):
    key = hashlib.sha256(os.path.normcase(os.path.abspath(path)).encode('utf-8')).hexdigest()[:24]
    return Path(folder) / (key+'.json')


def read(folder, path, stamp):
    try:
        meta = json.loads(filename(folder, path).read_text('utf-8'))
        if meta['version'] != VERSION or tuple(meta['source']) != stamp:
            return None
        pairs = meta['hits']
        last = -1.
        for t, amp in pairs:
            if not (math.isfinite(t) and t > last and t >= 0 and 0. < amp <= 1.):
                return None
            last = t
        return Score(pairs, meta['beats'])
    except (OSError, KeyError, TypeError, ValueError, OverflowError):
        return None


def build(folder, path, stamp, cancel=lambda: False):
    features = measure(path, cancel)
    events = decide(features)
    beats = track(features)
    score = Score(events, beats)
    if cancel() or signature(path) != stamp:
        raise InterruptedError('录音已更换或分析已取消')
    meta = dict(source=stamp, version=VERSION, hits=events, beats=beats)
    target = filename(folder, path)
    temp = None
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile('w', encoding='utf8', dir=target.parent,
                                         suffix='.tmp', delete=False) as output:
            temp = output.name
            json.dump(meta, output, separators=(',', ':'), allow_nan=False)
        os.replace(temp, target)
    except OSError:
        # A read-only drive can still use the in-memory result.
        if temp:
            try:
                Path(temp).unlink(missing_ok=True)
            except OSError:
                pass
    return score


class Index:
    """Serial background work, newly imported files included. No playback I/O."""
    def __init__(self, data):
        self.folder = Path(data)/'accents'
        self._scores = {}
        self._jobs = {}
        self._to_read = {}
        self._thread = None
        self._lock = threading.Lock()
        self._closed = threading.Event()
        self._first = None
        self.failed = {}

    def scan(self, tracks, playing=''):
        # Called by the existing player scan only when its track list changes.
        pending = {}
        for t in tracks:
            path = str(t['path'])
            try:
                pending[path] = signature(path)
            except OSError:
                continue
        with self._lock:
            self._scores = {k: v for k, v in self._scores.items() if pending.get(k) == v[0]}
            self._jobs = {k: v for k, v in pending.items() if k not in self._scores}
            # Read existing indexes before starting any expensive new analysis.
            self._to_read = self._jobs.copy()
            self._first = next((str(t['path']) for t in tracks if t['id'] == playing), None)
            if self._jobs and self._thread is None and not self._closed.is_set():
                self._thread = threading.Thread(target=self._worker, daemon=True, name='accent-index')
                self._thread.start()

    def _worker(self):
        while not self._closed.is_set():
            with self._lock:
                if not self._jobs:
                    self._thread = None
                    return
                cached_pass = bool(self._to_read)
                pool = self._to_read if cached_pass else self._jobs
                path = self._first if self._first in pool else next(iter(pool))
                stamp = self._jobs[path]
                self._to_read.pop(path, None)
            try:
                if cached_pass:
                    score = read(self.folder, path, stamp)
                    if score is None:
                        continue
                else:
                    score = build(self.folder, path, stamp, self._closed.is_set)
                self.failed.pop(path, None)
            except Exception as exc:
                # No cache, missing dependencies or bad media: the native
                # causal meter remains available. Never delay playback.
                score = None
                self.failed[path] = str(exc)
            with self._lock:
                if self._jobs.get(path) == stamp:
                    self._jobs.pop(path)
                    self._to_read.pop(path, None)
                    if score is not None:
                        self._scores[path] = (stamp, score)

    def prioritize(self, path):
        self._first = str(path)

    def get(self, path):
        entry = self._scores.get(str(path))
        return entry[1] if entry else None

    def close(self):
        self._closed.set()
        thread = self._thread
        if thread:
            thread.join(timeout=.3)
