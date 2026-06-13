"""
agent/ingest/chunker.py — Header-aware + recursive character chunker.

Reads all parameters from agent/ingest/strategies.yaml (never hardcoded).
Pass 1: split on markdown headers, attaching section_path metadata.
Pass 2: recursively split any section exceeding secondary_trigger_tokens.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml


def _load_config() -> dict[str, Any]:
    path = Path(__file__).parent / "strategies.yaml"
    with path.open() as f:
        return yaml.safe_load(f)


@dataclass
class Chunk:
    content: str
    section_path: str = ""
    chunk_index: int = 0
    metadata: dict = field(default_factory=dict)


def _estimate_tokens(text: str) -> int:
    """Rough token estimate: ~4 chars per token."""
    return len(text) // 4


def _split_by_headers(text: str, header_levels: list[str]) -> list[tuple[str, str]]:
    """Return list of (section_path, section_text) pairs split on markdown headers."""
    lines = text.splitlines(keepends=True)
    sections: list[tuple[str, str]] = []
    current_path = ""
    current_lines: list[str] = []
    header_stack: list[tuple[int, str]] = []  # (level, title)

    for line in lines:
        stripped = line.rstrip()
        matched_level = 0
        matched_title = ""
        for h in sorted(header_levels, key=len, reverse=True):
            prefix = h + " "
            if stripped.startswith(prefix):
                matched_level = len(h)
                matched_title = stripped[len(prefix):].strip()
                break

        if matched_level:
            if current_lines:
                sections.append((current_path, "".join(current_lines).strip()))
                current_lines = []
            # Rebuild stack up to this level
            header_stack = [(l, t) for l, t in header_stack if l < matched_level]
            header_stack.append((matched_level, matched_title))
            current_path = " > ".join(t for _, t in header_stack)
        else:
            current_lines.append(line)

    if current_lines:
        sections.append((current_path, "".join(current_lines).strip()))

    return [(p, t) for p, t in sections if t]


def _recursive_split(text: str, chunk_size: int, chunk_overlap: int) -> list[str]:
    """Split text into chunks of at most chunk_size tokens with overlap."""
    separators = ["\n\n", "\n", ". ", " ", ""]
    for sep in separators:
        if sep == "" or sep in text:
            parts = text.split(sep) if sep else list(text)
            chunks: list[str] = []
            current = ""
            for part in parts:
                candidate = (current + sep + part).strip() if current else part
                if _estimate_tokens(candidate) <= chunk_size:
                    current = candidate
                else:
                    if current:
                        chunks.append(current)
                    # carry overlap
                    overlap_text = current[-chunk_overlap * 4:] if chunk_overlap else ""
                    current = (overlap_text + sep + part).strip() if overlap_text else part
            if current:
                chunks.append(current)
            if chunks:
                return chunks
    return [text]


def chunk_document(text: str) -> list[Chunk]:
    """Chunk a markdown document using the two-pass strategy from strategies.yaml."""
    cfg = _load_config()
    c = cfg["chunking"]
    header_levels: list[str] = c["header_levels"]
    chunk_size: int = c["chunk_size"]
    chunk_overlap: int = c["chunk_overlap"]
    trigger: int = c["secondary_trigger_tokens"]

    sections = _split_by_headers(text, header_levels)
    if not sections:
        sections = [("", text)]

    chunks: list[Chunk] = []
    idx = 0
    for section_path, section_text in sections:
        if _estimate_tokens(section_text) > trigger:
            sub_texts = _recursive_split(section_text, chunk_size, chunk_overlap)
        else:
            sub_texts = [section_text]

        for sub in sub_texts:
            if sub.strip():
                chunks.append(Chunk(
                    content=sub.strip(),
                    section_path=section_path,
                    chunk_index=idx,
                ))
                idx += 1

    return chunks
