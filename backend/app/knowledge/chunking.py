"""Разбиение документов на фрагменты для векторного индекса.

Стратегия — рекурсивное разбиение по естественным границам: сначала по
заголовкам и абзацам, затем по предложениям и только в крайнем случае по
символам. Перекрытие сохраняет контекст на стыке фрагментов.

Собственная реализация выбрана вместо LangChain: нужна одна функция на 60
строк, а LangChain тянет большой граф зависимостей и частые ломающие изменения.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

#: Разделители в порядке убывания приоритета.
_SEPARATORS: tuple[str, ...] = ("\n## ", "\n### ", "\n\n", "\n", ". ", " ")

#: Грубая оценка: для смеси русского и английского ~3.5 символа на токен.
CHARS_PER_TOKEN = 3.5


@dataclass(frozen=True, slots=True)
class Chunk:
    """Фрагмент документа."""

    ordinal: int
    content: str

    @property
    def estimated_tokens(self) -> int:
        return int(len(self.content) / CHARS_PER_TOKEN) + 1


def estimate_tokens(text: str) -> int:
    """Оценка количества токенов без обращения к токенизатору модели."""
    return int(len(text) / CHARS_PER_TOKEN) + 1


def normalize_text(raw: str) -> str:
    """Приводит текст к виду, пригодному для индексации."""
    text = raw.replace("\r\n", "\n").replace("\r", "\n")
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def split_text(text: str, *, chunk_size: int = 1000, overlap: int = 150) -> list[Chunk]:
    """Разбивает текст на фрагменты заданного размера с перекрытием."""
    if chunk_size <= 0:
        raise ValueError("chunk_size должен быть положительным")
    if overlap >= chunk_size:
        raise ValueError("overlap должен быть меньше chunk_size")

    normalized = normalize_text(text)
    if not normalized:
        return []

    pieces = _recursive_split(normalized, chunk_size, list(_SEPARATORS))
    merged = _merge_with_overlap(pieces, chunk_size, overlap)
    return [Chunk(ordinal=index, content=content) for index, content in enumerate(merged)]


def _recursive_split(text: str, chunk_size: int, separators: list[str]) -> list[str]:
    """Режет текст по самому крупному разделителю, который даёт нужный размер."""
    if len(text) <= chunk_size:
        return [text]
    if not separators:
        return [text[i : i + chunk_size] for i in range(0, len(text), chunk_size)]

    separator, *rest = separators
    parts = text.split(separator)
    result: list[str] = []
    for part in parts:
        piece = part if separator in ("\n\n", "\n", " ") else f"{separator}{part}"
        if len(piece) <= chunk_size:
            result.append(piece)
        else:
            result.extend(_recursive_split(piece, chunk_size, rest))
    return [piece for piece in result if piece.strip()]


def _merge_with_overlap(pieces: list[str], chunk_size: int, overlap: int) -> list[str]:
    """Склеивает мелкие куски до целевого размера, сохраняя перекрытие."""
    chunks: list[str] = []
    current = ""

    for piece in pieces:
        candidate = f"{current}\n{piece}".strip() if current else piece
        if len(candidate) <= chunk_size:
            current = candidate
            continue
        if current:
            chunks.append(current)
            tail = current[-overlap:] if overlap else ""
            current = f"{tail}\n{piece}".strip()
        else:
            chunks.append(piece)
            current = ""

    if current.strip():
        chunks.append(current.strip())
    return chunks
