"""Local FFmpeg decoder and Qt audio output. All transport positions are seconds."""
import numpy as np
from collections import deque
import queue
import subprocess
import threading
import time

from PyQt5.QtCore import QObject, QTimer, Qt, pyqtSignal
from PyQt5.QtMultimedia import QAudio, QAudioDeviceInfo, QAudioFormat, QAudioOutput

import music
from spectrum import Spectrum, silence


def _output_format(device, requested):
    fmt = QAudioFormat()
    fmt.setCodec('audio/pcm')
    fmt.setChannelCount(2)
    fmt.setByteOrder(QAudioFormat.LittleEndian)
    fmt.setSampleType(QAudioFormat.SignedInt)
    for rate in dict.fromkeys((requested, device.preferredFormat().sampleRate(), 48000, 44100)):
        fmt.setSampleRate(rate)
        for bits in (32, 16):
            fmt.setSampleSize(bits)
            if device.isFormatSupported(fmt):
                return fmt
    raise RuntimeError('音频设备不支持双声道 PCM 输出。')


def _scale(block, width, gain):
    # Scale this stream only. Do not change the system or sound card volume.
    if gain == 0:
        return bytes(len(block))
    if gain == 1:
        return block
    code = '<i4' if width == 4 else '<i2'
    # NumPy's element-wise scaling runs in native code on the audio blocks.
    return (np.frombuffer(block,dtype=code)*gain).astype(code).tobytes()


class _Decoder:
    """Back pressure from a bounded queue keeps FFmpeg within one second of playback."""
    def __init__(self, path, start, fmt, block_size):
        cmd = [str(music._tool('ffmpeg')), '-nostdin', '-v', 'error', *music.INPUT]
        if start > 0:
            cmd += ['-ss', f'{start:.6f}']
        cmd += ['-i', str(path), '-map', '0:a:0', '-vn', '-sn', '-dn', '-ac', '2',
                '-ar', str(fmt.sampleRate()), '-f', f's{fmt.sampleSize()}le', 'pipe:1']
        self.pending = queue.Queue(maxsize=16)
        self.cancel = threading.Event()
        self.process = subprocess.Popen(
            cmd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
        self.thread = threading.Thread(target=self._read,
                                       args=(block_size, fmt.sampleRate(), fmt.sampleSize() // 8),
                                       daemon=True)
        self.thread.start()

    def _post(self, item):
        while not self.cancel.is_set():
            try:
                self.pending.put(item, timeout=.04)
                return
            except queue.Full:
                pass

    def _read(self, block_size, rate, width):
        try:
            meter = Spectrum(rate, width)
            with self.process.stdout as pipe:
                while not self.cancel.is_set():
                    block = pipe.read(block_size)
                    if not block:
                        break
                    try:
                        visual = meter.frame(block)
                    except (ValueError, ArithmeticError, MemoryError):
                        # A malformed final PCM frame must not interrupt playback.
                        visual = silence()
                    self._post((block, visual))
            self._post(self.process.wait())
        except OSError:
            self._post(-1)

    def close(self):
        self.cancel.set()
        if self.process.poll() is None:
            try:
                self.process.kill()
            except OSError:
                pass
        self.thread.join(timeout=.15)


class NativeAudio(QObject):
    position = pyqtSignal(float)
    spectrum = pyqtSignal(object)
    finished = pyqtSignal()
    failed = pyqtSignal(str)
    playingChanged = pyqtSignal(bool)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._timer = QTimer(self)
        self._timer.setTimerType(Qt.PreciseTimer)
        self._timer.setInterval(15)
        self._timer.timeout.connect(self._pump)
        self._output = self._io = self._decoder = self._path = None
        self._visuals = deque()
        self._playing = False
        self._gain = .7
        self.accents = None

    def setVolume(self, value):
        self._gain = min(1., max(0., float(value)))

    def _set_playing(self, state):
        if self._playing != state:
            self._playing = state
            self.playingChanged.emit(state)

    def play(self, path, start_seconds=0, sample_rate=48000):
        self._path = str(path)
        if self.accents is not None:
            self.accents.prioritize(self._path)
        self._requested = int(sample_rate or 48000)
        self._begin(start_seconds, True)

    def _begin(self, seconds, play):
        self._release()
        self._start = max(0., float(seconds))
        self._accent_pos = self._start - 1.e-7
        self._last = self._sent = 0
        self._tail = b''
        self._eof = False
        try:
            device = QAudioDeviceInfo.defaultOutputDevice()
            if device.isNull():
                raise RuntimeError('找不到可用的音频设备，请检查系统输出设置。')
            fmt = _output_format(device, self._requested)
            self._width = fmt.sampleSize() // 8
            self._speed = fmt.sampleRate() * fmt.bytesPerFrame()
            self._output = QAudioOutput(device, fmt, self)
            self._output.setBufferSize(fmt.bytesForDuration(200000))
            self._io = self._output.start()
            if self._io is None or self._output.state() == QAudio.StoppedState:
                raise RuntimeError('无法打开音频设备，请检查系统输出设置。')
            self._period = self._output.periodSize()
            self._capacity = self._output.bytesFree()
            if not 0 < self._period <= self._capacity:
                raise RuntimeError('音频设备初始化失败，请重新选择输出设备。')
            self._decoder = _Decoder(self._path, self._start, fmt, self._period)
        except OSError:
            self._fail('无法启动 FFmpeg，请检查本机解码工具。')
            return
        except RuntimeError as exc:
            self._fail(str(exc))
            return
        self._progress = time.monotonic()
        if play:
            self._timer.start()
        self.position.emit(self._start)
        self._set_playing(play)

    def _pump(self):
        out = self._output
        if not self._playing or out is None:
            return
        if out.state() == QAudio.StoppedState or out.error() not in (QAudio.NoError, QAudio.UnderrunError):
            self._fail('音频设备已断开或无法写入，请检查系统输出设置。')
            return
        # On Windows, processedUSecs includes queued audio. Subtract unplayed bytes.
        free = out.bytesFree()
        played = self._sent - max(0, self._capacity - free)
        if played > self._last:
            self._last = played
            self._progress = time.monotonic()
            self.position.emit(self._start + played / self._speed)
            if self._output is not out or not self._playing:
                return
            # The decoder and sound card can be many periods ahead. Only
            # display the newest analysis frame fully consumed by the device.
            visual = None
            while self._visuals and self._visuals[0][0] <= played:
                _, visual = self._visuals.popleft()
            if visual is not None:
                # The FFT display needs the latest frame. Accents need every
                # onset crossed since the previous paint, even on a busy UI.
                now = self._start + played / self._speed
                if self.accents is not None:
                    score = self.accents.get(self._path)
                    if score is not None:
                        visual['strikes'] = score.between(self._accent_pos, now)
                        visual['pulse'] = score.pulse.at(now)
                self._accent_pos = now
                self.spectrum.emit(visual)
                if self._output is not out or not self._playing:
                    return
        if time.monotonic() - self._progress > 20:
            self._fail('音频播放超时，请检查文件和输出设备。')
            return
        while not self._eof and free >= self._period:
            if not self._tail:
                try:
                    block = self._decoder.pending.get_nowait()
                except queue.Empty:
                    return
                if isinstance(block, int):
                    if block or (not self._sent and not self._start):
                        self._fail('无法解码音频，请检查文件是否完整。')
                        return
                    self._eof = True
                    break
                block, visual = block
                self._visuals.append((self._sent + len(block), visual))
                self._tail = _scale(block, self._width, self._gain)
            count = self._io.write(self._tail)
            if count < 0:
                self._fail('音频设备写入失败。')
                return
            if not count:
                return
            self._tail = self._tail[count:]
            self._sent += count
            free -= count
        if self._eof and free >= self._capacity:
            self.stop()
            self.finished.emit()

    def pause(self):
        if self._playing:
            self._timer.stop()
            self._output.suspend()
            self._set_playing(False)

    def resume(self):
        if self._output is not None and not self._playing:
            if self._output.state() == QAudio.SuspendedState:
                self._output.resume()
            self._progress = time.monotonic()
            self._timer.start()
            self._set_playing(True)

    def seek(self, seconds):
        if self._path:
            self._begin(seconds, self._playing)

    def _release(self):
        self._timer.stop()
        self._visuals.clear()
        if self._output:
            self._io = None
            self._output.reset()
            self._output.deleteLater()
            self._output = None
        if self._decoder:
            self._decoder.close()
            self._decoder = None
        self.spectrum.emit(silence())

    def stop(self):
        self._release()
        self._path = None
        self._set_playing(False)

    def _fail(self, message):
        self.stop()
        self.failed.emit(message)

    def close(self):
        self.stop()
