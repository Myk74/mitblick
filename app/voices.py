"""Who is speaking: tells the voices of one channel apart, and mends own terms that were misheard."""
import re
from difflib import SequenceMatcher

import numpy as np

SAME = 0.5  # how alike (cosine) two pieces of one voice are at least; different voices stay well below
SURE_S = 1.5  # a shorter piece says too little to found a new voice


class Voices:
    """The voices met in one channel. They are numbered in the order they first speak."""

    def __init__(self) -> None:
        self.sums: list[np.ndarray] = []
        self.last = 0

    def who(self, print_: np.ndarray, seconds: float) -> int:
        likeness = [float(print_ @ (s / np.linalg.norm(s))) for s in self.sums]
        best = int(np.argmax(likeness)) if likeness else -1
        if best >= 0 and likeness[best] >= SAME:
            self.sums[best] = self.sums[best] + print_ * min(seconds, 5)
            self.last = best
        elif not self.sums or seconds >= SURE_S:
            self.sums.append(print_ * min(seconds, 5))
            self.last = len(self.sums) - 1
        elif likeness[best] >= SAME * 0.6:
            self.last = best
        return self.last + 1


def terms(vocabulary: str) -> list[tuple[str, str]]:
    """The vocabulary, one entry per line: „Begriff“ or „falsch gehört = Begriff“."""
    out = []
    for line in vocabulary.splitlines():
        wrong, _, right = line.rpartition("=")
        if right.strip():
            out.append((wrong.strip(), right.strip()))
    return out


def mend(text: str, known: list[tuple[str, str]]) -> str:
    """Puts own terms right: named mistakes always, others when a word is nearly the term."""
    for wrong, right in known:
        if wrong:
            text = re.sub(rf"(?<!\w){re.escape(wrong)}(?!\w)", lambda _: right, text, flags=re.I)
            continue
        if len(right) < 5:
            continue
        count = len(right.split())
        words = list(re.finditer(r"[\w-]+", text))
        for i in range(len(words) - count, -1, -1):
            start, end = words[i].start(), words[i + count - 1].end()
            said = text[start:end]
            if said[0].lower() == right[0].lower() and abs(len(said) - len(right)) <= 2 and SequenceMatcher(None, said.lower(), right.lower()).ratio() >= 0.87:
                text = text[:start] + right + text[end:]
    return text
