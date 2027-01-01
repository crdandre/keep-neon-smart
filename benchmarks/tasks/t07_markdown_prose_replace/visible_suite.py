from solution import replace_in_markdown_prose


def test_prose_vs_inline_and_fenced_code() -> None:
    md = (
        "Hello; world — test `x = 1; y = 2` end;\n"
        "~~~python\n"
        "a = 1; b = 2  # — keep inside tilde fence\n"
        "~~~\n"
        "After; fence.\n"
    )
    out = replace_in_markdown_prose(md, {";": ",", "—": " - "})
    assert out == (
        "Hello, world  -  test `x = 1; y = 2` end,\n"
        "~~~python\n"
        "a = 1; b = 2  # — keep inside tilde fence\n"
        "~~~\n"
        "After, fence.\n"
    )
