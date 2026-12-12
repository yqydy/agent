"""Recursive text chunker with Chinese party-doc heading awareness."""
from __future__ import annotations

import re
from dataclasses import dataclass

from ..parsers.document_parser import ParsedSegment

_HEADING_PATTERNS = (
    re.compile(r"^\s*#{1,4}\s+(.+)$"),
    re.compile(r"^\s*(第[一二三四五六七八九十百零\d]+[编章部分节]\s*.*)$"),
    re.compile(r"^\s*([一二三四五六七八九十]+、\s*.+)$"),
)


@dataclass
class ChunkItem:
    chunk_index: int
    content: str
    page_no: int
    section_title: str
    source_type: str


def _detect_heading(line: str) -> str | None:
    stripped = line.strip()
    if not stripped or len(stripped) > 80:
        return None
    for pat in _HEADING_PATTERNS:
        m = pat.match(stripped)
        if m:
            return m.group(1).strip().lstrip("#").strip()
    return None


def _split_with_marker(text: str, marker: str, keep_separator: bool) -> list[str]:
    if not marker:
        return list(text)
    parts = text.split(marker)
    if len(parts) <= 1:
        return [text] if text else []
    out: list[str] = []
    for idx, p in enumerate(parts):
        if keep_separator and idx < len(parts) - 1:
            piece = p + marker
        else:
            piece = p
        if piece.strip():
            out.append(piece)
    return out


def _recursive_split(
    text: str,
    chunk_size: int,
    markers: list[str],
    keep_separator: bool,
) -> list[str]:
    text = text.strip()
    if not text:
        return []
    if len(text) <= chunk_size:
        return [text]

    for i, marker in enumerate(markers):
        pieces = _split_with_marker(text, marker, keep_separator)
        if len(pieces) <= 1:
            continue
        merged: list[str] = []
        current = ""
        for piece in pieces:
            if len(piece) > chunk_size:
                if current.strip():
                    merged.append(current.strip())
                    current = ""
                sub_pieces = _recursive_split(piece, chunk_size, markers[i + 1 :], keep_separator)
                merged.extend(sub_pieces)
            else:
                candidate = (current + piece) if current else piece
                if len(candidate) <= chunk_size:
                    current = candidate
                else:
                    if current.strip():
                        merged.append(current.strip())
                    current = piece
        if current.strip():
            merged.append(current.strip())
        if merged:
            return merged

    # Hard fallback by character length
    step = max(1, chunk_size)
    return [text[i : i + step].strip() for i in range(0, len(text), step) if text[i : i + step].strip()]


def _apply_overlap(chunks: list[str], chunk_size: int, chunk_overlap: int) -> list[str]:
    if chunk_overlap <= 0 or len(chunks) <= 1:
        return chunks
    out: list[str] = [chunks[0]]
    for prev, curr in zip(chunks, chunks[1:]):
        tail = prev[-chunk_overlap:].strip()
        if tail and not curr.startswith(tail) and len(tail) + len(curr) + 1 <= int(chunk_size * 1.35):
            out.append(f"{tail}\n{curr}")
        else:
            out.append(curr)
    return out


def chunk_segments(
    segments: list[ParsedSegment],
    chunk_size: int = 512,
    chunk_overlap: int = 50,
    split_markers: list[str] | None = None,
    keep_separator: bool = True,
) -> list[ChunkItem]:
    """Split parsed document segments into indexed chunks preserving page & section titles."""
    markers = split_markers if split_markers else ["\n\n", "\n", "。"]
    # Decode escaped markers like "\\n" if sent from UI text inputs
    normalized_markers = [m.replace("\\n", "\n").replace("\\t", "\t") for m in markers if m]
    if not normalized_markers:
        normalized_markers = ["\n\n", "\n", "。"]

    results: list[ChunkItem] = []
    running_section = ""
    chunk_idx = 0
    for seg in segments:
        if seg.section_title:
            running_section = seg.section_title
        raw_pieces = _recursive_split(seg.text, chunk_size, normalized_markers, keep_separator)
        overlapped = _apply_overlap(raw_pieces, chunk_size, chunk_overlap)
        for piece in overlapped:
            # Update running section if chunk starts with or contains a heading line
            first_line = piece.splitlines()[0] if piece.splitlines() else ""
            detected = _detect_heading(first_line)
            if detected:
                running_section = detected
            results.append(
                ChunkItem(
                    chunk_index=chunk_idx,
                    content=piece,
                    page_no=seg.page_no,
                    section_title=running_section,
                    source_type=seg.source_type,
                )
            )
            chunk_idx += 1
    return results


def search_passages(text: str, options: dict) -> list[str]:
    """Smaller search units point to the original, editable, citeable parent."""
    size = int(options.get("child_chunk_size", 200))
    if not options.get("enable_parent_child", True) or len(text) <= size:
        return []
    pieces = _recursive_split(text, size, ["\n\n", "\n", "。", "；", "，"], True)
    # Avoid indexing tiny tails, and keep duplicate paragraphs from flooding Top-K.
    parts = []
    for piece in pieces:
        if parts and (len(piece) < 32 or len(parts[-1]) < 32):
            parts[-1] += "\n" + piece
        else:
            parts.append(piece)
    return list(dict.fromkeys(parts)) if len(parts) > 1 else []
