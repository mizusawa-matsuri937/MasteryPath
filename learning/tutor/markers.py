"""One grammar for streaming, saved citations, and removal of previous turn references."""

from __future__ import annotations

import re
from collections.abc import Iterable, Iterator
from itertools import chain

from learning.providers.remote import ProviderError

_MARKER = re.compile(r"[\[【［]\s*([0-9]+)\s*[\]】］]")
_PARTIAL = re.compile(r"[\[【［]\s*[0-9]*\s*\Z")
_DELIMITER = re.compile(r"`+|[$]{1,2}|~+")
_INDEX = re.compile(r"[A-Za-z_0-9)]")
_ESCAPED_MATH = {r"\(": r"\)", r"\[": r"\]"}


def fragments(chunks: Iterable[str]) -> Iterator[tuple[str, str | None]]:
    """Yield plain runs or possible references. Only ambiguous suffixes wait for the next packet."""
    end = carry = previous = ""
    word = ""
    url = False
    subscript = False
    for part in chain(chunks, (None,)):
        final = part is None
        text = carry + (part or "")
        carry = ""
        start = i = 0
        while i < len(text):
            c = text[i]
            if not end:
                if c.isspace() or c in "<>。，；！？、":
                    word, url = "", False
                elif not url:
                    word = (word + c)[-8:]
                    url = word.endswith(("http://", "https://"))
                if url:
                    i += 1
                    continue
            if c == "\\" and not end.startswith(("`", "~")):
                if i + 1 == len(text) and not final:
                    break
                pair = text[i : i + 2]
                if end and pair == end:
                    end = ""
                elif not end:
                    end = _ESCAPED_MATH.get(pair, "")
                i += len(pair)
                previous, subscript = "", False
                continue
            if c in "$`~" and (not end or c == end[0]):
                delimiter = _DELIMITER.match(text, i)
                if delimiter.end() == len(text) and not final and len(delimiter[0]) < 32:
                    break
                if c == "~" and len(delimiter[0]) < 3:
                    i = delimiter.end()
                    previous, subscript = "", False
                    continue
                if not end:
                    end = delimiter[0]
                elif delimiter[0] == end:
                    end = ""
                i = delimiter.end()
                previous, subscript = "", False
                continue
            if not end and c in "[【［":
                m = _MARKER.match(text, i)
                if not final and ((m and m.end() == len(text)) or _PARTIAL.match(text, i)):
                    if len(text) - i > 32:
                        raise ProviderError("INVALID_RESPONSE")
                    break
                if m:
                    after = m.end()
                    link = text.startswith("[", after)
                    if not final and link and _PARTIAL.match(text, after) and len(text) - after <= 32:
                        break
                    subscript = c == "[" and (
                        subscript
                        or previous == "]"
                        or bool(_INDEX.fullmatch(previous))
                        or m[1].startswith("0")
                        or text.startswith(("(", ":"), after)
                        or (link and not _MARKER.match(text, after))
                    )
                    if not subscript:
                        if start < i:
                            yield text[start:i], None
                        yield m[0], m[1]
                        start = m.end()
                    previous = "]" if subscript else ""
                    i = m.end()
                    continue
                # A truncated citation must not create a clickable source.
                if (
                    final
                    and _PARTIAL.match(text, i)
                    and text[i + 1 :].strip().isdigit()
                    and (c != "[" or not (subscript or _INDEX.fullmatch(previous)))
                ):
                    if start < i:
                        yield text[start:i], None
                    start = i = len(text)
                    break
            previous, subscript = c, False
            i += 1
        if start < i:
            yield text[start:i], None
        carry = text[i:]


def validate(chunks: Iterable[str], count: int) -> Iterator[str]:
    for text, number in fragments(chunks):
        if number is None:
            yield text
        elif len(number) == 1 and 1 <= int(number) <= count:
            yield f"[{number}]"


def numbers(body: str) -> list[int]:
    return [int(n) for _, n in fragments([body]) if n and len(n) == 1]


def original(body: str) -> str:
    """Keep source footnotes legible without turning them into references for this answer."""
    return "".join(f"（{n}）" if n else part for part, n in fragments([body]))
