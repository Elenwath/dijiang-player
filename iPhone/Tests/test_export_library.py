"""Run from iPhone with python -B -X utf8 -m unittest discover -s Tests -p test_export*.py."""
import contextlib
import hashlib
import io
import json
from pathlib import Path
import random
import shutil
import sys
import tempfile
import unittest
from unittest.mock import patch
import wave

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "Tools"))
import export_library as bridge


def available(name):
    try:
        return shutil.which(bridge.music._tool(name)) is not None
    except FileNotFoundError:
        return False


def track_id(path):
    relative = path.relative_to(bridge.ROOT / "Downloads").as_posix()
    return hashlib.sha256(relative.encode("utf8")).hexdigest()[:24]


@unittest.skipUnless(available("ffprobe"), "needs desktop ffprobe")
class ExportTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(dir=HERE)
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.data = self.root / "data"
        self.audio = self.root / "Downloads"
        self.output = self.root / "export"
        self.data.mkdir()
        self.audio.mkdir()
        for obj, attr, value in [(bridge, "ROOT", self.root), (bridge.music, "ROOT", self.root),
                                 (bridge.music, "_index", {}), (bridge.music, "_sources", {}),
                                 (bridge.playlists, "FILE", self.data / "playlists.json")]:
            p = patch.object(obj, attr, value)
            p.start()
            self.addCleanup(p.stop)
        self.wav = self.audio / "sample.wav"
        with wave.open(str(self.wav), "wb") as f:
            f.setparams((1, 2, 44100, 0, "NONE", ""))
            f.writeframes(random.Random(123).randbytes(44100 * 2))
        self.other = self.audio / "second.wav"
        shutil.copyfile(self.wav, self.other)
        self.uid = track_id(self.wav)
        self.uid2 = track_id(self.other)
        self.state = dict(revision="1", favorites=[self.uid2, self.uid],
                          playlists=[dict(id="1"*24, name="甲", tracks=[self.uid, "e"*24]),
                                     dict(id="2"*24, name="乙", tracks=[self.uid2, self.uid])])
        self.write("playlists", self.state)
        self.write("track-titles", {self.uid: "手动曲名"})
        self.write("cluster-tags", {self.uid: {"labels": [" 合奏 ", "合奏", "A", "a"]}})
        st = self.wav.stat()
        self.key = f"{st.st_size:x}-{st.st_mtime_ns:x}"
        self.write("markers", {self.uid: dict(file=self.key, start=0.1, end=1.0,
                                              concertEnd=0.9, auto=False, enabled=False)})
        self.write("movements", {self.uid: dict(file=self.key, v=1, bounds=[0, 1],
                                                adjusted=[dict(title="第二段", start=0.4),
                                                          dict(title="第一段", start=0.1),
                                                          dict(title="无效", start=2)])})
        self.write("loudness-v1", {self.uid: [st.st_mtime_ns, st.st_size, -16.5, 0.1]})

    def write(self, name, obj):
        (self.data / (name + ".json")).write_text(json.dumps(obj), encoding="utf8")

    def run_export(self, *args):
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            self.assertEqual(bridge.run(["-o", str(self.output), *args]), 0)
        return buf.getvalue()

    def manifest(self):
        return json.loads((self.output / "library.json").read_text(encoding="utf8"))

    def test_subset_edits_and_dry_run(self):
        self.assertIn("甲", self.run_export("--list"))
        self.run_export("--dry-run")
        self.assertFalse(self.output.exists())
        before = self.wav.read_bytes()
        self.assertIn("离线", self.run_export("-p", "甲"))
        doc = self.manifest()
        self.assertEqual(doc["version"], 1)
        self.assertEqual(doc["favorites"], [self.uid])
        self.assertEqual(doc["playlists"], [dict(id="1"*24, name="甲", tracks=[self.uid])])
        self.assertEqual(doc["tracks"], [dict(id=self.uid, title="手动曲名", artist="",
            file=self.uid+".wav", duration=1.0, start=0.1, end=0.9, trimEnabled=False,
            lufs=-16.5, peak=0.1, tags=["合奏", "A"],
            chapters=[dict(title="第一段", start=0.1), dict(title="第二段", start=0.4)])])
        self.assertEqual((self.output / (self.uid + ".wav")).read_bytes(), before)
        self.assertEqual(self.wav.read_bytes(), before)
        self.assertNotIn(str(self.root), json.dumps(doc))

    def test_incremental_and_same_size_damage(self):
        self.run_export("--all")
        target = self.output / (self.uid + ".wav")
        original = target.read_bytes()
        self.write("track-titles", {self.uid: "新名字"})
        self.assertIn("复用 2 首", self.run_export("-p", "2", "-p", "甲", "-p", "乙"))
        self.assertEqual([p["name"] for p in self.manifest()["playlists"]], ["乙", "甲"])
        self.assertEqual(self.manifest()["playlists"][0]["tracks"], [self.uid2, self.uid])
        self.assertIn("新名字", [t["title"] for t in self.manifest()["tracks"]])
        target.write_bytes(original[:-1] + bytes([original[-1] ^ 255]))
        self.assertIn("复用 1 首", self.run_export())
        self.assertEqual(original, target.read_bytes())

    def test_stale_fingerprints_and_cue_edits(self):
        cue = self.wav.with_suffix(".cue")
        cue.write_bytes(b"")
        self.write("markers", {self.uid: dict(file="old", start=0.1, end=1.0, enabled=True)})
        self.write("loudness-v1", {self.uid: [0, self.wav.stat().st_size, -12, 1]})
        self.run_export("-p", "1")
        item = self.manifest()["tracks"][0]
        self.assertEqual((item["start"], item["end"], item["trimEnabled"]), (0, 1, False))
        self.assertEqual((item["lufs"], item["peak"], item["chapters"]), (None, None, []))
        fresh = self.key + "-" + str(cue.stat().st_mtime_ns)
        for bounds, count in [([0, 1], 1), ([0, 0.9], 0)]:
            self.write("movements", {self.uid: dict(file=fresh, v=3, bounds=bounds,
                                                    auto=[dict(title="开始", start=0)])})
            self.run_export("-p", "1")
            self.assertEqual(len(self.manifest()["tracks"][0]["chapters"]), count)

    def test_preserve_source_and_unrelated_files(self):
        with self.assertRaises(ValueError):
            self.run_export("-p", "未知")
        for dest in [self.audio, self.audio / "copy", self.data, self.root / "iPhone"]:
            with self.assertRaises(ValueError):
                bridge.destination(dest, [], True)
        self.output.mkdir()
        keep = self.output / "keep.txt"
        keep.write_bytes(b"preserve")
        with self.assertRaises(ValueError):
            self.run_export()
        self.assertEqual(keep.read_bytes(), b"preserve")

    def test_failure_rolls_back_earlier_copies(self):
        self.run_export("-p", "1")
        old = (self.output / "library.json").read_bytes()
        target = self.output / (self.uid + ".wav")
        target.write_bytes(b"old")
        original = Path.replace

        def fail_manifest(path, dest):
            if path.name == "library.json":
                raise OSError("test")
            return original(path, dest)

        with patch.object(Path, "replace", fail_manifest), self.assertRaises(OSError):
            self.run_export("--all")
        self.assertEqual((self.output / "library.json").read_bytes(), old)
        self.assertEqual(target.read_bytes(), b"old")
        self.assertFalse((self.output / (self.uid2 + ".wav")).exists())

    @unittest.skipUnless(available("ffmpeg"), "needs FFmpeg")
    def test_mka_conversion_and_reuse(self):
        mka = self.audio / "sample.mka"
        bridge.ffmpeg(self.wav, 1, ["-c:a", "libvorbis", "-n", str(mka)])
        source = mka.read_bytes()
        self.assertIn("--convert", self.run_export("--all", "--dry-run"))
        self.run_export("--all", "--convert")
        uid = track_id(mka)
        target = self.output / (uid + ".flac")
        self.assertEqual(bridge.music._probe(target)["codec"], "flac")
        self.assertEqual(next(t["file"] for t in self.manifest()["tracks"]
                              if t["id"] == uid), target.name)
        self.assertIn("复用 3 首", self.run_export("--all", "--convert"))
        self.assertEqual(source, mka.read_bytes())
        with self.assertRaises(ValueError):
            self.run_export("--all")


if __name__ == "__main__":
    unittest.main()
