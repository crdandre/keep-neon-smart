from __future__ import annotations

import re

_LINE_RE = re.compile(r"[^\r\n]+(?:\r\n|\r|\n)?|\r\n|\r|\n")
_OPEN_FENCE_RE = re.compile(r"^ {0,3}(`{3,}|~{3,})(.*)$")
_CLOSE_FENCE_RE = re.compile(r"^ {0,3}(`{3,}|~{3,})[ \t]*$")
_ATX_HEADING_RE = re.compile(r"^ {0,3}#{1,6}(?:[ \t]|$)")
_BACKTICK_RUN_RE = re.compile(r"`+")


def _replace_in_prose_block(block: str, table: dict[int, str]) -> str:
    if "`" not in block:
        return block.translate(table)

    positions_by_len: dict[int, list[int]] = {}
    for match in _BACKTICK_RUN_RE.finditer(block):
        run_len = match.end() - match.start()
        positions_by_len.setdefault(run_len, []).append(match.start())

    cursors: dict[int, int] = {run_len: 0 for run_len in positions_by_len}
    out: list[str] = []
    n = len(block)
    prose_start = 0
    i = 0

    while i < n:
        ch = block[i]
        if ch == "\\":
            if i + 1 < n and block[i + 1] in ("\\", "`"):
                i += 2
            else:
                i += 1
            continue

        if ch != "`":
            i += 1
            continue

        end = i + 1
        while end < n and block[end] == "`":
            end += 1
        run_len = end - i

        positions = positions_by_len.get(run_len)
        close_pos = -1
        if positions is not None:
            idx = cursors[run_len]
            while idx < len(positions) and positions[idx] < end:
                idx += 1
            cursors[run_len] = idx
            if idx < len(positions):
                close_pos = positions[idx]
                cursors[run_len] = idx + 1

        if close_pos != -1:
            if prose_start < i:
                out.append(block[prose_start:i].translate(table))
            span_end = close_pos + run_len
            out.append(block[i:span_end])
            i = span_end
            prose_start = span_end
        else:
            i = end

    if prose_start < n:
        out.append(block[prose_start:n].translate(table))

    return "".join(out)


def replace_in_markdown_prose(text: str, mapping: dict[str, str]) -> str:
    """Replace single-character keys in `mapping` across Markdown prose outside code.

    Leaves CommonMark fenced code blocks (0-3 leading spaces, 3+ backticks or tildes closed
    by matching fence of at least that length) and inline code spans (matched backtick runs
    of equal length; unmatched backticks are literal prose) untouched.
    """
    if not mapping:
        return text

    table: dict[int, str] = {}
    for key, value in mapping.items():
        if not isinstance(key, str) or len(key) != 1:
            raise ValueError(
                f"mapping keys must be single-character strings, got {key!r}"
            )
        if not isinstance(value, str):
            raise TypeError(
                f"mapping values must be strings, got {type(value).__name__}"
            )
        table[ord(key)] = value

    if not text:
        return text

    out: list[str] = []
    prose_lines: list[str] = []
    fence_char: str | None = None
    fence_len = 0

    def flush_prose() -> None:
        if prose_lines:
            out.append(_replace_in_prose_block("".join(prose_lines), table))
            prose_lines.clear()

    for line in _LINE_RE.findall(text):
        content = line.rstrip("\r\n")

        if fence_char is not None:
            out.append(line)
            close_match = _CLOSE_FENCE_RE.match(content)
            if close_match is not None:
                closing_fence = close_match.group(1)
                if closing_fence[0] == fence_char and len(closing_fence) >= fence_len:
                    fence_char = None
                    fence_len = 0
            continue

        open_match = _OPEN_FENCE_RE.match(content)
        if open_match is not None:
            opening_fence = open_match.group(1)
            info_string = open_match.group(2)
            if opening_fence[0] == "~" or "`" not in info_string:
                flush_prose()
                fence_char = opening_fence[0]
                fence_len = len(opening_fence)
                out.append(line)
                continue

        if content.strip(" \t") == "":
            flush_prose()
            out.append(line.translate(table))
            continue

        if _ATX_HEADING_RE.match(content) is not None:
            flush_prose()
            out.append(_replace_in_prose_block(line, table))
            continue

        prose_lines.append(line)

    flush_prose()
    return "".join(out)
