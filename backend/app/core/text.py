"""Текстовые утилиты общего назначения."""

from __future__ import annotations

import re

_NON_SLUG = re.compile(r"[^a-z0-9]+")

#: Транслитерация кириллицы: пользователи называют компании и базы знаний
#: по-русски, а идентификаторы в URL должны оставаться латинскими.
_TRANSLIT = str.maketrans(
    {
        "а": "a",
        "б": "b",
        "в": "v",
        "г": "g",
        "д": "d",
        "е": "e",
        "ё": "e",
        "ж": "zh",
        "з": "z",
        "и": "i",
        "й": "y",
        "к": "k",
        "л": "l",
        "м": "m",
        "н": "n",
        "о": "o",
        "п": "p",
        "р": "r",
        "с": "s",
        "т": "t",
        "у": "u",
        "ф": "f",
        "х": "h",
        "ц": "c",
        "ч": "ch",
        "ш": "sh",
        "щ": "sch",
        "ъ": "",
        "ы": "y",
        "ь": "",
        "э": "e",
        "ю": "yu",
        "я": "ya",
    }
)

MAX_SLUG_LENGTH = 80


def slugify(value: str, *, max_length: int = MAX_SLUG_LENGTH) -> str:
    """Превращает произвольное название в безопасный идентификатор.

    «Методологии продаж B2B» → `metodologii-prodazh-b2b`.
    """
    lowered = value.strip().lower().translate(_TRANSLIT)
    return _NON_SLUG.sub("-", lowered).strip("-")[:max_length]
