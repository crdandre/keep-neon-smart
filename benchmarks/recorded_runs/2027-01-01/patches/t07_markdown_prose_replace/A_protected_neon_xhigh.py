from __future__ import annotations

import re

_LINE_RE = re.compile(r"[^\r\n]+(?:\r\n|\r|\n)?|\r\n|\r|\n")
_ATX_HEADING_RE = re.compile(r"^ {0,3}#{1,6}(?:[ \t]|$)")
_THEMATIC_BREAK_RE = re.compile(
    r"^ {0,3}(?:(?:-[ \t]*){3,}|(?:_[ \t]*){3,}|(?:\*[ \t]*){3,})$"
)
_SETEXT_UNDERLINE_RE = re.compile(r"^ {0,3}(?:=+|-+)[ \t]*$")
_LIST_ITEM_RE = re.compile(r"^ {0,3}(?:[-+*]|\d{1,9}[.)])(?:[ \t]|$)")
_LIST_INTERRUPT_RE = re.compile(r"^ {0,3}(?:[-+*]|1[.)])[ \t]+[^ \t]")


def _strip_blockquote_markers(
    content: str, max_depth: int | None = None
) -> tuple[int, str]:
    depth = 0
    pos = 0
    col = 0
    n = len(content)
    pending_spaces = 0

    while max_depth is None or depth < max_depth:
        cur_pos = pos
        cur_col = col
        spaces = pending_spaces
        while spaces < 4 and cur_pos < n and content[cur_pos] == " ":
            spaces += 1
            cur_pos += 1
            cur_col += 1
        if spaces > 3 or cur_pos >= n or content[cur_pos] != ">":
            break
        depth += 1
        cur_pos += 1
        cur_col += 1
        pending_spaces = 0
        if cur_pos < n:
            if content[cur_pos] == " ":
                cur_pos += 1
                cur_col += 1
            elif content[cur_pos] == "\t":
                tab_width = 4 - (cur_col % 4)
                cur_pos += 1
                cur_col += tab_width
                pending_spaces = tab_width - 1
        pos = cur_pos
        col = cur_col

    inner = (" " * pending_spaces) + content[pos:]
    return depth, inner


def _parse_opening_fence(content: str) -> tuple[str, int] | None:
    n = len(content)
    i = 0
    while i < n and i < 4 and content[i] == " ":
        i += 1
    if i == 4 or i >= n:
        return None
    fence_char = content[i]
    if fence_char not in ("`", "~"):
        return None
    j = i + 1
    while j < n and content[j] == fence_char:
        j += 1
    fence_len = j - i
    if fence_len < 3:
        return None
    if fence_char == "`" and "`" in content[j:]:
        return None
    return (fence_char, fence_len)


def _is_closing_fence(content: str, open_char: str, open_len: int) -> bool:
    n = len(content)
    i = 0
    while i < n and i < 4 and content[i] == " ":
        i += 1
    if i == 4 or i >= n or content[i] != open_char:
        return False
    j = i + 1
    while j < n and content[j] == open_char:
        j += 1
    if j - i < open_len:
        return False
    return content[j:].strip(" \t") == ""


def _has_four_space_indent(content: str) -> bool:
    col = 0
    for ch in content:
        if ch == " ":
            col += 1
        elif ch == "\t":
            col += 4 - (col % 4)
        else:
            break
        if col >= 4:
            return True
    return False


def _replace_inline_prose(block: str, table: dict[int, str]) -> str:
    if "`" not in block:
        return block.translate(table)

    n = len(block)
    runs_by_len: dict[int, list[int]] = {}
    idx = 0
    while idx < n:
        if block[idx] == "`":
            end = idx + 1
            while end < n and block[end] == "`":
                end += 1
            runs_by_len.setdefault(end - idx, []).append(idx)
            idx = end
        else:
            idx += 1

    next_idx: dict[int, int] = {length: 0 for length in runs_by_len}
    out: list[str] = []
    prose_start = 0
    i = 0

    while i < n:
        ch = block[i]
        if ch == "\\" and i + 1 < n and block[i + 1] in ("\\", "`"):
            i += 2
        elif ch == "`":
            j = i + 1
            while j < n and block[j] == "`":
                j += 1
            run_len = j - i
            starts = runs_by_len.get(run_len)
            close_start = -1
            if starts is not None:
                ptr = next_idx[run_len]
                while ptr < len(starts) and starts[ptr] < j:
                    ptr += 1
                next_idx[run_len] = ptr
                if ptr < len(starts):
                    close_start = starts[ptr]
                    next_idx[run_len] = ptr + 1
            if close_start != -1:
                if prose_start < i:
                    out.append(block[prose_start:i].translate(table))
                close_end = close_start + run_len
                out.append(block[i:close_end])
                i = close_end
                prose_start = close_end
            else:
                i = j
        else:
            i += 1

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
    for key in mapping:
        if not isinstance(key, str) or len(key) != 1:
            raise ValueError(f"mapping keys must be single characters, got {key!r}")
    table = str.maketrans(mapping)
    if not text:
        return text

    out: list[str] = []
    prose_lines: list[str] = []
    prose_bq_depth = 0
    in_list = False
    fence: tuple[str, int, int] | None = None

    def flush_prose() -> None:
        if prose_lines:
            out.append(_replace_inline_prose("".join(prose_lines), table))
            prose_lines.clear()

    for line in _LINE_RE.findall(text):
        content = line.rstrip("\r\n")

        if fence is not None:
            fence_char, fence_len, fence_bq_depth = fence
            bq_depth, inner = _strip_blockquote_markers(
                content, max_depth=fence_bq_depth
            )
            if bq_depth == fence_bq_depth:
                out.append(line)
                if _is_closing_fence(inner, fence_char, fence_len):
                    fence = None
                continue
            fence = None

        bq_depth, inner = _strip_blockquote_markers(content)

        opening = _parse_opening_fence(inner)
        if opening is not None:
            flush_prose()
            in_list = False
            out.append(line)
            fence = (opening[0], opening[1], bq_depth)
            continue

        if inner.strip(" \t") == "":
            flush_prose()
            in_list = False
            out.append(line.translate(table))
            continue

        if prose_lines and bq_depth > prose_bq_depth:
            flush_prose()
            in_list = False

        if (
            prose_lines
            and bq_depth == prose_bq_depth
            and _SETEXT_UNDERLINE_RE.match(inner)
        ):
            prose_lines.append(line)
            flush_prose()
            in_list = False
            continue

        if _ATX_HEADING_RE.match(inner) or _THEMATIC_BREAK_RE.match(inner):
            flush_prose()
            in_list = False
            out.append(_replace_inline_prose(line, table))
            continue

        if not prose_lines and _has_four_space_indent(inner):
            in_list = False
            out.append(_replace_inline_prose(line, table))
            continue

        if not prose_lines:
            in_list = bool(_LIST_ITEM_RE.match(inner))
            prose_bq_depth = bq_depth
            prose_lines.append(line)
            continue

        if (
            (in_list and bq_depth == prose_bq_depth and _LIST_ITEM_RE.match(inner))
            or _LIST_INTERRUPT_RE.match(inner)
        ):
            flush_prose()
            in_list = True
            prose_bq_depth = bq_depth
            prose_lines.append(line)
            continue

        prose_lines.append(line)

    flush_prose()
    return "".join(out)
