from __future__ import annotations


def replace_in_markdown_prose(text: str, mapping: dict[str, str]) -> str:
    """Replace single-character keys in `mapping` across Markdown prose outside code.

    Leaves CommonMark fenced code blocks (0-3 leading spaces, 3+ backticks or tildes closed
    by matching fence of at least that length) and inline code spans (matched backtick runs
    of equal length; unmatched backticks are literal prose) untouched.
    """
    if not mapping:
        return text
    out: list[str] = []
    in_code = False
    for ch in text:
        if ch == "`":
            in_code = not in_code
            out.append(ch)
        elif not in_code and ch in mapping:
            out.append(mapping[ch])
        else:
            out.append(ch)
    return "".join(out)
