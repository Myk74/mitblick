"""Own documents as context: their text, and the parts of any material that fit a question."""
import io
import math
import re
import zipfile
from collections import Counter
from pathlib import Path
from xml.etree import ElementTree

KINDS = ("pdf", "docx", "pptx", "txt", "md", "csv")
MAX_TEXT = 1_500_000
MAX_PART = 60 << 20


class FileError(Exception):
    """Carries a message for the person."""


def _office(data: bytes, wanted: str, paragraph: str) -> str:
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        names = sorted((n for n in z.namelist() if re.fullmatch(wanted, n)), key=lambda n: int(re.sub(r"\D", "", n) or 0))
        out = []
        for name in names:
            if z.getinfo(name).file_size > MAX_PART:
                raise FileError("Die Datei ist zu groß.")
            for p in ElementTree.fromstring(z.read(name)).iter(paragraph):
                out.append("".join(t.text or "" for t in p.iter() if t.tag.endswith("}t")))
            out.append("")
        return "\n".join(out)


def read(name: str, data: bytes) -> str:
    kind = Path(name).suffix[1:].lower()
    if kind not in KINDS:
        raise FileError("Dieses Format wird nicht unterstützt. Möglich sind " + ", ".join(KINDS) + ".")
    try:
        if kind == "pdf":
            from pypdf import PdfReader

            text = "\n\n".join(p.extract_text() or "" for p in PdfReader(io.BytesIO(data)).pages)
        elif kind == "docx":
            text = _office(data, r"word/document\.xml", "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}p")
        elif kind == "pptx":
            text = _office(data, r"ppt/slides/slide\d+\.xml", "{http://schemas.openxmlformats.org/drawingml/2006/main}p")
        else:
            try:
                text = data.decode("utf-8-sig")
            except UnicodeDecodeError:
                text = data.decode("cp1252", "replace")
    except FileError:
        raise
    except Exception:
        raise FileError("Die Datei konnte nicht gelesen werden. Ist sie beschädigt oder geschützt?") from None
    text = re.sub(r"\n{3,}", "\n\n", text.replace("\x00", "")).strip()
    if not text:
        raise FileError("In der Datei wurde kein Text gefunden. Eingescannte Seiten kann Mitblick nicht lesen.")
    return text[:MAX_TEXT]


def pieces(text: str, size: int = 900) -> list[str]:
    out, now = [], ""
    for line in text.split("\n"):
        while len(line) > size:
            cut = line.rfind(" ", size // 2, size)
            cut = cut if cut > 0 else size
            out.append((now + "\n" + line[:cut]).strip())
            now, line = "", line[cut:].lstrip()
        if len(now) + len(line) > size and now:
            out.append(now.strip())
            now = ""
        now += "\n" + line
    return [p for p in [*out, now.strip()] if p]


def stems(text: str) -> list[str]:
    """Words cut to six letters: a rough stem that finds „Budgets“ with „Budget“."""
    return [w[:6] for w in re.findall(r"\w{3,}", text.lower())]


def best(parts: list[tuple[str, str]], question: str, limit: int) -> list[tuple[str, str]]:
    """Of (source, text) parts those that fit the question best, in their own order, up to `limit` characters."""
    if sum(len(t) for _, t in parts) <= limit:
        return parts
    wanted = set(stems(question))
    counted = [Counter(stems(t)) for _, t in parts]
    common = Counter(w for c in counted for w in c.keys() & wanted)
    score = [sum((1 + math.log(c[w])) * math.log(1 + len(parts) / common[w]) for w in c.keys() & wanted) for c in counted]
    chosen, used = [], 0
    for i in sorted(range(len(parts)), key=lambda i: (-score[i], i)):
        if used + len(parts[i][1]) <= limit:
            chosen.append(i)
            used += len(parts[i][1])
    return [parts[i] for i in sorted(chosen)]
