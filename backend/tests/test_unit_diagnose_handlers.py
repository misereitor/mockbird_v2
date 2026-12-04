"""Testes unitários do disparo de handlers do `diagnose_screen_structure`.

Browser-backed, porém sem HTTP e sem banco: chama as coroutines diretamente com
`asyncio.run`. Cobre o atrito A1 — erros lançados dentro de listeners de evento
não aparecem em `page_errors` (que só vê erros de carga), mas precisam aparecer
em `handler_errors`.
"""

import asyncio

from playwright.async_api import async_playwright

from app.screen_renderer import (
    _dispatch_handlers,
    _setup_page_network_and_diagnostics,
    build_full_page_html,
    diagnose_screen_structure,
)

CHROMIUM_ARGS = ["--no-sandbox", "--disable-setuid-sandbox", "--disable-dev-shm-usage"]

# Reprodução do A1: `$$` só existe dentro do IIFE; a referência vive no listener.
A1_HTML = """<button id="b">Botão</button>
<script>
(function(){ var $$ = function(){}; })();
document.getElementById('b').addEventListener('click', function(){ $$('.x'); });
</script>"""

NAV_HTML = """<a href="/x" onclick="throw new Error('link não deveria ser clicado')">link</a>
<button data-mb-nav="home" onclick="throw new Error('nav não deveria ser clicada')">nav</button>
<button id="plain">ok</button>"""

THIRTY_BUTTONS_HTML = "".join(f"<button>b{index}</button>" for index in range(30))

CONSOLE_HTML = """<script>
console.log('x');
console.log('x');
console.log('x');
</script>"""

MIXED_CONSOLE_HTML = """<script>
console.log('l1');
console.error('e1');
console.log('l2');
</script>"""

ISOLATION_HTML = """<button id="bad">bad</button>
<button id="good1">g1</button>
<button id="good2">g2</button>
<script>
window.__count = 0;
document.getElementById('bad').addEventListener('click', function(){ helperInexistente(); });
document.getElementById('good1').addEventListener('click', function(){ window.__count++; });
document.getElementById('good2').addEventListener('click', function(){ window.__count++; });
</script>"""


def test_a1_reproduction_reports_handler_error_but_no_page_error():
    result = asyncio.run(diagnose_screen_structure(A1_HTML))

    assert result["diagnostics"]["page_errors"] == [], result["diagnostics"]
    assert len(result["handler_errors"]) == 1, result["handler_errors"]
    entry = result["handler_errors"][0]
    assert entry["selector"] == "#b", entry
    assert "$$" in entry["error"]["message"], entry
    assert "ReferenceError" in entry["error"]["message"], entry
    assert entry["error"]["stack"], entry


def test_trigger_handlers_false_dispatches_nothing():
    result = asyncio.run(diagnose_screen_structure(A1_HTML, trigger_handlers=False))

    assert result["handler_errors"] == [], result["handler_errors"]
    assert result["skipped_navigation"] == [], result["skipped_navigation"]
    assert result["handlers_not_dispatched"] == 0, result["handlers_not_dispatched"]


def test_navigation_hazards_are_skipped_and_never_clicked():
    result = asyncio.run(diagnose_screen_structure(NAV_HTML))

    skipped = {item["selector"]: item["reason"] for item in result["skipped_navigation"]}
    assert skipped.get("a") == "link de navegação" or any(
        item["reason"] == "link de navegação" for item in result["skipped_navigation"]
    ), result["skipped_navigation"]
    assert any(
        item["reason"] == "navegação mock" for item in result["skipped_navigation"]
    ), result["skipped_navigation"]
    # Nenhum dos dois foi clicado: se tivesse sido, o onclick lançaria erro.
    assert result["handler_errors"] == [], result["handler_errors"]
    assert len(result["skipped_navigation"]) == 2, result["skipped_navigation"]


def test_dispatch_is_capped_at_25_handlers():
    result = asyncio.run(diagnose_screen_structure(THIRTY_BUTTONS_HTML))

    assert result["handlers_not_dispatched"] == 5, result["handlers_not_dispatched"]
    assert result["handler_errors"] == [], result["handler_errors"]


def test_console_logs_keep_flat_shape_and_are_grouped_with_counts():
    result = asyncio.run(diagnose_screen_structure(CONSOLE_HTML))

    flat = result["diagnostics"]["console_logs"]
    assert isinstance(flat, list), flat
    assert all(set(item) == {"type", "text"} for item in flat), flat
    x_logs = [item for item in flat if item["type"] == "log" and item["text"] == "x"]
    assert len(x_logs) == 3, flat

    groups = result["console_groups"]
    assert groups["by_level"].get("log") == 3, groups
    entries = [entry for entry in groups["entries"] if entry["text"] == "x"]
    assert len(entries) == 1, groups
    assert entries[0]["count"] == 3, groups


def test_filter_by_level_restricts_filtered_entries_only():
    result = asyncio.run(diagnose_screen_structure(MIXED_CONSOLE_HTML, filter_by_level="error"))

    groups = result["console_groups"]
    assert groups["filtered"], groups
    assert all(entry["level"] == "error" for entry in groups["filtered"]), groups
    assert any(entry["text"] == "e1" for entry in groups["filtered"]), groups
    # `entries` continua completo; só `filtered` é restrito.
    assert any(entry["level"] == "log" for entry in groups["entries"]), groups


def test_js_scope_is_populated_for_a1_page():
    result = asyncio.run(diagnose_screen_structure(A1_HTML))

    findings = result["js_scope"]
    assert findings, findings
    assert any(finding["details"]["identifier"] == "$$" for finding in findings), findings


def test_custom_width_and_height_render_at_requested_size():
    """`custom_width`/`custom_height` (após `filter_by_level`) mandam no tamanho do render.

    A página loga o `window.innerWidth`/`innerHeight` reais do contexto do browser:
    prova que o viewport pedido é o que de fato foi renderizado, não só o que a
    resposta declara.
    """
    html = "<script>console.log('vw=' + window.innerWidth + 'x' + window.innerHeight);</script>"
    result = asyncio.run(diagnose_screen_structure(html, custom_width=500, custom_height=400))

    # N1: `viewport` segue string (preset), o tamanho real vai em `viewport_size`.
    assert isinstance(result["viewport"], str), result["viewport"]
    assert result["viewport"] == "desktop", result
    assert result["viewport_size"] == {"width": 500, "height": 400}, result["viewport_size"]
    logs = [item["text"] for item in result["diagnostics"]["console_logs"]]
    assert "vw=500x400" in logs, logs


def test_one_failing_handler_does_not_stop_the_others():
    async def _run():
        full_html = build_full_page_html(ISOLATION_HTML)
        console_logs = []
        page_errors = []
        async with async_playwright() as p:
            browser = await p.chromium.launch(headless=True, args=CHROMIUM_ARGS)
            try:
                context = await browser.new_context(viewport={"width": 1440, "height": 900})
                page = await context.new_page()
                await _setup_page_network_and_diagnostics(page, console_logs, page_errors)
                try:
                    await page.set_content(full_html, wait_until="domcontentloaded", timeout=10000)
                except Exception:
                    pass
                await page.wait_for_timeout(300)
                errors, skipped, not_dispatched = await _dispatch_handlers(page)
                count = await page.evaluate("() => window.__count")
            finally:
                await browser.close()
        return errors, skipped, not_dispatched, count

    errors, skipped, not_dispatched, count = asyncio.run(_run())
    assert len(errors) == 1, errors
    assert errors[0]["selector"] == "#bad", errors
    assert "helperInexistente" in errors[0]["error"]["message"], errors
    # Os dois handlers saudáveis rodaram: contador incrementado duas vezes.
    assert count == 2, count
