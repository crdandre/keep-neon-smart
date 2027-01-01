from solution import replace_in_markdown_prose


def test_double_backtick_inline_four_backtick_outer_fence_tildes_and_unmatched_backtick() -> None:
    md = (
        "Double ``a ` b; c`` and unmatched ` quote; here.\n"
        "````markdown\n"
        "```python\n"
        "inside_outer = 1;\n"
        "```\n"
        "still_fenced = 2;\n"
        "````\n"
        "~~~bash\n"
        "echo a; echo b\n"
        "~~~\n"
        "Final; line.\n"
    )
    out = replace_in_markdown_prose(md, {";": "."})
    assert "Double ``a ` b; c`` and unmatched ` quote. here.\n" in out
    assert "inside_outer = 1;\n" in out
    assert "still_fenced = 2;\n" in out
    assert "echo a; echo b\n" in out
    assert out.endswith("Final. line.\n")


def test_commonmark_unmatched_backticks_across_list_items_and_indented_list_fences() -> None:
    list_backticks = "- a ` X\n- b ` X"
    assert replace_in_markdown_prose(list_backticks, {"X": "Y"}) == "- a ` Y\n- b ` Y"

    indented_fence = "1. Run:\n\n    ```\n    a X b\n    ```\n\nOutside X."
    assert replace_in_markdown_prose(indented_fence, {"X": "Y"}) == "1. Run:\n\n    ```\n    a X b\n    ```\n\nOutside Y."
