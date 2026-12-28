"""Set up Dijiang Player on Windows. Run through setup.cmd."""
import argparse
import hashlib
import importlib.util
import os
import struct
import subprocess
import sys
import time
import urllib.request
from http.client import HTTPException
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
APP = ROOT / "app"
MODEL = APP / "yamnet.h5"
WEIGHTS_URL = "https://storage.googleapis.com/audioset/yamnet.h5"
WEIGHTS_SHA256 = "13c3308955bbfaef262f175ac9c40e47b134573a93984f009220dd7cc12a1744"
WEIGHTS_SIZE = 15296092
PYTORCH_INDEX = "https://download.pytorch.org/whl/cpu"
ART = {
    "minerals.bin": 65642718, "passage.bin": 56738265, "shards.lut": 1024,
    "daybreak.jpg": 1899675, "ember.jpg": 3015263, "repertoire.npz": 393861,
}


def valid_weights(path):
    if not path.is_file() or path.stat().st_size != WEIGHTS_SIZE:
        return False
    with path.open("rb") as handle:
        return hashlib.file_digest(handle, "sha256").hexdigest() == WEIGHTS_SHA256


def download_weights():
    if valid_weights(MODEL):
        return
    if MODEL.exists():
        raise RuntimeError("app/yamnet.h5 has an unexpected checksum. Move it aside and retry.")
    part = MODEL.with_suffix(".h5.part")
    print("Downloading official YAMNet weights (15 MB)...", flush=True)
    for attempt in range(5):
        offset = part.stat().st_size if part.exists() else 0
        if offset == WEIGHTS_SIZE and valid_weights(part):
            break
        if offset >= WEIGHTS_SIZE:
            offset = 0
        req = urllib.request.Request(WEIGHTS_URL)
        if offset:
            req.add_header("Range", f"bytes={offset}-")
        try:
            with urllib.request.urlopen(req, timeout=60) as response:
                if response.status == 200:
                    offset = 0
                elif response.status != 206 or not response.headers.get(
                        "Content-Range", "").startswith(f"bytes {offset}-"):
                    raise RuntimeError("Unexpected response from the weights server.")
                with part.open("ab" if offset else "wb") as output:
                    while block := response.read(65536):
                        if output.tell() + len(block) > WEIGHTS_SIZE:
                            raise RuntimeError("Unexpected size for the YAMNet weights.")
                        output.write(block)
            if valid_weights(part):
                break
        except (OSError, HTTPException) as exc:
            print(f"Download interrupted: {exc}")
        if attempt < 4:
            time.sleep(2 ** attempt)
    if not valid_weights(part):
        raise RuntimeError("Could not verify YAMNet. Retry setup.cmd or use setup.cmd --basic.")
    part.replace(MODEL)


def environment(quick):
    if (os.name != "nt" or struct.calcsize("P") != 8 or sys.implementation.name != "cpython"
            or sys.version_info[:2] not in ((3, 11), (3, 12))):
        raise RuntimeError("Use CPython 3.12 or 3.11 (Windows x64).")
    if Path(sys.prefix).resolve() != (ROOT / ".venv").resolve():
        raise RuntimeError("Use setup.cmd to install in this project's local .venv.")
    for name, size in ART.items():
        if not (APP / name).is_file() or (APP / name).stat().st_size != size:
            raise RuntimeError(f"Missing or incomplete app/{name}. Extract the entire ZIP first.")
    sys.path.insert(0, str(APP))
    import music
    for name in ("ffmpeg", "ffprobe"):
        try:
            exe = music._tool(name)
            if not quick:
                subprocess.run([exe, "-version"], check=True, timeout=12,
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        except (OSError, subprocess.SubprocessError) as exc:
            raise RuntimeError(
                f"Cannot run {name}.exe. Place ffmpeg.exe and ffprobe.exe in bin/ "
                "or add their folder to PATH. See docs/troubleshooting.md."
            ) from exc
    for directory in ("Downloads", "data"):
        (ROOT / directory).mkdir(exist_ok=True)


def pip_install(*args):
    subprocess.run([sys.executable, "-s", "-m", "pip", "--disable-pip-version-check",
                    "--no-input", "install", "--only-binary=:all:", "--retries", "4",
                    "--timeout", "60", *args], cwd=ROOT, check=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--basic", action="store_true", help="Skip automatic concert trimming dependencies.")
    mode.add_argument("--check", action="store_true", help="Check basic startup requirements without network access.")
    args = parser.parse_args()
    environment(args.check)
    if args.check:
        for module in ("numpy", "scipy", "PyQt5"):
            if importlib.util.find_spec(module) is None:
                raise RuntimeError(f"Missing {module}. Run setup.cmd.")
        return
    pip_install("-r", "requirements.txt")
    subprocess.run([sys.executable, "-B", "-s", "-c",
                    "from PyQt5 import QtMultimedia, QtWidgets; import numpy, scipy.fft, scipy.ndimage"],
                   cwd=APP, check=True)
    if args.basic:
        print("Basic playback and manual markers are ready.")
        return
    try:
        pip_install("--index-url", PYTORCH_INDEX, "torch==2.10.0+cpu")
        download_weights()
        subprocess.run([sys.executable, "-B", "-s", "-c",
                        "from yamnet_local import scores; import numpy as np; "
                        "s=scores(np.zeros(16000)); assert s.shape[1]==521 and np.isfinite(s).all()"],
                       cwd=APP, check=True)
    except (OSError, RuntimeError, subprocess.SubprocessError):
        print("Optional recognition setup failed. Run setup.cmd --basic for manual markers.")
        raise
    print("Local concert detection is ready.")


if __name__ == "__main__":
    try:
        main()
    except (OSError, RuntimeError, subprocess.SubprocessError) as error:
        print(f"Setup error: {error}", file=sys.stderr)
        sys.exit(1)
