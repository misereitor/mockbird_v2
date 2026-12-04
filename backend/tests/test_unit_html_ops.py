"""Testes unitários puros do motor de operações HTML (`app.html_ops`).

Sem DB, sem FastAPI, sem browser: importa o módulo e exercita os invariantes que
o `edit_screen_html` (todo 4) depende — literalidade do `replace`,
sequencialidade sobre a string que evolui e atomicidade total.
"""

from app.html_ops import OpError, apply_ops

HTML = (
    '<section data-mb-id="hero" class="hero">\n'
    "  <style>.hero { color: #fff; padding: 4px }</style>\n"
    '  <h1 data-mb-id="title">Old title</h1>\n'
    '  <p data-mb-id="copy">keep me</p>\n'
    "</section>"
)


def test_replace_is_literal_and_keeps_dollar_sequences():
    result = apply_ops("<b>x</b>", [{"op": "replace", "find": "x", "replace": "$$&amp;"}])
    assert result.html == "<b>$$&amp;</b>"
    assert result.applied == [{"index": 0, "op": "replace", "summary": "replace 'x' -> '$$&amp;'"}]
    assert result.noop is False

    dollars = apply_ops("<i>y</i>", [{"op": "replace", "find": "y", "replace": "$1 $& $$"}])
    assert dollars.html == "<i>$1 $& $$</i>"


def test_all_seven_op_types_apply():
    replace = apply_ops(HTML, [{"op": "replace", "find": "Old title", "replace": "New title"}])
    assert "New title" in replace.html and "Old title" not in replace.html

    before = apply_ops(HTML, [{"op": "insert_before", "anchor": "<h1", "html": "<p>lead</p>"}])
    assert "<p>lead</p><h1" in before.html

    after = apply_ops(HTML, [{"op": "insert_after", "anchor": "</h1>", "html": "<p>tail</p>"}])
    assert "</h1><p>tail</p>" in after.html

    deleted = apply_ops(HTML, [{"op": "delete", "find": '<p data-mb-id="copy">keep me</p>'}])
    assert "keep me" not in deleted.html
    assert '<section data-mb-id="hero" class="hero">' in deleted.html

    attr = apply_ops(HTML, [{"op": "set_attr", "selector": "h1", "name": "role", "value": "heading"}])
    assert '<h1 data-mb-id="title" role="heading">' in attr.html

    replaced_attr = apply_ops(HTML, [{"op": "set_attr", "selector": "h1", "name": "data-mb-id", "value": "x"}])
    assert 'data-mb-id="title"' not in replaced_attr.html
    assert '<h1 data-mb-id="x">' in replaced_attr.html

    text = apply_ops(HTML, [{"op": "set_text", "selector": "#title", "text": "Fresh"}])
    assert '<h1 data-mb-id="title">Fresh</h1>' in text.html

    css = apply_ops(
        HTML, [{"op": "replace_css_rule", "selector": ".hero", "property": "color", "value": "#000"}]
    )
    assert ".hero { color: #000; padding: 4px }" in css.html


def test_replace_css_rule_appends_missing_property_preserving_declarations():
    result = apply_ops(
        HTML, [{"op": "replace_css_rule", "selector": ".hero", "property": "margin", "value": "0 auto"}]
    )
    assert "color: #fff;" in result.html
    assert "margin: 0 auto;" in result.html


def test_ops_apply_sequentially_on_evolving_string():
    ops = [
        {"op": "replace", "find": "Old title", "replace": "New title"},
        {
            "op": "insert_after",
            "anchor": '<h1 data-mb-id="title">New title</h1>',
            "html": '<p id="new-node">fresh</p>',
        },
        {"op": "replace", "find": "fresh", "replace": "CHANGED"},
    ]
    result = apply_ops(HTML, ops)

    assert [item["index"] for item in result.applied] == [0, 1, 2]
    assert [item["op"] for item in result.applied] == ["replace", "insert_after", "replace"]
    assert '<p id="new-node">CHANGED</p>' in result.html
    assert result.noop is False


def test_find_nth_is_one_based():
    twice = "<p>a</p><p>a</p>"
    second = apply_ops(twice, [{"op": "replace", "find": "a", "find_nth": 2, "replace": "b"}])
    assert second.html == "<p>a</p><p>b</p>"
    assert second.spans == [{"op_index": 0, "start": 11, "end": 12}]

    first = apply_ops(twice, [{"op": "replace", "find": "a", "find_nth": 1, "replace": "b"}])
    assert first.html == "<p>b</p><p>a</p>"


def test_nth_out_of_range_is_no_match():
    twice = "<p>a</p><p>a</p>"
    try:
        apply_ops(twice, [{"op": "delete", "find": "a", "find_nth": 3}])
    except OpError as error:
        assert error.code == "no_match"
        assert error.occurrences == 2
        assert error.html == twice
    else:  # pragma: no cover - falha explícita se não levantar
        raise AssertionError("find_nth fora do intervalo deveria levantar OpError")


def test_ambiguous_find_raises_and_returns_byte_identical_html():
    twice = "<p>a</p><p>a</p>"
    try:
        apply_ops(twice, [{"op": "replace", "find": "a", "replace": "b"}])
    except OpError as error:
        assert error.code == "ambiguous"
        assert error.occurrences == 2
        assert error.op_index == 0
        assert error.applied == []
        assert error.html == twice
    else:  # pragma: no cover - falha explícita se não levantar
        raise AssertionError("find ambíguo deveria levantar OpError")


def test_no_match_mid_list_rolls_back_everything():
    ops = [
        {"op": "replace", "find": "Old title", "replace": "New title"},
        {"op": "replace", "find": "does-not-exist", "replace": "x"},
        {"op": "delete", "find": "keep me"},
    ]
    try:
        apply_ops(HTML, ops)
    except OpError as error:
        assert error.code == "no_match"
        assert error.op_index == 1
        assert error.occurrences == 0
        assert error.applied == []
        assert error.spans == []
        assert error.html == HTML
    else:  # pragma: no cover - falha explícita se não levantar
        raise AssertionError("find inexistente deveria levantar OpError")


def test_empty_ops_is_a_noop():
    for ops in ([], None):
        result = apply_ops(HTML, ops)
        assert result.noop is True
        assert result.applied == []
        assert result.spans == []
        assert result.html == HTML


def test_dry_run_returns_same_structure_as_apply():
    ops = [
        {"op": "replace", "find": "Old title", "replace": "New title"},
        {"op": "insert_after", "anchor": "</h1>", "html": "<p>x</p>"},
    ]
    dry = apply_ops(HTML, ops, dry_run=True)
    real = apply_ops(HTML, ops)
    assert dry.html == real.html
    assert dry.applied == real.applied
    assert dry.spans == real.spans
    assert dry.noop is False


def test_spans_are_offsets_in_the_original_input():
    ops = [
        {"op": "replace", "find": "Old title", "replace": "New title"},
        {"op": "replace", "find": "keep me", "replace": "kept"},
        {"op": "replace_css_rule", "selector": ".hero", "property": "color", "value": "#000"},
        {"op": "set_attr", "selector": "h1", "name": "id", "value": "hero-title"},
    ]
    result = apply_ops(HTML, ops)

    assert len(result.spans) == len(ops)
    assert result.spans[0] == {"op_index": 0, "start": HTML.index("Old title"), "end": HTML.index("Old title") + 9}
    assert HTML[result.spans[1]["start"] : result.spans[1]["end"]] == "keep me"
    assert result.spans[2]["start"] == HTML.index("{ color")
    assert HTML[result.spans[2]["start"] : result.spans[2]["end"]] == "{ color: #fff; padding: 4px }"
    assert HTML[result.spans[3]["start"] : result.spans[3]["end"]].startswith("<h1")


def test_spans_use_minus_one_for_mid_run_insertions():
    ops = [
        {"op": "insert_after", "anchor": "</h1>", "html": '<p id="new-node">fresh</p>'},
        {"op": "replace", "find": "fresh", "replace": "CHANGED"},
        {"op": "insert_before", "anchor": "CHANGED", "html": "PRE "},
    ]
    result = apply_ops(HTML, ops)

    assert result.spans[0]["start"] == HTML.index("</h1>")
    assert result.spans[0]["end"] == HTML.index("</h1>") + 5
    assert result.spans[1] == {"op_index": 1, "start": -1, "end": -1}
    assert result.spans[2] == {"op_index": 2, "start": -1, "end": -1}
    assert "PRE CHANGED" in result.html


def test_unknown_op_and_invalid_payload_raise_op_error():
    try:
        apply_ops(HTML, [{"op": "rename_tag", "find": "x"}])
    except OpError as error:
        assert error.code == "unknown_op"
        assert error.html == HTML
    else:  # pragma: no cover - falha explícita se não levantar
        raise AssertionError("op desconhecida deveria levantar OpError")

    try:
        apply_ops(HTML, [{"op": "replace", "find": "Old title"}])
    except OpError as error:
        assert error.code == "invalid_op"
        assert error.html == HTML
    else:  # pragma: no cover - falha explícita se não levantar
        raise AssertionError("replace sem 'replace' deveria levantar OpError")


def test_summaries_are_single_line_and_bounded():
    ops = [
        {"op": "replace", "find": "Old title", "replace": "N" * 400},
        {"op": "delete", "find": "keep me"},
    ]
    result = apply_ops(HTML, ops)
    for item in result.applied:
        summary = item["summary"]
        assert "\n" not in summary
        assert len(summary) <= 120
