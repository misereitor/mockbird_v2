"""Testes unitários da rolagem sem efeitos colaterais (`app.screen_renderer.scroll_screen_to`).

Puro unitário: chama a coroutine diretamente com `asyncio.run`, sem HTTP, sem
banco e sem Pillow — as dimensões do PNG são lidas do cabeçalho IHDR
(bytes 16:24).

O teste principal (F12) prova que rolar NUNCA interage: o botão-alvo tem um
`onclick` que incrementa `window.__clicked`, troca `document.title` e loga um
marcador no console — nada disso pode aparecer nos `diagnostics` retornados,
com marcadores de load atestando que o pipeline de console realmente captura
mensagens (a ausência sozinha não provaria nada).
"""

import asyncio
import base64
import inspect
import struct

from playwright.async_api import async_playwright

from app.screen_renderer import build_full_page_html, scroll_screen_to

TALL_HTML = (
    '<div style="height:1600px;background:#e2e8f0">topo</div>'
    '<div id="target" style="width:320px;height:50px;background:#38bdf8">alvo</div>'
    '<div style="height:350px;background:#e2e8f0">base</div>'
)

MB_ID_HTML = (
    '<div style="height:1600px;background:#e2e8f0">topo</div>'
    '<div data-mb-id="alvo" style="width:320px;height:50px;background:#38bdf8">alvo</div>'
    '<div style="height:350px;background:#e2e8f0">base</div>'
)

# O botão-alvo dispara TRÊS efeitos colaterais se algum evento de interação
# acontecer: incrementa um contador, troca o title e escreve no console.
CLICK_TRAP_HTML = """
<div style="height:1600px;background:#e2e8f0">topo</div>
<button id="target" style="width:320px;height:50px;background:#38bdf8"
        onclick="window.__clicked=(window.__clicked||0)+1; document.title='CLICADO'; console.log('__click_marker__ disparado')">
  alvo clicável
</button>
<div style="height:350px;background:#e2e8f0">base</div>
"""

# js_content do teste de efeitos: registra o load (prova que o pipeline de
# console captura mensagens), o estado inicial do contador e um espelho do
# setter de document.title — qualquer atribuição de title depois do load vira
# log `__title_mudou__=...`.
TRAP_JS = (
    "console.log('__load_marker__ carregado');"
    "console.log('__clicked_inicial=' + window.__clicked);"
    "var __t = Object.getOwnPropertyDescriptor(Document.prototype, 'title');"
    "Object.defineProperty(document, 'title', { configurable: true,"
    "  get: function () { return __t.get.call(this); },"
    "  set: function (v) { console.log('__title_mudou__=' + v); return __t.set.call(this, v); } });"
)

# Chaves exatas do contrato de sucesso (as 9 do plano + diagnostics comum)
SUCCESS_KEYS = {
    "status",
    "scrolled",
    "selector",
    "box",
    "viewport",
    "theme",
    "screenshot_bytes",
    "image_base64",
    "image_data_uri",
    "diagnostics",
}
FAILURE_KEYS = {"status", "error", "error_code", "diagnostics"}
NO_TARGET_KEYS = {"status", "error", "error_code"}

LAUNCH_ARGS = ["--no-sandbox", "--disable-setuid-sandbox", "--disable-dev-shm-usage"]


def _png_size(png: bytes) -> tuple[int, int]:
    """Lê width/height do cabeçalho IHDR de um PNG."""
    assert png[:8] == b"\x89PNG\r\n\x1a\n", "bytes não são um PNG"
    return struct.unpack(">II", png[16:24])


async def _box_before_scroll(html: str) -> dict:
    """Mede a bounding box do #target SEM rolagem (baseline do teste de scroll)."""
    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=True, args=LAUNCH_ARGS)
        try:
            context = await browser.new_context(viewport={"width": 1440, "height": 900}, device_scale_factor=2)
            page = await context.new_page()
            await page.set_content(build_full_page_html(html), wait_until="domcontentloaded", timeout=10000)
            await page.wait_for_timeout(250)
            box = await page.locator("#target").bounding_box()
            assert box is not None, "alvo não encontrado na página de baseline"
            return box
        finally:
            await browser.close()


def test_tall_page_scrolls_target_into_view_and_returns_viewport_png():
    # Antes da rolagem o alvo está abaixo da dobra (y grande, > viewport 900)
    before = asyncio.run(_box_before_scroll(TALL_HTML))
    assert before["y"] > 900, before

    result = asyncio.run(scroll_screen_to(TALL_HTML, selector="#target"))

    # Contrato de sucesso completo, com chave exata
    assert set(result) == SUCCESS_KEYS, sorted(result)
    assert result["status"] == "success", result
    assert result["scrolled"] is True, result
    assert result["selector"] == "#target", result
    assert result["viewport"] == "desktop", result
    assert result["theme"] == "light", result

    # box: floats, posição PÓS-rolagem (diferente do baseline e dentro da viewport)
    box = result["box"]
    assert set(box) == {"x", "y", "width", "height"}, box
    assert all(isinstance(box[k], float) for k in ("x", "y", "width", "height")), box
    assert box["y"] != before["y"], (before, box)
    assert 0 <= box["y"] < 900, (before, box)

    # PNG da viewport (1440×900): nem full-page (2000) nem escala de dispositivo (2880×1800)
    width, height = _png_size(result["screenshot_bytes"])
    assert (width, height) == (1440, 900), (width, height)

    # base64/image_data_uri coerentes com os bytes do PNG
    assert isinstance(result["image_base64"], str)
    assert base64.b64decode(result["image_base64"]) == result["screenshot_bytes"]
    assert result["image_data_uri"] == f"data:image/png;base64,{result['image_base64']}"

    # diagnostics comum (shape dos irmãos)
    diag = result["diagnostics"]
    assert set(diag) == {"console_logs", "page_errors"}, diag
    assert isinstance(diag["console_logs"], list), diag
    assert isinstance(diag["page_errors"], list), diag


def test_element_mb_id_builds_combined_selector_without_selector():
    result = asyncio.run(scroll_screen_to(MB_ID_HTML, element_mb_id="alvo"))
    assert result["status"] == "success", result
    assert result["selector"] == "[data-mb-id='alvo'], #alvo", result
    width, height = _png_size(result["screenshot_bytes"])
    assert (width, height) == (1440, 900), (width, height)

    # `#` inicial é removido do id (mesmo idioma de simulate_element_interaction)
    result_hash = asyncio.run(scroll_screen_to(MB_ID_HTML, element_mb_id="#alvo"))
    assert result_hash["status"] == "success", result_hash
    assert result_hash["selector"] == "[data-mb-id='alvo'], #alvo", result_hash

    # `selector` tem precedência sobre `element_mb_id`
    result_both = asyncio.run(scroll_screen_to(MB_ID_HTML, selector="#target", element_mb_id="alvo"))
    assert result_both["status"] == "error", result_both
    assert result_both["error_code"] == "selector_not_found", result_both


def test_scroll_never_clicks_nor_changes_title():
    result = asyncio.run(scroll_screen_to(CLICK_TRAP_HTML, selector="#target", js_content=TRAP_JS))
    assert result["status"] == "success", result

    logs = [str(entry.get("text", "")) for entry in result["diagnostics"]["console_logs"]]

    # Controle: o pipeline de console captura mensagens da página e o contador
    # estava intacto no load — sem isto, a ausência dos marcadores não provaria nada.
    assert any("__load_marker__ carregado" in text for text in logs), logs
    assert any("__clicked_inicial=undefined" in text for text in logs), logs

    # Se tivesse havido qualquer interação, o handler do botão teria logado o
    # marcador (com o contador já incrementado) e o espelho do setter de title
    # teria registrado a troca para CLICADO.
    assert not any("__click_marker__" in text for text in logs), logs
    assert not any("__title_mudou__" in text for text in logs), logs
    assert not any("CLICADO" in text for text in logs), logs


def test_scroll_screen_to_source_has_no_interaction_calls():
    # Varredura estática do caminho novo: nenhuma API de interação no código-fonte
    source = inspect.getsource(scroll_screen_to)
    banned = (
        ".click(",
        ".dblclick(",
        ".focus(",
        ".hover(",
        ".dispatch_event(",
        ".press(",
        ".fill(",
        ".type(",
        ".check(",
        ".tap(",
        ".select_option(",
        ".set_checked(",
        ".submit(",
        "mouse.click",
        "mouse.move",
        "mouse.down",
        "mouse.up",
        "keyboard.",
        "touchscreen.",
    )
    for token in banned:
        assert token not in source, f"código-fonte de scroll_screen_to contém {token!r}"
    # Sanidade: o caminho usa rolagem de verdade
    assert "scroll_into_view_if_needed" in source
    assert "scrollIntoView" in source


def test_smooth_behavior_returns_success_and_viewport_png():
    result = asyncio.run(scroll_screen_to(TALL_HTML, selector="#target", behavior="smooth"))
    assert result["status"] == "success", result
    assert result["scrolled"] is True, result
    width, height = _png_size(result["screenshot_bytes"])
    assert (width, height) == (1440, 900), (width, height)
    assert 0 <= result["box"]["y"] < 900, result["box"]


def test_no_target_returns_error_without_launching_browser(monkeypatch):
    # Sem alvo nenhum: nenhum navegador pode ser aberto (prova via patch)
    def _nao_deve_ser_chamado():
        raise AssertionError("async_playwright não deveria ser chamado sem alvo")

    monkeypatch.setattr("app.screen_renderer.async_playwright", _nao_deve_ser_chamado)

    result = asyncio.run(scroll_screen_to(TALL_HTML))
    assert set(result) == NO_TARGET_KEYS, sorted(result)
    assert result["status"] == "error", result
    assert result["error_code"] == "no_target", result
    assert result["error"] == "informe selector ou element_mb_id", result
    assert isinstance(result["error"], str), result


def test_missing_selector_returns_selector_not_found_without_raising():
    result = asyncio.run(scroll_screen_to(TALL_HTML, selector="#does-not-exist"))
    assert set(result) == FAILURE_KEYS, sorted(result)
    assert result["status"] == "error", result
    assert isinstance(result["error"], str), result
    assert result["error"] == "selector não encontrado", result
    assert result["error_code"] == "selector_not_found", result
    assert set(result["diagnostics"]) == {"console_logs", "page_errors"}, result


def test_hidden_element_returns_element_not_visible():
    html = '<div id="hidden" style="display:none;width:100px;height:50px">x</div>'
    result = asyncio.run(scroll_screen_to(html, selector="#hidden"))
    assert set(result) == FAILURE_KEYS, sorted(result)
    assert result["status"] == "error", result
    assert result["error"] == "elemento não visível", result
    assert result["error_code"] == "element_not_visible", result


def test_custom_dimensions_produce_matching_png():
    result = asyncio.run(scroll_screen_to(TALL_HTML, selector="#target", custom_width=500, custom_height=400))
    assert result["status"] == "success", result
    width, height = _png_size(result["screenshot_bytes"])
    assert (width, height) == (500, 400), (width, height)
    assert result["viewport"] == "desktop", result
