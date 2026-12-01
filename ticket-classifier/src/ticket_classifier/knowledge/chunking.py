"""Cut documents into chunks: one per paragraph.

Each paragraph of a policy states one rule, so a chunk holds one whole rule and
ends at a sentence. Measured on the labelled questions: better ranks than word
windows, and fewer answers lost at the minimum score.
"""

import re

from ..models import Chunk

# Raise it when the chunking rules change: the index fingerprint includes it, so
# kb-index rebuilds instead of reusing chunks cut by the old rules.
CHUNKING_VERSION = 2


def chunk_document(text: str, size: int, overlap: int) -> list[str]:
    """One chunk per paragraph (blocks between blank lines), headings left out.

    A paragraph longer than ``size`` words is cut into word windows that share
    ``overlap`` words, so no chunk exceeds ``size``.
    """
    if size <= 0:
        raise ValueError("size must be positive")
    if not 0 <= overlap < size:
        raise ValueError("overlap must be at least 0 and smaller than size")

    chunks = []
    for block in re.split(r"\n\s*\n", text):
        lines = [
            line for line in block.splitlines() if not line.lstrip().startswith("#")
        ]
        paragraph = " ".join(lines)
        if paragraph.strip():
            chunks.extend(word_windows(paragraph, size, overlap))
    return chunks


def word_windows(text: str, size: int, overlap: int) -> list[str]:
    """Windows of ``size`` words; each starts ``size - overlap`` words after the last.

    The last window may be shorter. It is kept, so no words are lost. A text of at
    most ``size`` words is one window.
    """
    words = text.split()
    step = size - overlap
    windows = []
    for start in range(0, len(words), step):
        windows.append(" ".join(words[start : start + size]))
        if start + size >= len(words):  # this window reached the end
            break
    return windows


def chunk_corpus(docs: dict[str, str], size: int, overlap: int) -> list[Chunk]:
    """Chunk every document; ``docs`` maps a source name to its text."""
    return [
        Chunk(source=source, ordinal=ordinal, text=text)
        for source, document in docs.items()
        for ordinal, text in enumerate(chunk_document(document, size, overlap))
    ]
