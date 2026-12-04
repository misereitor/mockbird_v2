"""Testes unitários das asserções e viewport arbitrária em interações (atrito F11).

Browser-backed, porém sem HTTP e sem banco: chama as coroutines diretamente com
`asyncio.run`. Cobre o contrato novo de `simulate_sequence_interactions`
(`assertions`/`assertions_failed`) e a viewport arbitrária em
`simulate_sequence_interactions` e `simulate_element_interaction`.
"""

import asyncio

from app.screen_renderer import (
    simulate_element_interaction,
    simulate_sequence_interactions,
)

PAGE_HTML = """<input id="n" value="">
<p id="out">Old</p>
<button id="go">Go</button>
<button id="toggle">Toggle</button>
<div id="toggled" class="box">box</div>
<div id="hidden" style="display:none">oculto</div>
<div id="styled" style="display:block;color:rgb(255, 0, 0)">estilo</div>
<ul><li class="item">1</li><li class="item">2</li><li class="item">3</li></ul>
<script>
document.getElementById('go').addEventListener('click', function () {
  document.getElementById('out').innerText = document.getElementById('n').value;
});
document.getElementById('toggle').addEventListener('click', function () {
  document.getElementById('toggled').classList.add('active');
});
</script>"""


def _run(actions, assertions=None, **kwargs):
    return asyncio.run(
        simulate_sequence_interactions(
            PAGE_HTML,
            actions,
            assertions=assertions,
            **kwargs,
        )
    )


def _by_selector(results, selector):
    return next(r for r in results if r["selector"] == selector)


def test_text_equals_and_contains_pass_and_fail():
    result = _run(
        [],
        assertions=[
            {"selector": "#out", "property": "text", "equals": "Old"},
            {"selector": "#out", "property": "text", "contains": "Ol"},
            {"selector": "#out", "property": "text", "equals": "Wrong"},
        ],
    )
    assertions = result["assertions"]
    assert len(assertions) == 3
    assert assertions[0]["passed"] is True, assertions[0]
    assert assertions[0]["actual"] == "Old"
    assert assertions[1]["passed"] is True, assertions[1]
    assert assertions[2]["passed"] is False, assertions[2]
    assert assertions[2]["expected"] == "Wrong"
    assert result["assertions_failed"] == 1
    # asserção falsa NÃO derruba a interação
    assert result["status"] == "success"


def test_value_after_input_action():
    result = _run(
        [{"action": "input", "selector": "#n", "value": "Atendimento Accert"}],
        assertions=[{"selector": "#n", "property": "value", "equals": "Atendimento Accert"}],
    )
    entry = result["assertions"][0]
    assert entry["actual"] == "Atendimento Accert", entry
    assert entry["passed"] is True, entry


def test_hidden_true_and_false():
    result = _run(
        [],
        assertions=[
            {"selector": "#hidden", "property": "hidden", "equals": True},
            {"selector": "#out", "property": "hidden", "equals": False},
        ],
    )
    hidden_entry, visible_entry = result["assertions"]
    assert hidden_entry["actual"] is True, hidden_entry
    assert hidden_entry["passed"] is True, hidden_entry
    assert visible_entry["actual"] is False, visible_entry
    assert visible_entry["passed"] is True, visible_entry


def test_count_matching_three_elements():
    result = _run(
        [],
        assertions=[{"selector": ".item", "property": "count", "equals": 3}],
    )
    entry = result["assertions"][0]
    assert entry["actual"] == 3, entry
    assert entry["passed"] is True, entry


def test_class_contains_after_click_toggles():
    result = _run(
        [{"action": "click", "selector": "#toggle"}],
        assertions=[{"selector": "#toggled", "property": "class", "contains": "active"}],
    )
    entry = result["assertions"][0]
    assert "active" in entry["actual"], entry
    assert entry["passed"] is True, entry


def test_style_with_explicit_style_property():
    result = _run(
        [],
        assertions=[
            {
                "selector": "#styled",
                "property": "style",
                "style_property": "color",
                "equals": "rgb(255, 0, 0)",
            },
            {
                "selector": "#styled",
                "property": "style",
                "style_property": "display",
                "equals": "block",
            },
            {
                "selector": "#styled",
                "property": "style",
                "equals": "block",
            },
        ],
    )
    color_entry, display_entry, default_entry = result["assertions"]
    assert color_entry["actual"] == "rgb(255, 0, 0)", color_entry
    assert color_entry["passed"] is True, color_entry
    assert display_entry["actual"] == "block", display_entry
    assert display_entry["passed"] is True, display_entry
    # sem style_property o padrão é "display"
    assert default_entry["actual"] == "block", default_entry
    assert default_entry["passed"] is True, default_entry


def test_selector_matching_nothing_does_not_raise():
    result = _run(
        [],
        assertions=[{"selector": "#does-not-exist", "property": "text", "equals": "x"}],
    )
    entry = result["assertions"][0]
    assert entry["passed"] is False, entry
    assert entry["actual"] is None, entry
    assert result["assertions_failed"] == 1


def test_assertions_evaluated_after_failed_action():
    result = _run(
        [
            {"action": "input", "selector": "#n", "value": "parcial"},
            {"action": "click", "selector": "#missing"},
        ],
        assertions=[{"selector": "#out", "property": "text", "equals": "Old"}],
    )
    assert result["status"] == "failed", result["status"]
    failed_steps = [s for s in result["actions_executed"] if s["status"] == "failed"]
    assert len(failed_steps) == 1
    # a asserção continua sendo avaliada mesmo com o loop interrompido
    assert result["assertions"], result["assertions"]
    entry = result["assertions"][0]
    assert entry["passed"] is True, entry
    assert entry["actual"] == "Old", entry
    assert result["assertions_failed"] == 0


def test_custom_viewport_reported_on_both_functions():
    sequence = _run([], custom_width=500, custom_height=400)
    assert sequence["viewport"] == "desktop", sequence
    assert sequence["viewport_size"] == {"width": 500, "height": 400}, sequence

    interaction = asyncio.run(
        simulate_element_interaction(
            PAGE_HTML,
            selector="#go",
            capture_screenshot=False,
            custom_width=500,
            custom_height=400,
        )
    )
    assert interaction["viewport"] == "desktop", interaction
    assert interaction["viewport_size"] == {"width": 500, "height": 400}, interaction


def test_viewport_contract_is_string_plus_additive_size():
    """N1: `viewport` continua string; os números vão em `viewport_size` (aditivo)."""
    sequence = _run([])
    assert isinstance(sequence["viewport"], str), sequence
    assert sequence["viewport"] == "desktop"
    assert isinstance(sequence["viewport_size"], dict), sequence
    assert set(sequence["viewport_size"]) == {"width", "height"}
    assert sequence["viewport_size"] == {"width": 1440, "height": 900}

    interaction = asyncio.run(
        simulate_element_interaction(PAGE_HTML, selector="#go", capture_screenshot=False)
    )
    assert isinstance(interaction["viewport"], str), interaction
    assert interaction["viewport"] == "desktop"
    assert isinstance(interaction["viewport_size"], dict), interaction
    assert set(interaction["viewport_size"]) == {"width", "height"}
    assert interaction["viewport_size"] == {"width": 1440, "height": 900}


def test_actions_executed_keeps_step_action_status():
    result = _run(
        [
            {"action": "input", "selector": "#n", "value": "Accert"},
            {"action": "wait", "ms": 10},
            {"action": "click", "selector": "#go"},
        ]
    )
    steps = result["actions_executed"]
    assert [s["step"] for s in steps] == [1, 2, 3], steps
    assert [s["action"] for s in steps] == ["input", "wait", "click"], steps
    assert all(s["status"] == "executed" for s in steps), steps
    assert result["status"] == "success"


def test_existing_return_keys_are_preserved():
    result = _run([])
    for key in (
        "status",
        "actions_executed",
        "screenshot_bytes",
        "image_base64",
        "image_data_uri",
        "viewport",
        "viewport_size",
        "theme",
        "diagnostics",
        "assertions",
        "assertions_failed",
    ):
        assert key in result, key
    assert set(result["diagnostics"]) >= {"console_logs", "page_errors"}
    assert result["actions_executed"] == []
