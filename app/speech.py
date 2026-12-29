"""Speech to text on this machine: finds where someone speaks (Silero) and writes it down (NVIDIA Parakeet v3)."""
import logging
import shutil
import tarfile
import threading
import urllib.request
from concurrent.futures import ThreadPoolExecutor

import numpy as np

from . import config
from .voices import Voices

log = logging.getLogger("mitblick.speech")
RATE = 16_000
RELEASES = "https://github.com/k2-fsa/sherpa-onnx/releases/download/asr-models/"
NAME = "sherpa-onnx-nemo-parakeet-tdt-0.6b-v3-int8"
VOICES = "https://github.com/k2-fsa/sherpa-onnx/releases/download/speaker-recongition-models/3dspeaker_speech_campplus_sv_zh_en_16k-common_advanced.onnx"
FILES = ("encoder.int8.onnx", "decoder.int8.onnx", "joiner.int8.onnx", "tokens.txt")

# One worker: recognition uses all cores itself, and pieces of a file and of a live meeting take turns.
worker = ThreadPoolExecutor(1, "speech")
state = {"status": "loading", "progress": 0.0, "error": ""}
_recognizer = None
_voices = None  # None too when the voice model is missing: then everyone else is one speaker


def _download(url: str, target, share: float, base: float) -> None:
    part = target.with_name(target.name + ".part")
    with urllib.request.urlopen(url, timeout=60) as r, open(part, "wb") as f:
        total, got = int(r.headers.get("Content-Length") or 0), 0
        while block := r.read(1 << 20):
            f.write(block)
            got += len(block)
            if total:
                state["progress"] = base + share * got / total
        if total and got != total:
            raise OSError("Der Download wurde unterbrochen.")
    part.replace(target)


def _prepare() -> None:
    global _recognizer, _voices
    import sherpa_onnx

    config.MODELS.mkdir(parents=True, exist_ok=True)
    folder, vad = config.MODELS / NAME, config.MODELS / "silero_vad.onnx"
    if not vad.exists():
        state["status"] = "downloading"
        _download(RELEASES + "silero_vad.onnx", vad, 0.01, 0)
    prints = config.MODELS / "campplus.onnx"
    if not prints.exists():
        state["status"] = "downloading"
        _download(VOICES, prints, 0.04, 0.01)
    if not all((folder / f).exists() for f in FILES):
        state["status"] = "downloading"
        archive, unpacked = config.MODELS / "model.tar.bz2", config.MODELS / "unpack"
        _download(RELEASES + NAME + ".tar.bz2", archive, 0.9, 0.05)
        shutil.rmtree(unpacked, ignore_errors=True)
        with tarfile.open(archive) as t:
            t.extractall(unpacked, filter="data")
        shutil.rmtree(folder, ignore_errors=True)
        (unpacked / NAME).replace(folder)
        shutil.rmtree(unpacked, ignore_errors=True)
        archive.unlink()
    state.update(status="loading", progress=0.97)
    import os

    _recognizer = sherpa_onnx.OfflineRecognizer.from_transducer(
        *(str(folder / f) for f in FILES[:3]), tokens=str(folder / FILES[3]), model_type="nemo_transducer", num_threads=max(1, min(8, (os.cpu_count() or 2) - 1))
    )
    _voices = sherpa_onnx.SpeakerEmbeddingExtractor(sherpa_onnx.SpeakerEmbeddingExtractorConfig(model=str(prints)))
    state.update(status="ready", progress=1.0, error="")


def start() -> None:
    """Loads the model in the background; the first start downloads about 500 MB."""
    if state["status"] == "ready":
        return
    state.update(status="loading", error="")

    def job() -> None:
        try:
            _prepare()
        except Exception as err:
            log.exception("The speech model could not be loaded")
            state.update(status="failed", error=str(err))

    threading.Thread(target=job, daemon=True, name="model").start()


class Listener:
    """One voice channel: takes sound as it comes and answers the finished sentences as (start in ms, text, voice).

    The voice is a number from 1 when `voices` are to be told apart, else 0."""

    WINDOW = 512

    def __init__(self, voices: Voices | None = None) -> None:
        import sherpa_onnx

        c = sherpa_onnx.VadModelConfig()
        c.silero_vad.model = str(config.MODELS / "silero_vad.onnx")
        c.silero_vad.threshold = 0.45
        c.silero_vad.min_silence_duration = 0.45
        c.silero_vad.min_speech_duration = 0.2
        c.silero_vad.max_speech_duration = 14
        c.silero_vad.window_size = self.WINDOW
        c.sample_rate = RATE
        self._voices = voices
        self._vad = sherpa_onnx.VoiceActivityDetector(c, buffer_size_in_seconds=60)
        self._rest = np.zeros(0, np.float32)
        self._base: int | None = None  # where sample 0 of the detector lies in the meeting, ms
        self._fed = 0

    def feed(self, pcm: bytes, at_ms: int) -> list[tuple[int, str, int]]:
        out: list[tuple[int, str, int]] = []
        expected = None if self._base is None else self._base + (self._fed + len(self._rest)) * 1000 // RATE
        if expected is not None and abs(at_ms - expected) > 1500:
            out += self.flush()  # a gap (computer asleep, connection lost): count anew from here
        if self._base is None:
            self._base = at_ms
        sound = np.concatenate([self._rest, np.frombuffer(pcm, "<i2").astype(np.float32) / 32768])
        whole = len(sound) // self.WINDOW * self.WINDOW
        for i in range(0, whole, self.WINDOW):
            self._vad.accept_waveform(sound[i : i + self.WINDOW])
        self._fed += whole
        self._rest = sound[whole:]
        return out + self._collect()

    def flush(self) -> list[tuple[int, str, int]]:
        self._vad.flush()
        out = self._collect()
        self._vad.reset()
        self._base, self._fed, self._rest = None, 0, np.zeros(0, np.float32)
        return out

    def _collect(self) -> list[tuple[int, str, int]]:
        out = []
        while not self._vad.empty():
            piece = self._vad.front
            start, samples = piece.start, np.array(piece.samples, np.float32)
            self._vad.pop()
            stream = _recognizer.create_stream()
            stream.accept_waveform(RATE, samples)
            _recognizer.decode_stream(stream)
            if text := stream.result.text.strip():
                out.append(((self._base or 0) + start * 1000 // RATE, text, self._who(samples)))
        return out

    def _who(self, samples: np.ndarray) -> int:
        if not self._voices or not _voices:
            return 0
        stream = _voices.create_stream()
        stream.accept_waveform(RATE, samples)
        stream.input_finished()
        found = np.array(_voices.compute(stream), np.float32)
        return self._voices.who(found / (np.linalg.norm(found) or 1), len(samples) / RATE)
