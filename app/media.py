"""Recordings and uploaded files: what is in them, their sound for the transcript, and a searchable copy of a WebM."""
from pathlib import Path

import av


def probe(path: Path) -> tuple[str, int]:
    """("video" | "audio" | "", duration in ms)"""
    try:
        with av.open(str(path)) as c:
            if not c.streams.audio and not c.streams.video:
                return "", 0
            cover = lambda s: bool(s.disposition & av.stream.Disposition.attached_pic)
            kind = "video" if any(not cover(s) for s in c.streams.video) else "audio"
            return kind, int((c.duration or 0) / 1000)
    except (av.FFmpegError, OSError, ValueError):
        return "", 0


def sound(path: Path, seconds: int = 20):
    """The sound as (start in ms, 16 kHz mono 16-bit bytes) pieces."""
    with av.open(str(path)) as c:
        if not c.streams.audio:
            return
        resampler = av.AudioResampler(format="s16", layout="mono", rate=16_000)
        buffer, done, limit = bytearray(), 0, seconds * 32_000
        frames = c.decode(audio=0)
        while True:
            try:
                frame = next(frames)
            except StopIteration:
                frame = None
            except av.FFmpegError:
                continue  # a damaged piece is skipped
            for part in resampler.resample(frame):
                buffer += part.to_ndarray().tobytes()
            while len(buffer) >= limit or (frame is None and buffer):
                piece = bytes(buffer[:limit])
                del buffer[:limit]
                yield done // 32, piece
                done += len(piece)
            if frame is None:
                return


def make_seekable(path: Path) -> None:
    """A WebM straight from the browser has no length and no index; copying it (without re-encoding) adds both."""
    if path.suffix != ".webm":
        return
    copy = path.with_name(path.stem + ".copy.webm")
    try:
        with av.open(str(path)) as src, av.open(str(copy), "w") as dst:
            streams = {s.index: dst.add_stream_from_template(s) for s in src.streams if s.type in ("audio", "video")}
            for packet in src.demux():
                if packet.dts is not None and packet.stream.index in streams:
                    packet.stream = streams[packet.stream.index]
                    dst.mux(packet)
        copy.replace(path)
    except (av.FFmpegError, OSError, ValueError):
        copy.unlink(missing_ok=True)  # the original still plays
