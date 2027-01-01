from __future__ import annotations

import re

_LINE_RE = re.compile(r"[^\r\n]+(?:\r\n|\n|\r)?|\r\n|\n|\r")
_OPEN_FENCE_RE = re.compile(r"^ {0,3}(`{3,}|~{3,})(.*)$")
_CLOSE_FENCE_RE = re.compile(r"^ {0,3}(`{3,}|~{3,})[ \t]*$")
_BLANK_LINE_RE = re.compile(r"^[ \t]*$")
_BACKTICK_RUN_RE = re.compile(r"`+")


def _replace_inline_prose(text: str, table: dict[int, str]) -> str:
    """Replace prose characters outside CommonMark inline code spans."""
    runs = [(m.start(), m.end()) for m in _BACKTICK_RUN_RE.finditer(text)]
    if not runs:
        return text.translate(table)

    pos_by_len: dict[int, list[int]] = {}
    for idx, (start, end) in enumerate(runs):
        pos_by_len.setdefault(end - start, []).append(idx)

    cursor_by_len: dict[int, int] = {}
    out: list[str] = []
    i = 0
    r = 0
    num_runs = len(runs)

    while r < num_runs:
        run_start, run_end = runs[r]
        if run_start > i:
            out.append(text[i:run_start].translate(table))

        backslashes = 0
        limit = run_start - i
        while backslashes < limit and text[run_start - 1 - backslashes] == "\\":
            backslashes += 1

        open_start = run_start
        if backslashes % 2 == 1:
            out.append(text[run_start].translate(table))
            open_start += 1
            if open_start == run_end:
                i = run_end
                r += 1
                continue

        open_len = run_end - open_start
        candidates = pos_by_len.get(open_len)
        match_idx = -1
        if candidates is not None:
            c_idx = cursor_by_len.get(open_len, 0)
            while c_idx < len(candidates) and candidates[c_idx] <= r:
                c_idx += 1
            cursor_by_len[open_len] = c_idx
            if c_idx < len(candidates):
                match_idx = candidates[c_idx]

        if match_idx != -1:
            close_end = runs[match_idx][1]
            out.append(text[open_start:close_end])
            i = close_end
            r = match_idx + 1
        else:
            out.append(text[open_start:run_end].translate(table))
            i = run_end
            r += 1

    if i < len(text):
        out.append(text[i:].translate(table))

    return "".join(out)


def replace_in_markdown_prose(text: str, mapping: dict[str, str]) -> str:
    """Replace single-character keys in `mapping` across Markdown prose outside code.

    Leaves CommonMark fenced code blocks (0-3 leading spaces, 3+ backticks or tildes closed
    by matching fence of at least that length) and inline code spans (matched backtick runs
    of equal length; unmatched backticks are literal prose) untouched.
    """
    if not mapping:
        return text
    for key in mapping:
        if not isinstance(key, str) or len(key) != 1:
            raise ValueError(f"mapping keys must be single characters, got {key!r}")
    table = str.maketrans(mapping)

    out: list[str] = []
    prose_lines: list[str] = []
    fence_char: str | None = None
    fence_len = 0

    def flush_prose() -> None:
        if prose_lines:
            out.append(_replace_inline_prose("".join(prose_lines), table))
            prose_lines.clear()

    for line in _LINE_RE.findall(text):
        content = line.rstrip("\r\n")
        if fence_char is not None:
            out.append(line)
            close_match = _CLOSE_FENCE_RE.match(content)
            if (
                close_match is not None
                and close_match.group(1)[0] == fence_char
                and len(close_match.group(1)) >= fence_len
            ):
                fence_char = None
                fence_len = 0
            continue

        open_match = _OPEN_FENCE_RE.match(content)
        if open_match is not None:
            fence = open_match.group(1)
            info = open_match.group(2)
            if fence[0] != "`" or "`" not in info:
                flush_prose()
                fence_char = fence[0]
                fence_len = len(fence)
                out.append(line)
                continue

        if _BLANK_LINE_RE.match(content):
            flush_prose()
            out.append(line.translate(table))
            continue

        prose_lines.append(line)

    flush_prose()
    return "".join(out)
